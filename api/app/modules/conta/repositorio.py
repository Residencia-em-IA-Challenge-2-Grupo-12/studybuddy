"""Contas e sessões sobre o repositório usado pela Jornada."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from psycopg.errors import UniqueViolation

from app.core.config import settings
from app.core.esquema_app import garantir_esquema_app
from app.modules.jornada.repositorio import ContaIndisponivelError, ContaJornada, RepositorioJornadaSQLite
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


class EmailEmUso(Exception):
    pass


class RepositorioContas:
    def __init__(
        self, db_path: str | Path = ":memory:", *,
        repositorio: RepositorioJornadaSQLite | RepositorioJornadaPostgres | None = None,
        database_url: str | None = None,
    ) -> None:
        self._jornada = repositorio
        if repositorio is not None:
            self.db_path = repositorio.db_path
            self.usa_postgres = isinstance(repositorio, RepositorioJornadaPostgres)
            return
        self.db_path = str(db_path if database_url is None else database_url).strip()
        self.usa_postgres = self.db_path.startswith(("postgresql://", "postgres://")) or database_url is not None
        if self.usa_postgres:
            garantir_esquema_app(self.db_path)
        else:
            self._jornada = RepositorioJornadaSQLite(db_path)

    @cached_property
    def jornada(self) -> RepositorioJornadaSQLite | RepositorioJornadaPostgres:
        return self._jornada if self._jornada is not None else RepositorioJornadaPostgres(self.db_path)

    @cached_property
    def servico(self):
        from app.modules.jornada.service import ServicoJornada

        return ServicoJornada(repositorio=self.jornada, agora=self.jornada.agora)

    @staticmethod
    def _adaptar(conta: ContaJornada) -> Conta:
        return Conta(
            conta.estudante_id, conta.email, conta.nome, conta.lgpd_versao or "", conta.lgpd_aceito_em or "",
            conta.criado_em, conta.senha_sal,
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

    def fechar_sessao(self, token: str) -> None:
        self.jornada.revogar_sessao(token)

    def excluir(self, estudante_id: str) -> None:
        if self.usa_postgres:
            raise ValueError("A exclusão no Postgres exige reautenticação pelo serviço de conta.")
        self.jornada.excluir_conta(estudante_id)

    def existe(self, estudante_id: str) -> bool:
        return self.por_id(estudante_id) is not None


def criar_repositorio_contas() -> RepositorioContas:
    from app.modules.jornada.dependencias import obter_servico

    return RepositorioContas(repositorio=obter_servico().repositorio)
