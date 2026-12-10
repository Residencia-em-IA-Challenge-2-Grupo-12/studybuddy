"""Exclusão LGPD atômica das duas superfícies HTTP do Postgres."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import psycopg
from cryptography.exceptions import InvalidTag
from pydantic import SecretStr

from app.core import rastreio
from app.modules.agenda_escrita.write_gate import WriteGateError
from app.modules.agentes.research.banco import decodificar_credencial_agenda
from app.modules.jornada.repositorio import ContaIndisponivelError
from app.modules.jornada.travas_pg import definir_titular, travar_agenda, travar_conta

from .seguranca import conferir_senha

if TYPE_CHECKING:
    from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres

logger = logging.getLogger(__name__)

TABELAS_OPERACIONAIS_PG = (
    "app.materiais",
    "app.metas_estudo",
    "app.checkins",
    "app.historico_estudo",
    "app.compromissos_fixos",
    "app.contextos_snapshot",
    "app.credenciais_agenda",
    "app.planos_confirmados",
    "app.estudantes",
)


class ReautenticacaoNecessaria(Exception):
    pass


def _apagar_dados(conn, estudante_id: str, pseudonimo_id: str | None) -> tuple[int, bool, int]:
    params = (estudante_id,)
    documentos = conn.execute("DELETE FROM app.documentos WHERE estudante_id = %s", params)
    linhas = sum(int(conn.execute(f"DELETE FROM {tabela} WHERE estudante_id = %s", params).rowcount or 0)
                 for tabela in TABELAS_OPERACIONAIS_PG)
    chamadas = 0
    if pseudonimo_id:
        chamadas = int(conn.execute(
            "DELETE FROM auditoria.chamadas_llm WHERE estudante_id = %s", (pseudonimo_id,),
        ).rowcount or 0)

    conn.execute("DELETE FROM app.sessoes WHERE estudante_id = %s", params)
    # As tabelas Jornada, incluindo claims ativos, referenciam a conta com ON DELETE CASCADE.
    conn.execute("DELETE FROM app.contas WHERE estudante_id = %s", params)
    return linhas, bool(documentos.rowcount and documentos.rowcount > 0), chamadas


def _registrar_revogacoes(repo: RepositorioJornadaPostgres, conn, estudante_id: str) -> None:
    row = conn.execute("SELECT * FROM app.credenciais_agenda WHERE estudante_id = %s", (estudante_id,)).fetchone()
    leitura = decodificar_credencial_agenda(row) if row else None
    try:
        escrita = repo.ler_credencial_escrita(conn, estudante_id)
    except (InvalidTag, ValueError):
        escrita = None
        logger.warning("Credencial Google de escrita indisponível para revogação.")
    pendencias = []
    if leitura and (token := leitura.refresh_token or leitura.access_token):
        pendencias.append(("revogar_google_ro", leitura.calendar_id, SecretStr(token)))
    if escrita and escrita.provedor == "google_calendar":
        pendencias.append(("revogar_google_rw", escrita.calendar_id, escrita.refresh_token or escrita.access_token))
    for tipo, alvo_id, segredo in pendencias:
        cifrado = repo._cripto.cifrar(segredo, estudante_id=estudante_id, finalidade=f"{tipo}:{alvo_id}")
        conn.execute(
            """INSERT INTO app.jornada_exclusoes_pendentes (estudante_id, tipo, alvo_id, segredo_enc)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (estudante_id, tipo, alvo_id)
               DO UPDATE SET segredo_enc = excluded.segredo_enc""",
            (estudante_id, tipo, alvo_id, cifrado),
        )


def _revogar_pendentes(
    repo: RepositorioJornadaPostgres, estudante_id: str, revogar: Callable[[SecretStr], bool],
) -> None:
    with repo.conexao() as conn:
        pendencias = conn.execute(
            """SELECT tipo, alvo_id, segredo_enc FROM app.jornada_exclusoes_pendentes
               WHERE estudante_id = %s ORDER BY tipo, alvo_id""", (estudante_id,),
        ).fetchall()
    revogados = []
    try:
        for row in pendencias:
            tipo, alvo_id = row["tipo"], row["alvo_id"]
            try:
                token = repo._cripto.decifrar(
                    row["segredo_enc"], estudante_id=estudante_id, finalidade=f"{tipo}:{alvo_id}",
                )
            except (InvalidTag, ValueError):
                logger.warning("Segredo de uma revogação pendente indisponível.")
                continue
            if revogar(token):
                revogados.append((estudante_id, tipo, alvo_id))
    finally:
        if revogados:
            with repo.conexao() as conn, conn.transaction(), conn.cursor() as cur:
                cur.executemany(
                    """DELETE FROM app.jornada_exclusoes_pendentes
                       WHERE estudante_id = %s AND tipo = %s AND alvo_id = %s""", revogados,
                )


def retomar_revogacoes_pg(repo: RepositorioJornadaPostgres, revogar: Callable[[SecretStr], bool]) -> None:
    with repo.conexao() as conn:
        pendencias = conn.execute(
            "SELECT DISTINCT estudante_id FROM app.jornada_exclusoes_pendentes ORDER BY estudante_id",
        ).fetchall()
    for row in pendencias:
        estudante_id = row["estudante_id"]
        try:
            with repo.trava_agenda(estudante_id):
                _revogar_pendentes(repo, estudante_id, revogar)
        except (WriteGateError, psycopg.Error):
            logger.warning("Uma revogação LGPD segue pendente.")


def excluir_conta_atomica_pg(
    database_url: str, estudante_id: str, pseudonimo_id: str | None = None, *,
    conexao: Any | None = None,
    repositorio: RepositorioJornadaPostgres | None = None,
    token_sessao: str | None = None,
    senha: str | None = None,
    idade_maxima: timedelta | None = None,
    revogar: Callable[[SecretStr], bool] | None = None,
) -> tuple[int, bool, int]:
    """Bloqueia a conta, revalida a autorização e efetua a exclusão em uma transação."""
    if conexao is not None:
        # Conexões de uso interno já chegam sob controle do chamador.
        with conexao.transaction():
            travar_conta(conexao, estudante_id)
            definir_titular(conexao, estudante_id)
            return _apagar_dados(conexao, estudante_id, pseudonimo_id)

    if repositorio is None:
        from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres

        repositorio = RepositorioJornadaPostgres(database_url)
    if senha is None and idade_maxima is None:
        raise ReautenticacaoNecessaria

    with travar_agenda(database_url, estudante_id):
        with repositorio.escrita(estudante_id) as (conn, conta):
            sessao = repositorio.sessao_na_conexao(conn, token_sessao, estudante_id) if token_sessao else None
            if token_sessao and sessao is None:
                raise ContaIndisponivelError("Sessão indisponível.")
            if senha is not None:
                if not conferir_senha(senha, conta.senha_hash):
                    raise ReautenticacaoNecessaria
            else:
                instante = sessao.autenticado_em if sessao else None
                if instante is None or not timedelta(0) <= repositorio.agora() - instante <= idade_maxima:
                    raise ReautenticacaoNecessaria
            _registrar_revogacoes(repositorio, conn, estudante_id)
            pseudo = rastreio.pseudonimo_para_exclusao_pg(conn, estudante_id)
            dados = _apagar_dados(conn, estudante_id, pseudo)
        if revogar is not None:
            try:
                _revogar_pendentes(repositorio, estudante_id, revogar)
            except psycopg.Error:
                logger.warning("Uma revogação LGPD segue pendente.")
        return dados
