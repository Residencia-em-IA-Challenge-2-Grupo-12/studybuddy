"""Contas e sessões no Postgres (`app.contas` / `app.sessoes`, [18.4]) ou SQLite em memória nos testes."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings

from . import seguranca

_ESQUEMA_SQLITE = """
CREATE TABLE IF NOT EXISTS contas (
    estudante_id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    senha_hash TEXT NOT NULL,
    nome TEXT NOT NULL DEFAULT '',
    termo_versao TEXT NOT NULL,
    consentido_em TEXT NOT NULL,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessoes (
    token_hash TEXT PRIMARY KEY,
    estudante_id TEXT NOT NULL,
    expira_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessoes_estudante ON sessoes (estudante_id);
"""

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


def _agora() -> datetime:
    return datetime.now(timezone.utc)


# URLs do Postgres cujo esquema já foi garantido neste processo: o DDL roda uma vez, não a cada request
_ESQUEMA_PRONTO: set[str] = set()


class EmailEmUso(Exception):
    pass


class RepositorioContas:
    """Persistência de contas e sessões: Postgres quando recebe `postgresql://...`, SQLite nos testes."""

    def __init__(self, db_path: str | Path = ":memory:", *, conexao: Any | None = None) -> None:
        self.db_path = str(db_path)
        self._conexao_externa = conexao
        self._pg = conexao is not None or _eh_url_pg(self.db_path)
        self._memoria: sqlite3.Connection | None = None
        if not self._pg:
            if self.db_path == ":memory:":
                self._memoria = sqlite3.connect(":memory:", check_same_thread=False)
            else:
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._inicializar()

    @property
    def usa_postgres(self) -> bool:
        return self._pg

    @property
    def abre_conexao_propria(self) -> bool:
        """True quando cada operação abre a própria conexão pela URL (sem conexão injetada nos testes)."""
        return self._conexao_externa is None

    def _t(self, nome: str) -> str:
        return f"app.{nome}" if self._pg else nome

    def _exec(self, conn, sql: str, params: tuple = ()):
        if self._pg:
            return conn.execute(sql.replace("?", "%s"), params)
        return conn.execute(sql, params)

    def _conectar(self):
        if self._conexao_externa is not None:
            return self._conexao_externa
        if self._pg:
            import psycopg
            from psycopg.rows import dict_row

            return psycopg.connect(self.db_path, autocommit=False, row_factory=dict_row)
        conn = self._memoria or sqlite3.connect(self.db_path, check_same_thread=False, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _fechar(self, conn) -> None:
        if self._conexao_externa is not None:
            return
        if self._pg or self._memoria is None:
            conn.close()

    def _inicializar(self) -> None:
        por_url = self._pg and self._conexao_externa is None
        if por_url and self.db_path in _ESQUEMA_PRONTO:
            return
        conn = self._conectar()
        try:
            if self._pg:
                with conn.transaction():
                    conn.execute(_ESQUEMA_PG)
            else:
                conn.executescript(_ESQUEMA_SQLITE)
        finally:
            self._fechar(conn)
        if por_url:
            _ESQUEMA_PRONTO.add(self.db_path)

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta:
        agora = _agora().isoformat()
        conn = self._conectar()
        erros_integridade: tuple[type[Exception], ...] = (sqlite3.IntegrityError,)
        if self._pg:
            import psycopg

            erros_integridade = (sqlite3.IntegrityError, psycopg.IntegrityError)
        try:
            with conn.transaction() if self._pg else conn:
                self._exec(
                    conn,
                    f"INSERT INTO {self._t('contas')} "
                    "(estudante_id, email, senha_hash, nome, termo_versao, consentido_em, criado_em) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (estudante_id, email, seguranca.hash_senha(senha), nome, termo_versao, agora, agora),
                )
        except erros_integridade as exc:
            raise EmailEmUso(email) from exc
        finally:
            self._fechar(conn)
        return Conta(estudante_id, email, nome, termo_versao, agora, agora)

    def _linha(self, sql: str, *args):
        conn = self._conectar()
        try:
            return self._exec(conn, sql, args).fetchone()
        finally:
            self._fechar(conn)

    def por_email(self, email: str) -> tuple[Conta, str] | None:
        r = self._linha(f"SELECT * FROM {self._t('contas')} WHERE email = ?", email)
        if r is None:
            return None
        return Conta(r["estudante_id"], r["email"], r["nome"], r["termo_versao"], r["consentido_em"],
                     r["criado_em"]), r["senha_hash"]

    def por_id(self, estudante_id: str) -> tuple[Conta, str] | None:
        r = self._linha(f"SELECT email FROM {self._t('contas')} WHERE estudante_id = ?", estudante_id)
        return self.por_email(r["email"]) if r else None

    def abrir_sessao(self, estudante_id: str, horas: float) -> tuple[str, str]:
        token = seguranca.novo_token()
        expira = (_agora() + timedelta(hours=horas)).isoformat()
        conn = self._conectar()
        try:
            with conn.transaction() if self._pg else conn:
                self._exec(conn, f"DELETE FROM {self._t('sessoes')} WHERE expira_em < ?", (_agora().isoformat(),))
                self._exec(
                    conn,
                    f"INSERT INTO {self._t('sessoes')} (token_hash, estudante_id, expira_em) VALUES (?, ?, ?)",
                    (seguranca.hash_token(token), estudante_id, expira),
                )
        finally:
            self._fechar(conn)
        return token, expira

    def estudante_da_sessao(self, token: str) -> str | None:
        r = self._linha(
            f"SELECT estudante_id, expira_em FROM {self._t('sessoes')} WHERE token_hash = ?",
            seguranca.hash_token(token),
        )
        if r is None or r["expira_em"] < _agora().isoformat():
            return None
        return r["estudante_id"]

    def fechar_sessao(self, token: str) -> None:
        conn = self._conectar()
        try:
            with conn.transaction() if self._pg else conn:
                self._exec(
                    conn,
                    f"DELETE FROM {self._t('sessoes')} WHERE token_hash = ?",
                    (seguranca.hash_token(token),),
                )
        finally:
            self._fechar(conn)

    def excluir(self, estudante_id: str) -> None:
        conn = self._conectar()
        try:
            with conn.transaction() if self._pg else conn:
                self._exec(conn, f"DELETE FROM {self._t('sessoes')} WHERE estudante_id = ?", (estudante_id,))
                self._exec(conn, f"DELETE FROM {self._t('contas')} WHERE estudante_id = ?", (estudante_id,))
        finally:
            self._fechar(conn)

    def existe(self, estudante_id: str) -> bool:
        return self._linha(f"SELECT 1 FROM {self._t('contas')} WHERE estudante_id = ?", estudante_id) is not None or \
            self._linha(f"SELECT 1 FROM {self._t('sessoes')} WHERE estudante_id = ?", estudante_id) is not None


def criar_repositorio_contas() -> RepositorioContas:
    """Usa Postgres pela `DATABASE_URL`; com ela vazia (só nos testes) cai no SQLite."""
    url = settings.database_url.strip()
    if url:
        return RepositorioContas(url)
    return RepositorioContas(settings.estudantes_db_path)
