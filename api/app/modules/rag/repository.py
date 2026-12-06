"""Acesso ao ChromaDB e ao porteiro de distância. Único ponto do código que toca o índice vetorial."""

import json
import logging
from functools import lru_cache
from pathlib import Path

from langchain_core.documents import Document

from app.core.config import settings

logger = logging.getLogger("studybuddy.rag")

ARQUIVO_ATIVA = "ativa.json"

# Corte calibrado por embedding (pesquisa/metricas/relatorios/comparacao_porteiro.json).
# Cada embedding tem a sua escala de distância: o corte do bge-m3 não vale para outro modelo.
PORTEIRO_TAU_CALIBRADO = {"bge-m3": 1.026}


def estado_colecao_ativa() -> dict | None:
    """Lê `<chroma_dir>/ativa.json` (atualizado atomicamente por `python -m ingestao publicar/rollback`)."""
    arq = Path(settings.chroma_dir) / ARQUIVO_ATIVA
    if not arq.is_file():
        return None
    try:
        dados = json.loads(arq.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) else None
    except (OSError, ValueError) as exc:
        logger.warning("Ignorando ponteiro inválido em %s: %s", arq, exc)
        return None


def colecao_ativa() -> str:
    """Nome da coleção ativa: vem de `ativa.json` quando publicado, ou cai no `CHROMA_COLLECTION` do ambiente."""
    estado = estado_colecao_ativa()
    if estado and estado.get("colecao"):
        return str(estado["colecao"])
    return settings.chroma_collection


@lru_cache(maxsize=8)
def _abrir_vectorstore(chroma_dir_str: str, colecao: str, embedding_model: str, base_url: str, timeout: float):
    """Abre a coleção informada no ChromaDB. Cacheada por nome da coleção para troca/rollback sem reiniciar dados."""
    from langchain_chroma import Chroma
    from langchain_ollama import OllamaEmbeddings

    chroma_dir = Path(chroma_dir_str)
    if not chroma_dir.exists():
        raise RuntimeError(
            f"Índice não encontrado em {chroma_dir}. Gere localmente com `make indice` "
            "(ou `python -m app.modules.rag.indice`) ou publique com `python -m ingestao publicar`."
        )
    emb = OllamaEmbeddings(
        model=embedding_model,
        base_url=base_url,
        client_kwargs={"timeout": timeout},
    )
    vs = Chroma(
        collection_name=colecao,
        embedding_function=emb,
        persist_directory=str(chroma_dir),
    )
    logger.info("ChromaDB aberto: %s / coleção=%s (%s trechos)", chroma_dir, colecao, vs._collection.count())
    return vs


def vectorstore():
    """Abre a coleção ativa do índice. Não reindexa: só lê."""
    estado = estado_colecao_ativa() or {}
    modelo = str(estado.get("embedding_model") or settings.ollama_embedding_model)
    return _abrir_vectorstore(
        str(settings.chroma_dir),
        colecao_ativa(),
        modelo,
        settings.ollama_base_url,
        settings.ollama_timeout_embedding,
    )


def limpar_cache_vectorstore() -> None:
    _abrir_vectorstore.cache_clear()


def status_indice() -> dict[str, object]:
    """Inspeciona o índice ChromaDB ativo em modo somente leitura (sem acionar Ollama nem criar diretórios)."""
    chroma_dir = Path(settings.chroma_dir)
    colecao = colecao_ativa()
    aviso_base = (
        f"Índice vetorial não encontrado ou vazio em {chroma_dir} (coleção '{colecao}'). "
        "Execute 'make indice' (ou 'python -m app.modules.rag.indice') ou 'python -m ingestao publicar'."
    )

    if not chroma_dir.is_dir() or not (chroma_dir / "chroma.sqlite3").is_file():
        return {
            "existe": False,
            "colecao": colecao,
            "trechos": 0,
            "caminho": str(chroma_dir),
            "aviso": aviso_base,
        }

    try:
        import chromadb

        client = chromadb.PersistentClient(path=str(chroma_dir))
        col = client.get_collection(name=colecao)
        total = int(col.count())
    except Exception:
        return {
            "existe": False,
            "colecao": colecao,
            "trechos": 0,
            "caminho": str(chroma_dir),
            "aviso": aviso_base,
        }

    if total <= 0:
        return {
            "existe": False,
            "colecao": colecao,
            "trechos": 0,
            "caminho": str(chroma_dir),
            "aviso": aviso_base,
        }

    return {
        "existe": True,
        "colecao": colecao,
        "trechos": total,
        "caminho": str(chroma_dir),
        "aviso": None,
    }


def buscar(consulta: str, k: int | None = None) -> list[tuple[Document, float]]:
    """(trecho, distância L2) dos k mais próximos, do mais perto para o mais longe."""
    return [(d, float(s)) for d, s in vectorstore().similarity_search_with_score(consulta, k=k or settings.top_k)]


def corte_porteiro() -> float | None:
    """Corte do porteiro: manual (`PORTEIRO_TAU`), manifesto ativo (`ativa.json`) ou corte calibrado do embedding."""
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
