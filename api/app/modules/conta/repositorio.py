"""Contas e sessões sobre o repositório usado pela Jornada."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from psycopg.errors import UniqueViolation

from app.modules.conta.dominio import ContaIndisponivelError, ReautenticacaoGoogleNecessaria
from app.modules.jornada.repositorio import ContaJornada, RepositorioJornadaSQLite
from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres, conflito_email

from . import seguranca


@dataclass(frozen=True)
class Conta:
    estudante_id: str
    email: str
    nome: str
    termo_versao: str
    consentido_em: str
    criado_em: str
    senha_sal: bytes | None = field(default=None, repr=False)
    google_sub: str | None = None
    email_verificado: bool = False
    deletando_em: str | None = None
    consentimento_revogado_em: str | None = None
    lgpd_pendente: bool = False
    tem_senha: bool = True

    @property
    def consentimento_ativo(self) -> bool:
        return bool(self.consentido_em and not self.consentimento_revogado_em and not self.lgpd_pendente)


class EmailEmUso(Exception):
    pass


def agora() -> datetime:
    return datetime.now(UTC)


class RepositorioContas(Protocol):
    usa_postgres: bool

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta: ...
    def cadastrar_com_sessao(
        self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str, horas: float,
    ) -> tuple[str, str]: ...
    def por_email(self, email: str) -> tuple[Conta, str | bytes | None] | None: ...
    def por_id(self, estudante_id: str) -> tuple[Conta, str | bytes | None] | None: ...
    def abrir_sessao(self, estudante_id: str, horas: float, *, senha_validada: str | bytes | None = None) -> tuple[str, str]: ...
    def estudante_da_sessao(self, token: str) -> str | None: ...
    def exigir_sessao_recente(self, estudante_id: str, token: str | None, idade_maxima: timedelta) -> None: ...
    def fechar_sessao(self, token: str) -> None: ...
    def excluir(self, estudante_id: str) -> None: ...
    def existe(self, estudante_id: str) -> bool: ...
    def atualizar_perfil(
        self,
        estudante_id: str,
        *,
        nome: str | None = None,
        email: str | None = None,
        senha_hash: str | None = None,
    ) -> Conta: ...
    def aceitar_consentimento(self, estudante_id: str, versao: str) -> Conta: ...
    def revogar_consentimento(self, estudante_id: str) -> Conta: ...


class RepositorioContasJornada:
    """Adapta contas e sessões da Jornada para as rotas legadas."""

    def __init__(self, jornada: RepositorioJornadaSQLite | RepositorioJornadaPostgres) -> None:
        self.jornada = jornada
        self.usa_postgres = isinstance(jornada, RepositorioJornadaPostgres)

    @staticmethod
    def _adaptar(conta: ContaJornada) -> Conta:
        # A revogação também marca a Jornada como pendente para impedir novas operações.
        revogou_termo_aceito = conta.consentimento_revogado_em and conta.lgpd_aceito_em
        return Conta(
            conta.estudante_id, conta.email, conta.nome, conta.lgpd_versao or "", conta.lgpd_aceito_em or "",
            conta.criado_em, conta.senha_sal, conta.google_sub, conta.email_verificado, conta.deletando_em,
            conta.consentimento_revogado_em, conta.lgpd_pendente and not revogou_termo_aceito,
            tem_senha=conta.senha_hash is not None,
        )

    @staticmethod
    @contextmanager
    def _email_unico(email: str):
        try:
            yield
        except sqlite3.IntegrityError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                raise
            raise EmailEmUso(email) from exc
        except UniqueViolation as exc:
            if not conflito_email(exc):
                raise
            raise EmailEmUso(email) from exc

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta:
        guardado = seguranca.hash_senha(senha)
        with self._email_unico(email):
            conta = self.jornada.criar_conta(
                estudante_id, nome, email, senha_sal=b"", senha_hash=guardado, lgpd_versao=termo_versao,
            )
        return self._adaptar(conta)

    def cadastrar_com_sessao(
        self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str, horas: float,
    ) -> tuple[str, str]:
        guardado = seguranca.hash_senha(senha)
        with self._email_unico(email):
            sessao = self.jornada.cadastrar_com_sessao(
                estudante_id, nome, email, senha_sal=b"", senha_hash=guardado, lgpd_versao=termo_versao, horas=horas,
            )
        return sessao.token.get_secret_value(), sessao.expira_em.isoformat()

    def por_email(self, email: str) -> tuple[Conta, str | bytes | None] | None:
        try:
            conta = self.jornada.obter_conta_por_email(email)
        except ContaIndisponivelError:
            return None
        return (self._adaptar(conta), conta.senha_hash) if conta else None

    def por_id(self, estudante_id: str) -> tuple[Conta, str | bytes | None] | None:
        try:
            conta = self.jornada.obter_conta(estudante_id)
        except ContaIndisponivelError:
            return None
        return (self._adaptar(conta), conta.senha_hash) if conta else None

    def abrir_sessao(
        self, estudante_id: str, horas: float, *, senha_validada: str | bytes | None = None,
    ) -> tuple[str, str]:
        sessao = self.jornada.criar_sessao(estudante_id, horas=horas, senha_validada=senha_validada)
        return sessao.token.get_secret_value(), sessao.expira_em.isoformat()

    def estudante_da_sessao(self, token: str) -> str | None:
        conta = self.jornada.autenticar_sessao(token)
        return conta.estudante_id if conta else None

    def exigir_sessao_recente(self, estudante_id: str, token: str | None, idade_maxima: timedelta) -> None:
        sessao = self.jornada.resolver_sessao(token) if token else None
        if not (
            sessao and sessao.conta.estudante_id == estudante_id and sessao.autenticado_em
            and timedelta(0) <= self.jornada.agora() - sessao.autenticado_em <= idade_maxima
        ):
            raise ReautenticacaoGoogleNecessaria

    def fechar_sessao(self, token: str) -> None:
        self.jornada.revogar_sessao(token)

    def excluir(self, estudante_id: str) -> None:
        if self.usa_postgres:
            raise ValueError("A exclusão no Postgres exige reautenticação pelo serviço de conta.")
        self.jornada.excluir_conta(estudante_id)

    def existe(self, estudante_id: str) -> bool:
        return self.por_id(estudante_id) is not None

    def atualizar_perfil(
        self,
        estudante_id: str,
        *,
        nome: str | None = None,
        email: str | None = None,
        senha_hash: str | None = None,
    ) -> Conta:
        with self._email_unico(email or ""):
            conta = self.jornada.atualizar_perfil(
                estudante_id, nome=nome, email=email, senha_hash=senha_hash,
            )
        return self._adaptar(conta)

    def aceitar_consentimento(self, estudante_id: str, versao: str) -> Conta:
        return self._adaptar(self.jornada.aceitar_lgpd(estudante_id, versao))

    def revogar_consentimento(self, estudante_id: str) -> Conta:
        return self._adaptar(self.jornada.revogar_lgpd(estudante_id))


class RepositorioContasPg(RepositorioContasJornada):
    def __init__(self, url: str) -> None:
        super().__init__(RepositorioJornadaPostgres(url))
