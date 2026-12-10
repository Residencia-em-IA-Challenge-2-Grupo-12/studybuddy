"""Armazenamento da auditoria das chamadas de LLM ([0.6]): `auditoria.chamadas_llm` e `auditoria.parametros`.

O schema vem das migrações (`scripts/sql/auditoria`). Sem `DATABASE_URL` (desenvolvimento sem banco e testes),
a auditoria fica em memória do processo. `app.core.rastreio` monta as linhas; aqui só se grava e apaga.
"""

from __future__ import annotations

import threading
from typing import Any, Protocol

from app.core.config import settings


class ArmazemAuditoria(Protocol):
    def gravar(self, linha: dict[str, Any]) -> None: ...
    def expurgar_antes_de(self, limite: str) -> int: ...
    def expurgar_estudante(self, pseudonimo: str) -> int: ...
    def sal(self, chave: str, novo: str) -> str: ...


class AuditoriaPg:
    """Uma conexão por operação, como os repositórios da aplicação."""

    def __init__(self, url: str) -> None:
        self.url = url

    def _conectar(self):
        import psycopg

        return psycopg.connect(self.url, autocommit=False)

    def gravar(self, linha: dict[str, Any], *, titular: str | None = None) -> None:
        cols = ", ".join(linha)
        marcadores = ", ".join(["%s"] * len(linha))
        with self._conectar() as conn, conn.transaction():
            if titular is not None and conn.execute(
                "SELECT 1 FROM app.contas WHERE estudante_id = %s AND deletando_em IS NULL FOR UPDATE", (titular,),
            ).fetchone() is None:
                return
            conn.execute(f"INSERT INTO auditoria.chamadas_llm ({cols}) VALUES ({marcadores})", tuple(linha.values()))

    def expurgar_antes_de(self, limite: str) -> int:
        with self._conectar() as conn, conn.transaction():
            return int(conn.execute("DELETE FROM auditoria.chamadas_llm WHERE momento < %s", (limite,)).rowcount or 0)

    def expurgar_estudante(self, pseudonimo: str) -> int:
        with self._conectar() as conn, conn.transaction():
            return int(conn.execute("DELETE FROM auditoria.chamadas_llm WHERE estudante_id = %s",
                                    (pseudonimo,)).rowcount or 0)

    def sal(self, chave: str, novo: str) -> str:
        """Lê o parâmetro, criando-o com `novo` na primeira vez (o mesmo para todas as réplicas da API)."""
        with self._conectar() as conn, conn.transaction():
            conn.execute("INSERT INTO auditoria.parametros (chave, valor) VALUES (%s, %s) ON CONFLICT (chave) DO NOTHING",
                         (chave, novo))
            linha = conn.execute("SELECT valor FROM auditoria.parametros WHERE chave = %s", (chave,)).fetchone()
        return str(linha[0])


class AuditoriaMemoria:
    """Mesma semântica, numa lista do processo. `linhas` ganha um `id` crescente, como a coluna identity."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self.linhas: list[dict[str, Any]] = []
        self.parametros: dict[str, str] = {}

    def gravar(self, linha: dict[str, Any]) -> None:
        with self._trava:
            self.linhas.append({"id": len(self.linhas) + 1, **linha})

    def _apagar(self, condicao) -> int:
        with self._trava:
            antes = len(self.linhas)
            self.linhas = [linha for linha in self.linhas if not condicao(linha)]
            return antes - len(self.linhas)

    def expurgar_antes_de(self, limite: str) -> int:
        return self._apagar(lambda linha: linha["momento"] < limite)

    def expurgar_estudante(self, pseudonimo: str) -> int:
        return self._apagar(lambda linha: linha["estudante_id"] == pseudonimo)

    def sal(self, chave: str, novo: str) -> str:
        with self._trava:
            return self.parametros.setdefault(chave, novo)


_MEMORIA = AuditoriaMemoria()


def armazem() -> ArmazemAuditoria:
    """Postgres pela `DATABASE_URL`; sem ela, a auditoria em memória do processo."""
    url = settings.database_url.strip()
    return AuditoriaPg(url) if url else _MEMORIA


def sal_para_exclusao_pg(conn, chave: str, *, configurado: str) -> bytes | None:
    """Lê o sal na mesma transação da exclusão, inclusive em bancos sem auditoria."""
    from psycopg.rows import tuple_row

    with conn.cursor(row_factory=tuple_row) as cur:
        if not cur.execute("SELECT to_regclass('auditoria.chamadas_llm') IS NOT NULL").fetchone()[0]:
            return None
        if configurado:
            return configurado.encode()
        if not cur.execute("SELECT to_regclass('auditoria.parametros') IS NOT NULL").fetchone()[0]:
            return None
        linha = cur.execute("SELECT valor FROM auditoria.parametros WHERE chave = %s", (chave,)).fetchone()
    return linha[0].encode() if linha else None
