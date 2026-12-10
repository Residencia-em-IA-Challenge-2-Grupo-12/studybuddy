"""Contas e sessões: interface e implementação Postgres (`app.contas` / `app.sessoes`, [18.4]).

O schema vem das migrações (`scripts/sql/app/002_estudantes_e_contas.sql`). A implementação em memória
fica em `repositorio_memoria.py`; quem escolhe é `app.dependencias`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

import psycopg
from psycopg.rows import dict_row

from . import seguranca


@dataclass(frozen=True)
class Conta:
    estudante_id: str
    email: str
    nome: str
    termo_versao: str
    consentido_em: str
    criado_em: str


class EmailEmUso(Exception):
    pass


def agora() -> datetime:
    return datetime.now(timezone.utc)


class RepositorioContas(Protocol):
    usa_postgres: bool
    abre_conexao_propria: bool

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta: ...
    def por_email(self, email: str) -> tuple[Conta, str] | None: ...
    def por_id(self, estudante_id: str) -> tuple[Conta, str] | None: ...
    def abrir_sessao(self, estudante_id: str, horas: float) -> tuple[str, str]: ...
    def estudante_da_sessao(self, token: str) -> str | None: ...
    def fechar_sessao(self, token: str) -> None: ...
    def excluir(self, estudante_id: str) -> None: ...
    def existe(self, estudante_id: str) -> bool: ...


def _conta(r) -> tuple[Conta, str]:
    return Conta(r["estudante_id"], r["email"], r["nome"], r["termo_versao"], r["consentido_em"],
                 r["criado_em"]), r["senha_hash"]


class RepositorioContasPg:
    """Implementação Postgres de `RepositorioContas`. Abre uma conexão por operação."""

    usa_postgres = True
    abre_conexao_propria = True

    def __init__(self, url: str) -> None:
        self.url = url

    def _conectar(self) -> psycopg.Connection:
        return psycopg.connect(self.url, autocommit=False, row_factory=dict_row)

    def _linha(self, sql: str, *args):
        with self._conectar() as conn:
            return conn.execute(sql, args).fetchone()

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta:
        momento = agora().isoformat()
        try:
            with self._conectar() as conn, conn.transaction():
                conn.execute(
                    "INSERT INTO app.contas "
                    "(estudante_id, email, senha_hash, nome, termo_versao, consentido_em, criado_em) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (estudante_id, email, seguranca.hash_senha(senha), nome, termo_versao, momento, momento),
                )
        except psycopg.IntegrityError as exc:
            raise EmailEmUso(email) from exc
        return Conta(estudante_id, email, nome, termo_versao, momento, momento)

    def por_email(self, email: str) -> tuple[Conta, str] | None:
        r = self._linha("SELECT * FROM app.contas WHERE email = %s", email)
        return None if r is None else _conta(r)

    def por_id(self, estudante_id: str) -> tuple[Conta, str] | None:
        r = self._linha("SELECT * FROM app.contas WHERE estudante_id = %s", estudante_id)
        return None if r is None else _conta(r)

    def abrir_sessao(self, estudante_id: str, horas: float) -> tuple[str, str]:
        token = seguranca.novo_token()
        expira = (agora() + timedelta(hours=horas)).isoformat()
        with self._conectar() as conn, conn.transaction():
            conn.execute("DELETE FROM app.sessoes WHERE expira_em < %s", (agora().isoformat(),))
            conn.execute(
                "INSERT INTO app.sessoes (token_hash, estudante_id, expira_em) VALUES (%s, %s, %s)",
                (seguranca.hash_token(token), estudante_id, expira),
            )
        return token, expira

    def estudante_da_sessao(self, token: str) -> str | None:
        r = self._linha("SELECT estudante_id, expira_em FROM app.sessoes WHERE token_hash = %s",
                        seguranca.hash_token(token))
        if r is None or r["expira_em"] < agora().isoformat():
            return None
        return r["estudante_id"]

    def fechar_sessao(self, token: str) -> None:
        with self._conectar() as conn, conn.transaction():
            conn.execute("DELETE FROM app.sessoes WHERE token_hash = %s", (seguranca.hash_token(token),))

    def excluir(self, estudante_id: str) -> None:
        with self._conectar() as conn, conn.transaction():
            conn.execute("DELETE FROM app.sessoes WHERE estudante_id = %s", (estudante_id,))
            conn.execute("DELETE FROM app.contas WHERE estudante_id = %s", (estudante_id,))

    def existe(self, estudante_id: str) -> bool:
        return (self._linha("SELECT 1 FROM app.contas WHERE estudante_id = %s", estudante_id) is not None
                or self._linha("SELECT 1 FROM app.sessoes WHERE estudante_id = %s", estudante_id) is not None)
