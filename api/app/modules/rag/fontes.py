"""Funções puras sobre trechos (sem LLM, sem banco)."""

import re
from pathlib import PureWindowsPath

from langchain_core.documents import Document


# ID do artigo dentro do nome da fonte: legados (`artigo_01`..`artigo_20`, ou qualquer número com 2+ dígitos)
# e os da camada ouro (`artigo_<sha256[:12]>`). Grupo 1: o identificador sem o prefixo.
ID_ARTIGO = re.compile(r"artigo_([0-9a-f]{8,16}|\d{2,})", re.IGNORECASE)


def nome_fonte(source: str) -> str:
    """'../api/data/artigo_05_x.txt' (ou caminho do Windows) -> 'artigo_05_x.txt'."""
    return PureWindowsPath(source).name


def formatar_trechos(docs: list[Document]) -> str:
    """Igual ao format_retrieved_docs do notebook."""
    partes = []
    for idx, doc in enumerate(docs, start=1):
        source = doc.metadata.get("source", "desconhecida")
        chunk_id = doc.metadata.get("chunk_id", "N/A")
        partes.append(f"--- [Fragmento #{idx} | Fonte: {source} | Chunk ID: {chunk_id}] ---\n{doc.page_content}")
    return "\n\n".join(partes)


def resolver_citadas(citadas: list[str], trechos: list[Document]) -> list[str]:
    """["artigo_03"] -> ["artigo_03_interleaving_rohwer.txt"], com o nome da fonte dos trechos recebidos.

    Vale para os IDs legados e para os da ouro (`artigo_<sha256[:12]>`), sem diferenciar maiúsculas.
    """
    por_id = {}
    for d in trechos:
        fonte = nome_fonte(d.metadata.get("source", ""))
        if (m := ID_ARTIGO.search(fonte)):
            por_id.setdefault(m.group(1).lower(), fonte)
    ids = (c.lower().removeprefix("artigo_") for c in citadas)
    return list(dict.fromkeys(por_id[i] for i in ids if i in por_id))
