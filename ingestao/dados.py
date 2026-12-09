"""Acesso aos dados do Databricks pelo repositório, sem montar credencial na mão.

Lê DATABRICKS_HOST, DATABRICKS_TOKEN, DATABRICKS_WAREHOUSE_ID e DATABRICKS_CATALOG do .env.

    from ingestao import dados
    with dados.conectar() as dbx:
        linhas = dados.consultar(dbx, f"SELECT tema, count(*) AS n FROM {dbx.tabela} GROUP BY tema")
        pdf = dados.baixar_pdf(dbx, linhas_sha)

Usa a mesma REST API da sincronização (SQL Statement Execution + Files API), sem dependência nova.
"""

from contextlib import contextmanager
from typing import Iterator, Protocol

import httpx

from ingestao import config
from ingestao.databricks import Databricks, ErroDatabricks


@contextmanager
def conectar(cfg: config.Config | None = None) -> Iterator[Databricks]:
    """Cliente do Databricks configurado pelo .env. Falha com mensagem clara se faltar variável."""
    cfg = cfg or config.carregar()
    if not cfg.databricks_ativo:
        raise ErroDatabricks("configure DATABRICKS_HOST, DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID no .env")
    with httpx.Client(timeout=cfg.timeout) as cliente:
        yield Databricks(cliente, cfg.databricks_host, cfg.databricks_token,
                         cfg.databricks_warehouse_id, cfg.databricks_catalogo, cfg.databricks_schema)


def consultar(dbx: Databricks, sql: str, *, links_externos: bool = False) -> list[dict]:
    """Executa o SQL no warehouse e devolve uma lista de dicts (valores como texto, NULL como None).

    Use `links_externos=True` em consultas volumosas (ex.: `gold.chunks` com embeddings) para usar
    `EXTERNAL_LINKS` e evitar o teto de 25 MiB do modo `INLINE`.
    """
    resposta = dbx.sql(sql, disposition="EXTERNAL_LINKS" if links_externos else "INLINE")
    colunas = [c["name"] for c in resposta.get("manifest", {}).get("schema", {}).get("columns", [])]
    resultado = resposta.get("result") or {}
    linhas: list[dict] = []
    while resultado:
        externos = resultado.get("external_links")
        if externos:
            prox_link = None
            for item in externos:
                bloco = dbx.baixar_link_externo(item["external_link"])
                linhas.extend(dict(zip(colunas, valores)) for valores in bloco or [])
                if item.get("next_chunk_internal_link"):
                    prox_link = item["next_chunk_internal_link"]
            link = prox_link or resultado.get("next_chunk_internal_link")
        else:
            linhas.extend(dict(zip(colunas, valores)) for valores in resultado.get("data_array") or [])
            link = resultado.get("next_chunk_internal_link")
        resultado = dbx.pagina_de_resultado(link) if link else None
    return linhas


def caminho_pdf(dbx: Databricks, sha256: str) -> str:
    return f"{dbx.volume}/{sha256[:2]}/{sha256}.pdf"


def baixar_pdf(dbx: Databricks, sha256: str) -> bytes:
    """PDF da bronze pelo SHA-256 (Volume `<catálogo>.<schema>.pdfs`)."""
    return dbx.ler_arquivo(caminho_pdf(dbx, sha256))


class FilaReconciliavel(Protocol):
    def marcar_ja_coletados(self, urls: list[str], dois: list[str]) -> int: ...


def ja_coletados(dbx: Databricks) -> tuple[list[str], list[str]]:
    """URLs e DOIs que já estão na bronze do Databricks (de qualquer máquina coletora)."""
    linhas = consultar(dbx, f"SELECT source_url, lower(doi) AS doi FROM {dbx.tabela}")
    urls = sorted({l["source_url"] for l in linhas if l["source_url"]})
    dois = sorted({l["doi"] for l in linhas if l["doi"]})
    return urls, dois


def reconciliar(fila: FilaReconciliavel, dbx: Databricks, log=print) -> dict:
    """Tira da fila local o que as outras máquinas já coletaram, para não baixar de novo."""
    urls, dois = ja_coletados(dbx)
    marcados = fila.marcar_ja_coletados(urls, dois)
    log(f"  reconciliar: {len(urls)} URLs e {len(dois)} DOIs no Databricks; {marcados} candidatos já coletados")
    return {"no_databricks": len(urls), "marcados": marcados}
