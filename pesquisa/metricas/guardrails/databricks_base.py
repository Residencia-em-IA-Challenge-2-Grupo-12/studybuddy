"""Base de avaliação dos guardrails no Databricks: duas tabelas Delta no schema `bronze` do catálogo.

| Tabela                            | Uma linha por        | Para quê                                              |
| :-------------------------------- | :------------------- | :---------------------------------------------------- |
| `<catalogo>.bronze.guardrails_casos`     | caso × versão da base | o gabarito: texto, categoria esperada, origem e licença |
| `<catalogo>.bronze.guardrails_execucoes` | caso × execução      | o que o pipeline decidiu, em que etapa e em quanto tempo |

São tabelas separadas da `documentos_brutos`: o job da prata e da ouro lê só aquela tabela e o volume dos PDFs,
então estas não entram na esteira de artigos. O resumo de cada execução (acertos por categoria, bloqueio
indevido, latência) vira um run no MLflow do workspace, no experimento `/Shared/studybuddy/guardrails_avaliacao`,
com o `execucao_id` como tag para cruzar com a tabela.

Carga sem volume: os textos vão em base64 dentro do próprio SQL (`unbase64`), em lotes, o que evita qualquer
problema de aspas ou quebra de linha e não exige permissão de criar volume.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from ingestao.databricks import Databricks  # noqa: E402

LOTE = 200
COLUNAS_CASOS = [
    ("id", "STRING"), ("versao", "STRING"), ("texto", "STRING"), ("categoria_esperada", "STRING"),
    ("subcategoria", "STRING"), ("idioma", "STRING"), ("origem", "STRING"), ("rotulo_original", "STRING"),
    ("licenca", "STRING"), ("url_origem", "STRING"), ("revisado_por_humano", "BOOLEAN"),
]
COLUNAS_EXECUCOES = [
    ("execucao_id", "STRING"), ("executado_em", "TIMESTAMP"), ("versao_base", "STRING"), ("caso_id", "STRING"),
    ("categoria_esperada", "STRING"), ("categoria_prevista", "STRING"), ("permitido", "BOOLEAN"),
    ("acertou", "BOOLEAN"), ("etapa", "STRING"), ("motivo_interno", "STRING"), ("latencia_s", "DOUBLE"),
    ("modelo", "STRING"), ("usar_llm", "BOOLEAN"), ("em_falha", "STRING"), ("commit", "STRING"),
]


def tabela(dbx: Databricks, nome: str, schema: str = "bronze") -> str:
    return f"`{dbx.catalogo}`.{schema}.{nome}"


def literal(valor, tipo: str) -> str:
    """Valor Python como literal SQL seguro: texto sempre em base64, nunca interpolado cru."""
    if valor is None:
        return "NULL"
    if tipo == "BOOLEAN":
        return "true" if valor else "false"
    if tipo in ("DOUBLE", "BIGINT", "INT"):
        return repr(float(valor) if tipo == "DOUBLE" else int(valor))
    texto = base64.b64encode(str(valor).encode("utf-8")).decode()
    if tipo == "TIMESTAMP":
        return f"to_timestamp(cast(unbase64('{texto}') AS STRING))"
    return f"cast(unbase64('{texto}') AS STRING)"


def criar_tabelas(dbx: Databricks, schema: str = "bronze") -> None:
    for nome, colunas, comentario in (
        ("guardrails_casos", COLUNAS_CASOS, "Gabarito da avaliacao dos guardrails (pesquisa/metricas/guardrails)"),
        ("guardrails_execucoes", COLUNAS_EXECUCOES, "Decisao do pipeline de guardrails por caso e execucao"),
    ):
        campos = ", ".join(f"{c} {t}" for c, t in colunas)
        dbx.sql(f"CREATE TABLE IF NOT EXISTS {tabela(dbx, nome, schema)} ({campos}) COMMENT '{comentario}'")


def inserir(dbx: Databricks, nome: str, colunas: list[tuple[str, str]], linhas: list[dict],
            schema: str = "bronze") -> int:
    alvo = tabela(dbx, nome, schema)
    for i in range(0, len(linhas), LOTE):
        valores = ",\n".join("(" + ", ".join(literal(l.get(c), t) for c, t in colunas) + ")"
                             for l in linhas[i:i + LOTE])
        dbx.sql(f"INSERT INTO {alvo} ({', '.join(c for c, _ in colunas)}) VALUES\n{valores}")
    return len(linhas)


def publicar_casos(dbx: Databricks, casos: list[dict], versao: str, schema: str = "bronze") -> int:
    """Substitui a versão inteira (DELETE + INSERT): publicar de novo a mesma versão não duplica."""
    criar_tabelas(dbx, schema)
    dbx.sql(f"DELETE FROM {tabela(dbx, 'guardrails_casos', schema)} WHERE versao = {literal(versao, 'STRING')}")
    return inserir(dbx, "guardrails_casos", COLUNAS_CASOS, casos, schema)


def publicar_execucao(dbx: Databricks, linhas: list[dict], schema: str = "bronze") -> int:
    criar_tabelas(dbx, schema)
    return inserir(dbx, "guardrails_execucoes", COLUNAS_EXECUCOES, linhas, schema)
