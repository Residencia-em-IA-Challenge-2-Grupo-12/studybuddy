"""Migração idempotente de dados locais (`estudantes.db` e `auditoria.db`) para o Postgres ([18.4]).

Uso:
    python -m app.core.migrar_sqlite --sqlite api/data/estudantes.db --database-url postgresql://...
    python -m app.core.migrar_sqlite --sqlite api/data/estudantes.db --auditoria-db api/data/auditoria.db
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

from app.core import cifra
from app.core.config import settings
from app.modules.agentes.research.banco import _SCHEMA_PG_SQL
from app.modules.conta.repositorio import _ESQUEMA_PG as _CONTAS_PG_SQL
from app.core.rastreio import _ESQUEMA_PG as _AUDITORIA_PG_SQL


def _tabela_existe_sqlite(conn: sqlite3.Connection, nome: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (nome,),
    ).fetchone()
    return row is not None


def _linhas_sqlite(conn: sqlite3.Connection, tabela: str) -> list[dict[str, Any]]:
    if not _tabela_existe_sqlite(conn, tabela):
        return []
    cur = conn.execute(f"SELECT * FROM {tabela}")
    colunas = [c[0] for c in cur.description]
    return [dict(zip(colunas, row)) for row in cur.fetchall()]


def migrar_sqlite_para_postgres(
    *,
    sqlite_path: Path,
    database_url: str,
    auditoria_sqlite_path: Path | None = None,
    conexao_pg: Any | None = None,
) -> dict[str, int]:
    """Copia tabelas de `estudantes.db` (e opcionalmente `auditoria.db`) para o Postgres de forma idempotente."""
    if not sqlite_path.is_file():
        raise FileNotFoundError(f"Arquivo SQLite não encontrado: {sqlite_path}")

    propria = conexao_pg is None
    if conexao_pg is None:
        import psycopg

        pg = psycopg.connect(database_url, autocommit=False)
    else:
        pg = conexao_pg

    resumo: dict[str, int] = {}
    sq = sqlite3.connect(str(sqlite_path))
    try:
        with pg.transaction():
            pg.execute(_SCHEMA_PG_SQL)
            pg.execute(_CONTAS_PG_SQL)

            tabelas_upsert = [
                (
                    "estudantes",
                    "app.estudantes",
                    (
                        "estudante_id", "nome", "cronotipo", "sono_inicio", "sono_fim",
                        "refeicao_cafe", "refeicao_almoco", "refeicao_jantar",
                        "refeicao_duracao_min", "refeicao_incluir_cafe",
                        "expediente_inicio", "expediente_fim", "agenda_conectada", "atualizado_em",
                    ),
                    "ON CONFLICT (estudante_id) DO NOTHING",
                ),
                (
                    "materiais",
                    "app.materiais",
                    ("estudante_id", "id", "disciplina", "titulo", "carga", "horas_estimadas", "dificuldade", "prazo", "ordem"),
                    "ON CONFLICT (estudante_id, id) DO NOTHING",
                ),
                (
                    "metas_estudo",
                    "app.metas_estudo",
                    ("estudante_id", "id", "titulo", "horas_semanais_meta", "prazo_final", "prioridade", "concluida"),
                    "ON CONFLICT (estudante_id, id) DO NOTHING",
                ),
                (
                    "checkins",
                    "app.checkins",
                    (
                        "id", "estudante_id", "data_referencia", "energia", "horas_sono", "estresse",
                        "indice_capacidade", "humor", "qualidade_sono", "fadiga", "criado_em",
                    ),
                    "ON CONFLICT (id) DO NOTHING",
                ),
                (
                    "historico_estudo",
                    "app.historico_estudo",
                    ("estudante_id", "id", "material_id", "dia", "minutos_estudados", "tecnica", "concluido"),
                    "ON CONFLICT (estudante_id, id) DO NOTHING",
                ),
                (
                    "compromissos_fixos",
                    "app.compromissos_fixos",
                    ("estudante_id", "id", "titulo", "dias_semana", "inicio", "fim", "ordem"),
                    "ON CONFLICT (estudante_id, id) DO NOTHING",
                ),
                (
                    "contextos_snapshot",
                    "app.contextos_snapshot",
                    ("estudante_id", "semana_inicio", "contexto_json", "atualizado_em"),
                    "ON CONFLICT (estudante_id, semana_inicio) DO NOTHING",
                ),
                (
                    "credenciais_agenda",
                    "app.credenciais_agenda",
                    ("estudante_id", "access_token", "refresh_token", "escopo", "calendar_id", "expira_em", "atualizado_em"),
                    "ON CONFLICT (estudante_id) DO NOTHING",
                ),
                (
                    "planos_confirmados",
                    "app.planos_confirmados",
                    ("estudante_id", "semana_inicio", "proposta_json", "confirmado_em"),
                    "ON CONFLICT (estudante_id, semana_inicio) DO NOTHING",
                ),
                (
                    "contas",
                    "app.contas",
                    ("estudante_id", "email", "senha_hash", "nome", "termo_versao", "consentido_em", "criado_em"),
                    "ON CONFLICT (estudante_id) DO NOTHING",
                ),
                (
                    "sessoes",
                    "app.sessoes",
                    ("token_hash", "estudante_id", "expira_em"),
                    "ON CONFLICT (token_hash) DO NOTHING",
                ),
            ]

            for origem, destino, colunas, conflito in tabelas_upsert:
                linhas = _linhas_sqlite(sq, origem)
                inseridos = 0
                cols_sql = ", ".join(colunas)
                ph_sql = ", ".join(["%s"] * len(colunas))
                sql = f"INSERT INTO {destino} ({cols_sql}) VALUES ({ph_sql}) {conflito}"
                for linha in linhas:
                    if origem == "credenciais_agenda":
                        ctx = f"agenda:{linha['estudante_id']}"
                        linha["access_token"] = cifra.cifrar(linha.get("access_token"), contexto=ctx)
                        linha["refresh_token"] = cifra.cifrar(linha.get("refresh_token"), contexto=ctx)
                    res = pg.execute(sql, tuple(linha.get(c) for c in colunas))
                    inseridos += int(res.rowcount or 0)
                resumo[destino] = inseridos

            if auditoria_sqlite_path is not None and auditoria_sqlite_path.is_file():
                pg.execute(_AUDITORIA_PG_SQL)
                sq_aud = sqlite3.connect(str(auditoria_sqlite_path))
                try:
                    cols_aud = (
                        "id", "momento", "request_id", "agente", "modelo", "prompt_hash", "prompt",
                        "resposta_bruta", "json_valido", "latencia_s", "tokens_entrada",
                        "tokens_saida", "estudante_id", "erro",
                    )
                    linhas_aud = _linhas_sqlite(sq_aud, "chamada_llm")
                    sql_aud = (
                        f"INSERT INTO auditoria.chamadas_llm ({', '.join(cols_aud)}) "
                        f"VALUES ({', '.join(['%s'] * len(cols_aud))}) ON CONFLICT (id) DO NOTHING"
                    )
                    inseridos_aud = 0
                    for linha in linhas_aud:
                        res = pg.execute(sql_aud, tuple(linha.get(c) for c in cols_aud))
                        inseridos_aud += int(res.rowcount or 0)
                    resumo["auditoria.chamadas_llm"] = inseridos_aud
                finally:
                    sq_aud.close()
    finally:
        sq.close()
        if propria:
            pg.close()

    return resumo


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Migra dados locais de estudantes.db (e opcionalmente auditoria.db) para o Postgres."
    )
    parser.add_argument("--sqlite", type=Path, default=Path(settings.estudantes_db_path))
    parser.add_argument("--auditoria-db", type=Path, default=None)
    parser.add_argument("--database-url", default=settings.database_url)
    args = parser.parse_args(argv)

    if not args.database_url:
        raise SystemExit("Informe --database-url ou defina DATABASE_URL no ambiente.")

    resumo = migrar_sqlite_para_postgres(
        sqlite_path=args.sqlite,
        database_url=args.database_url,
        auditoria_sqlite_path=args.auditoria_db,
    )
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
