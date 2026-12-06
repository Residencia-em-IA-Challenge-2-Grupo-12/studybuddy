"""Contas e sessões em SQLite, no mesmo arquivo do banco do estudante (`ESTUDANTES_DB_PATH`)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import seguranca

_ESQUEMA = """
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


class EmailEmUso(Exception):
    pass


class RepositorioContas:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._memoria = sqlite3.connect(":memory:", check_same_thread=False) if self.db_path == ":memory:" else None
        if self._memoria is None:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = self._conectar()
        try:
            conn.executescript(_ESQUEMA)
        finally:
            self._fechar(conn)

    def _conectar(self) -> sqlite3.Connection:
        conn = self._memoria or sqlite3.connect(self.db_path, check_same_thread=False, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def _fechar(self, conn: sqlite3.Connection) -> None:
        if self._memoria is None:
            conn.close()

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta:
        agora = _agora().isoformat()
        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO contas VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (estudante_id, email, seguranca.hash_senha(senha), nome, termo_versao, agora, agora),
                )
        except sqlite3.IntegrityError as exc:
            raise EmailEmUso(email) from exc
        finally:
            self._fechar(conn)
        return Conta(estudante_id, email, nome, termo_versao, agora, agora)

    def _linha(self, sql: str, *args) -> sqlite3.Row | None:
        conn = self._conectar()
        try:
            return conn.execute(sql, args).fetchone()
        finally:
            self._fechar(conn)

    def por_email(self, email: str) -> tuple[Conta, str] | None:
        r = self._linha("SELECT * FROM contas WHERE email = ?", email)
        if r is None:
            return None
        return Conta(r["estudante_id"], r["email"], r["nome"], r["termo_versao"], r["consentido_em"],
                     r["criado_em"]), r["senha_hash"]

    def por_id(self, estudante_id: str) -> tuple[Conta, str] | None:
        r = self._linha("SELECT email FROM contas WHERE estudante_id = ?", estudante_id)
        return self.por_email(r["email"]) if r else None

    def abrir_sessao(self, estudante_id: str, horas: float) -> tuple[str, str]:
        token = seguranca.novo_token()
        expira = (_agora() + timedelta(hours=horas)).isoformat()
        conn = self._conectar()
        try:
            with conn:
                conn.execute("DELETE FROM sessoes WHERE expira_em < ?", (_agora().isoformat(),))
                conn.execute("INSERT INTO sessoes VALUES (?, ?, ?)", (seguranca.hash_token(token), estudante_id, expira))
        finally:
            self._fechar(conn)
        return token, expira

    def estudante_da_sessao(self, token: str) -> str | None:
        r = self._linha("SELECT estudante_id, expira_em FROM sessoes WHERE token_hash = ?", seguranca.hash_token(token))
        if r is None or r["expira_em"] < _agora().isoformat():
            return None
        return r["estudante_id"]

    def fechar_sessao(self, token: str) -> None:
        conn = self._conectar()
        try:
            with conn:
                conn.execute("DELETE FROM sessoes WHERE token_hash = ?", (seguranca.hash_token(token),))
        finally:
            self._fechar(conn)

    def excluir(self, estudante_id: str) -> None:
        conn = self._conectar()
        try:
            with conn:
                conn.execute("DELETE FROM sessoes WHERE estudante_id = ?", (estudante_id,))
                conn.execute("DELETE FROM contas WHERE estudante_id = ?", (estudante_id,))
        finally:
            self._fechar(conn)

    def existe(self, estudante_id: str) -> bool:
        return self._linha("SELECT 1 FROM contas WHERE estudante_id = ?", estudante_id) is not None or \
            self._linha("SELECT 1 FROM sessoes WHERE estudante_id = ?", estudante_id) is not None
