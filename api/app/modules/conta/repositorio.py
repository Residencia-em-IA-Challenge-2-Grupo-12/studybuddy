"""Contas e sessões da aplicação, com integração à Jornada no modo SQLite."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cached_property
from pathlib import Path
from threading import Lock

from app.core.config import settings

from app.modules.jornada.repositorio import ContaIndisponivelError, ContaJornada, RepositorioJornadaSQLite

from . import seguranca


_ESQUEMA_PG = """
CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE IF NOT EXISTS app.contas (
    estudante_id  TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    senha_hash    TEXT NOT NULL,
    nome          TEXT NOT NULL DEFAULT '',
    termo_versao  TEXT NOT NULL,
    consentido_em TEXT NOT NULL,
    criado_em     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app.sessoes (
    token_hash   TEXT PRIMARY KEY,
    estudante_id TEXT NOT NULL,
    expira_em    TEXT NOT NULL,
    FOREIGN KEY (estudante_id) REFERENCES app.contas (estudante_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_app_sessoes_estudante ON app.sessoes (estudante_id);
"""


def _eh_url_pg(valor: str | Path) -> bool:
    s = str(valor).strip().lower()
    return s.startswith("postgresql://") or s.startswith("postgres://")


@dataclass(frozen=True)
class Conta:
    estudante_id: str
    email: str
    nome: str
    termo_versao: str
    consentido_em: str
    criado_em: str
    senha_sal: bytes | None = field(default=None, repr=False)


def _agora() -> datetime:
    return datetime.now(timezone.utc)


# URLs do Postgres cujo esquema já foi garantido neste processo: o DDL roda uma vez, não a cada request
_ESQUEMA_PRONTO: set[str] = set()


_trava_esquema = Lock()


class EmailEmUso(Exception):
    pass


class RepositorioContas:
    def __init__(
        self, db_path: str | Path = ":memory:", *, repositorio: RepositorioJornadaSQLite | None = None,
        database_url: str | None = None,
    ) -> None:
        self.usa_postgres = database_url is not None or _eh_url_pg(db_path)
        if self.usa_postgres:
            self.db_path = (database_url if database_url is not None else str(db_path)).strip()
            self._inicializar()
            return
        self.jornada = repositorio if repositorio is not None else RepositorioJornadaSQLite(db_path)
        self.db_path = self.jornada.db_path

    def _conectar(self):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.db_path, autocommit=False, row_factory=dict_row)

    def _inicializar(self) -> None:
        with _trava_esquema:
            if self.db_path in _ESQUEMA_PRONTO:
                return
            conn = self._conectar()
            try:
                with conn.transaction():
                    conn.execute(_ESQUEMA_PG)
            finally:
                conn.close()
            _ESQUEMA_PRONTO.add(self.db_path)

    def _linha(self, sql: str, *args):
        with self._conectar() as conn:
            return conn.execute(sql, args).fetchone()

    @staticmethod
    def _conta_pg(linha) -> tuple[Conta, str] | None:
        if linha is None:
            return None
        return Conta(
            linha["estudante_id"], linha["email"], linha["nome"], linha["termo_versao"],
            linha["consentido_em"], linha["criado_em"],
        ), linha["senha_hash"]

    @staticmethod
    def _inserir_conta_pg(conn, conta: Conta, senha_hash: str) -> None:
        from psycopg.errors import UniqueViolation

        try:
            conn.execute(
                "INSERT INTO app.contas "
                "(estudante_id, email, senha_hash, nome, termo_versao, consentido_em, criado_em) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (conta.estudante_id, conta.email, senha_hash, conta.nome, conta.termo_versao,
                 conta.consentido_em, conta.criado_em),
            )
        except UniqueViolation as exc:
            raise EmailEmUso(conta.email) from exc

    @staticmethod
    def _inserir_sessao_pg(conn, estudante_id: str, horas: float) -> tuple[str, str]:
        agora = _agora()
        token = seguranca.novo_token()
        expira = (agora + timedelta(hours=horas)).isoformat()
        conn.execute("DELETE FROM app.sessoes WHERE expira_em < %s", (agora.isoformat(),))
        conn.execute(
            "INSERT INTO app.sessoes (token_hash, estudante_id, expira_em) VALUES (%s, %s, %s)",
            (seguranca.hash_token(token), estudante_id, expira),
        )
        return token, expira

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

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta:
        guardado = seguranca.hash_senha(senha)
        if self.usa_postgres:
            agora = _agora().isoformat()
            conta = Conta(estudante_id, email, nome, termo_versao, agora, agora)
            with self._conectar() as conn:
                self._inserir_conta_pg(conn, conta, guardado)
            return conta
        with self._email_unico(email):
            conta = self.jornada.criar_conta(
                estudante_id, nome, email, senha_sal=b"", senha_hash=guardado, lgpd_versao=termo_versao,
            )
        return self._adaptar(conta)

    def cadastrar_com_sessao(
        self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str, horas: float,
    ) -> tuple[str, str]:
        guardado = seguranca.hash_senha(senha)
        if self.usa_postgres:
            agora = _agora().isoformat()
            conta = Conta(estudante_id, email, nome, termo_versao, agora, agora)
            with self._conectar() as conn:
                self._inserir_conta_pg(conn, conta, guardado)
                return self._inserir_sessao_pg(conn, estudante_id, horas)
        with self._email_unico(email):
            sessao = self.jornada.cadastrar_com_sessao(
                estudante_id, nome, email, senha_sal=b"", senha_hash=guardado, lgpd_versao=termo_versao, horas=horas,
            )

        return sessao.token.get_secret_value(), sessao.expira_em.isoformat()

    def por_email(self, email: str) -> tuple[Conta, str | bytes | None] | None:
        if self.usa_postgres:
            return self._conta_pg(self._linha("SELECT * FROM app.contas WHERE email = %s", email))
        try:
            conta = self.jornada.obter_conta_por_email(email)
        except ContaIndisponivelError:
            return None
        return (self._adaptar(conta), conta.senha_hash) if conta else None

    def por_id(self, estudante_id: str) -> tuple[Conta, str | bytes | None] | None:
        if self.usa_postgres:
            return self._conta_pg(self._linha("SELECT * FROM app.contas WHERE estudante_id = %s", estudante_id))
        try:
            conta = self.jornada.obter_conta(estudante_id)
        except ContaIndisponivelError:
            return None
        return (self._adaptar(conta), conta.senha_hash) if conta else None

    def abrir_sessao(
        self, estudante_id: str, horas: float, *, senha_validada: str | bytes | None = None,
    ) -> tuple[str, str]:
        if self.usa_postgres:
            with self._conectar() as conn:
                conta = conn.execute(
                    "SELECT senha_hash FROM app.contas WHERE estudante_id = %s FOR KEY SHARE", (estudante_id,),
                ).fetchone()
                if conta is None or (senha_validada is not None and conta["senha_hash"] != senha_validada):
                    raise ContaIndisponivelError("Credencial local indisponível.")
                return self._inserir_sessao_pg(conn, estudante_id, horas)
        sessao = self.jornada.criar_sessao(estudante_id, horas=horas, senha_validada=senha_validada)
        return sessao.token.get_secret_value(), sessao.expira_em.isoformat()

    def estudante_da_sessao(self, token: str) -> str | None:
        if self.usa_postgres:
            linha = self._linha(
                "SELECT estudante_id FROM app.sessoes WHERE token_hash = %s AND expira_em >= %s",
                seguranca.hash_token(token), _agora().isoformat(),
            )
            return linha["estudante_id"] if linha else None
        conta = self.jornada.autenticar_sessao(token)
        return conta.estudante_id if conta else None

    def fechar_sessao(self, token: str) -> None:
        if self.usa_postgres:
            with self._conectar() as conn:
                conn.execute("DELETE FROM app.sessoes WHERE token_hash = %s", (seguranca.hash_token(token),))
            return
        self.jornada.revogar_sessao(token)

    def excluir(self, estudante_id: str) -> None:
        if self.usa_postgres:
            with self._conectar() as conn:
                conn.execute("DELETE FROM app.contas WHERE estudante_id = %s", (estudante_id,))
            return
        self.jornada.excluir_conta(estudante_id)

    def existe(self, estudante_id: str) -> bool:
        return self.por_id(estudante_id) is not None


def criar_repositorio_contas() -> RepositorioContas:
    url = settings.database_url.strip()
    return RepositorioContas(database_url=url) if url else RepositorioContas(settings.estudantes_db_path)
