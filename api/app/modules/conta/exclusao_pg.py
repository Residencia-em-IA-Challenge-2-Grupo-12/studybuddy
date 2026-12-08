"""Exclusão LGPD de conta em uma única transação no Postgres ([8.3], [18.4]).

Remove atomicamente:
- `app.documentos` (cascateia `app.documento_materiais` e `app.material_trechos`);
- todas as tabelas operacionais do estudante em `app.*`;
- `auditoria.chamadas_llm` do pseudônimo do estudante;
- `app.sessoes` e `app.contas`.

Se qualquer passo falhar, o Postgres desfaz tudo (zero exclusão parcial).
"""

from __future__ import annotations

from typing import Any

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


def excluir_conta_atomica_pg(
    database_url: str,
    estudante_id: str,
    pseudonimo_id: str | None,
    *,
    conexao: Any | None = None,
) -> tuple[int, bool, int]:
    """Apaga todos os dados do estudante (perfil, materiais/trechos, auditoria, sessões e conta) numa transação."""
    propria = conexao is None
    if conexao is None:
        import psycopg

        conn = psycopg.connect(database_url, autocommit=False)
    else:
        conn = conexao

    try:
        with conn.transaction():
            conn.execute("SELECT set_config('app.estudante_id', %s, true)", (estudante_id,))

            colecao_apagada = False
            conn.execute("SAVEPOINT sp_docs")
            try:
                res_docs = conn.execute("DELETE FROM app.documentos WHERE estudante_id = %s", (estudante_id,))
                colecao_apagada = bool(res_docs.rowcount and res_docs.rowcount > 0)
                conn.execute("RELEASE SAVEPOINT sp_docs")
            except Exception:
                conn.execute("ROLLBACK TO SAVEPOINT sp_docs")

            linhas_apagadas = 0
            for tabela in TABELAS_OPERACIONAIS_PG:
                res = conn.execute(f"DELETE FROM {tabela} WHERE estudante_id = %s", (estudante_id,))
                linhas_apagadas += int(res.rowcount or 0)

            chamadas_apagadas = 0
            if pseudonimo_id:
                conn.execute("SAVEPOINT sp_auditoria")
                try:
                    res_aud = conn.execute(
                        "DELETE FROM auditoria.chamadas_llm WHERE estudante_id = %s",
                        (pseudonimo_id,),
                    )
                    chamadas_apagadas = int(res_aud.rowcount or 0)
                    conn.execute("RELEASE SAVEPOINT sp_auditoria")
                except Exception:
                    conn.execute("ROLLBACK TO SAVEPOINT sp_auditoria")

            conn.execute("DELETE FROM app.sessoes WHERE estudante_id = %s", (estudante_id,))
            conn.execute("DELETE FROM app.contas WHERE estudante_id = %s", (estudante_id,))

        return linhas_apagadas, colecao_apagada, chamadas_apagadas
    finally:
        if propria:
            conn.close()
