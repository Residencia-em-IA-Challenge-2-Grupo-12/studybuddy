"""Travas Postgres para escritas locais e mutações externas da Jornada."""

from contextlib import contextmanager

import psycopg
from psycopg.errors import LockNotAvailable

from app.modules.agenda_escrita.write_gate import WriteGateError


def definir_titular(conn, estudante_id: str) -> None:
    conn.execute("SELECT set_config('app.estudante_id', %s, true)", (estudante_id,))


def travar_conta(conn, estudante_id: str):
    return conn.execute(
        "SELECT estudante_id FROM app.contas WHERE estudante_id = %s AND deletando_em IS NULL FOR UPDATE", (estudante_id,),
    )


@contextmanager
def travar_agenda(database_url: str, estudante_id: str):
    """Serializa mutações externas entre processos sem manter uma transação aberta."""
    chave = f"studybuddy:jornada-agenda:{estudante_id}"
    comando = "(hashtextextended(%s, 0))"
    with psycopg.connect(database_url, autocommit=True, connect_timeout=3) as conn:
        conn.execute("SET lock_timeout = '3s'")
        try:
            conn.execute("SELECT pg_advisory_lock" + comando, (chave,))
        except LockNotAvailable:
            raise WriteGateError("Há uma operação em andamento na agenda.") from None
        try:
            yield
        finally:
            # Fechar a conexão também libera a trava se o servidor tiver desconectado.
            if not conn.closed:
                try:
                    conn.execute("SELECT pg_advisory_unlock" + comando, (chave,))
                except psycopg.Error:
                    pass
