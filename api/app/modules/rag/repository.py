"""Acesso à base científica vetorial no PostgreSQL + pgvector e ao porteiro de distância.

Único ponto do código da API que consulta `rag.chunks` e `rag.publicacao_ativa`.
Escala de distância: ordena por `embedding <-> q` (usando o índice HNSW `vector_l2_ops`) e devolve
`power(embedding <-> q, 2)` (distância L2 ao quadrado), preservando a mesma escala do `tau`
calibrado (`1.026`; euclidiano equivalente `≈ 1.0129`).
"""

from __future__ import annotations

from datetime import datetime
from functools import lru_cache
import json
import logging
import math
from typing import Any, Sequence

from langchain_core.documents import Document

from app.core.config import settings

logger = logging.getLogger("studybuddy.rag")

METRICA_DISTANCIA = "l2_quadrado"

# Corte calibrado por embedding (pesquisa/metricas/relatorios/comparacao_porteiro.json).
# Cada embedding tem a sua escala de distância: o corte do bge-m3 não vale para outro modelo.
PORTEIRO_TAU_CALIBRADO = {"bge-m3": 1.026}


def _conectar_pg(database_url: str | None = None):
    import psycopg

    url = (database_url if database_url is not None else settings.database_url).strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL não configurada para o índice pgvector. Defina DATABASE_URL no ambiente."
        )
    return psycopg.connect(url, autocommit=True, connect_timeout=2)


def _formatar_vetor(vetor: Sequence[float]) -> str:
    partes: list[str] = []
    for x in vetor:
        f = float(x)
        if not math.isfinite(f):
            raise ValueError("embedding contém valor não finito")
        partes.append(repr(f))
    return "[" + ",".join(partes) + "]"


@lru_cache(maxsize=8)
def _obter_embeddings(embedding_model: str, base_url: str, timeout: float):
    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(
        model=embedding_model,
        base_url=base_url,
        client_kwargs={"timeout": timeout},
    )


def _embutir_consulta(consulta: str, embedding_model: str) -> list[float]:
    emb = _obter_embeddings(
        embedding_model,
        settings.ollama_base_url,
        settings.ollama_timeout_embedding,
    )
    return [float(x) for x in emb.embed_query(consulta)]


def _json_obj(valor: Any) -> dict | list | None:
    if valor is None:
        return None
    if isinstance(valor, (dict, list)):
        return valor
    try:
        return json.loads(valor)
    except (TypeError, ValueError):
        return None


def estado_colecao_ativa(database_url: str | None = None) -> dict | None:
    """Lê a publicação ativa de `rag.publicacao_ativa` (atualizada por `python -m ingestao publicar/rollback`)."""
    try:
        with _conectar_pg(database_url) as conn:
            linha = conn.execute(
                """
                SELECT versao_publicacao, colecao, embedding_model, metrica_distancia, tau,
                       chunk_size, chunk_overlap, versao_chunker, total_docs, total_chunks,
                       portao, anterior, historico, publicado_em
                  FROM rag.publicacao_ativa
                 WHERE id = 1
                """
            ).fetchone()
    except Exception as exc:
        logger.debug("Não foi possível ler rag.publicacao_ativa: %s", exc)
        return None
    if not linha:
        return None
    (
        versao, colecao, embedding_model, metrica_distancia, tau,
        chunk_size, chunk_overlap, versao_chunker, total_docs, total_chunks,
        portao, anterior, historico, publicado_em,
    ) = linha
    tau_f = float(tau) if tau is not None else None
    return {
        "versao": versao,
        "versao_publicacao": versao,
        "colecao": colecao,
        "embedding_model": embedding_model,
        "metrica_distancia": metrica_distancia or METRICA_DISTANCIA,
        "tau": tau_f,
        "tau_euclidiano": round(math.sqrt(tau_f), 4) if tau_f is not None and tau_f >= 0 else None,
        "chunk_size": int(chunk_size or 0),
        "chunk_overlap": int(chunk_overlap or 0),
        "versao_chunker": versao_chunker or "",
        "total_docs": int(total_docs or 0),
        "total_chunks": int(total_chunks or 0),
        "portao": _json_obj(portao),
        "anterior": _json_obj(anterior),
        "historico": _json_obj(historico) or [],
        "publicado_em": publicado_em.isoformat() if isinstance(publicado_em, datetime) else publicado_em,
    }


def colecao_ativa() -> str:
    """Nome da coleção/versão ativa registrada em `rag.publicacao_ativa` (ou `rag_versao_padrao`)."""
    estado = estado_colecao_ativa()
    if estado and estado.get("colecao"):
        return str(estado["colecao"])
    if estado and estado.get("versao"):
        return str(estado["versao"])
    return settings.rag_versao_padrao


def versao_ativa() -> str:
    """Versão ativa em `rag.chunks` (`v2`, `residencia_ia_semana2`, etc.)."""
    estado = estado_colecao_ativa()
    if estado and estado.get("versao"):
        return str(estado["versao"])
    return settings.rag_versao_padrao


def limpar_cache_vectorstore() -> None:
    _obter_embeddings.cache_clear()


def status_indice() -> dict[str, object]:
    """Inspeciona o índice pgvector ativo em modo somente leitura (sem acionar Ollama)."""
    estado = estado_colecao_ativa()
    versao = str(estado["versao"]) if estado and estado.get("versao") else settings.rag_versao_padrao
    colecao = str(estado["colecao"]) if estado and estado.get("colecao") else versao
    aviso_base = (
        f"Índice vetorial não encontrado ou vazio no pgvector (versão '{versao}'). "
        "Execute 'make indice' (ou 'python -m app.modules.rag.indice') ou 'python -m ingestao publicar'."
    )
    try:
        with _conectar_pg() as conn:
            linha = conn.execute(
                "SELECT count(*) FROM rag.chunks WHERE versao_publicacao = %s",
                (versao,),
            ).fetchone()
            total = int(linha[0]) if linha else 0
    except Exception:
        return {
            "existe": False,
            "colecao": colecao,
            "versao": versao,
            "trechos": 0,
            "caminho": "pgvector",
            "aviso": aviso_base,
        }

    if total <= 0:
        return {
            "existe": False,
            "colecao": colecao,
            "versao": versao,
            "trechos": 0,
            "caminho": "pgvector",
            "aviso": aviso_base,
        }
    return {
        "existe": True,
        "colecao": colecao,
        "versao": versao,
        "trechos": total,
        "caminho": "pgvector",
        "aviso": None,
    }


def _montar_metadados_pg(linha: tuple) -> tuple[str, dict[str, Any], float]:
    (
        chunk_id, versao_pub, sha, artigo_id, secao_id, secao,
        pagina, ordem_chunk, texto, licenca, tema, titulo, ano, doi, url,
        idioma, fonte, autores, revista, versao_chunker, metadados_raw, distancia,
    ) = linha
    extras = _json_obj(metadados_raw)
    meta: dict[str, Any] = dict(extras) if isinstance(extras, dict) else {}
    meta.update({
        "source": str(meta.get("source") or artigo_id),
        "artigo_id": str(artigo_id),
        "doc_id": str(sha or ""),
        "chunk_id": str(chunk_id),
        "versao_publicacao": str(versao_pub),
        "secao_id": str(secao_id or ""),
        "secao": str(secao or ""),
        "pagina": int(pagina or 0),
        "ordem_chunk": int(ordem_chunk or 0),
        "licenca": str(licenca or ""),
        "tema": str(tema or ""),
        "titulo": str(titulo or ""),
        "versao_chunker": str(versao_chunker or ""),
    })
    for chave, valor in (
        ("doi", doi),
        ("url", url),
        ("idioma", idioma),
        ("fonte", fonte),
        ("autores", autores),
        ("revista", revista),
    ):
        if valor:
            meta[chave] = str(valor)
    if ano:
        meta["ano"] = int(ano)
    return str(texto), meta, float(distancia)


def _ajustar_busca_hnsw(conn) -> None:
    conn.execute("SET LOCAL hnsw.ef_search = 100")
    try:
        conn.execute("SAVEPOINT sp_hnsw_iter")
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        conn.execute("RELEASE SAVEPOINT sp_hnsw_iter")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT sp_hnsw_iter")


def buscar(consulta: str, k: int | None = None) -> list[tuple[Document, float]]:
    """(trecho, distância L2 ao quadrado) dos k mais próximos no pgvector, do mais perto para o mais longe."""
    limite = int(k or settings.top_k)
    estado = estado_colecao_ativa() or {}
    versao = str(estado.get("versao") or settings.rag_versao_padrao)
    modelo = str(estado.get("embedding_model") or settings.ollama_embedding_model)
    vetor = _embutir_consulta(consulta, modelo)
    v_lit = _formatar_vetor(vetor)

    with _conectar_pg() as conn:
        with conn.transaction():
            _ajustar_busca_hnsw(conn)
            linhas = conn.execute(
                """
                SELECT chunk_id, versao_publicacao, content_sha256, artigo_id, secao_id, secao,
                       pagina, ordem_chunk, texto, licenca, tema, titulo, ano, doi, url,
                       idioma, fonte, autores, revista, versao_chunker, metadados,
                       power(embedding <-> %s::vector, 2) AS distancia
                  FROM rag.chunks
                 WHERE versao_publicacao = %s
                 ORDER BY embedding <-> %s::vector
                 LIMIT %s
                """,
                (v_lit, versao, v_lit, limite),
            ).fetchall()

    resultado: list[tuple[Document, float]] = []
    for linha in linhas:
        texto, meta, distancia = _montar_metadados_pg(linha)
        resultado.append((Document(page_content=texto, metadata=meta), distancia))
    return resultado


def corte_porteiro() -> float | None:
    """Corte do porteiro: manual (`PORTEIRO_TAU`), publicação ativa (`rag.publicacao_ativa`) ou calibrado."""
    valor = settings.porteiro_tau.strip().lower()
    if valor in ("desligado", "off"):
        return None
    if valor:
        return float(valor.replace(",", "."))
    estado = estado_colecao_ativa()
    if estado and estado.get("tau") is not None:
        return float(estado["tau"])
    return PORTEIRO_TAU_CALIBRADO.get(settings.ollama_embedding_model.split(":")[0])


def barrada(d1: float) -> bool:
    tau = corte_porteiro()
    return tau is not None and d1 > tau


# Registro na porta usada pelos agentes
import sys as _sys  # noqa: E402

from app.core import busca_cientifica as _porta  # noqa: E402

_porta.registrar(_sys.modules[__name__])
