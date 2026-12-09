"""Repositório ChromaDB separado por estudante para perguntas sobre materiais enviados ([6.4]).

Cada estudante possui sua própria coleção (`materiais_<slug>_<hash do estudante_id>`), fisicamente separada da
base de artigos científicos (`residencia_ia_semana2`) e isolada dos demais estudantes.
Cada trecho guarda metadados de `estudante_id`, `documento_id`, `arquivo`, `source`, `pagina` e `chunk_id`.
Apagar um documento remove todos os seus trechos da coleção do estudante.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
from chromadb.errors import NotFoundError
from langchain_core.documents import Document

from app.core.config import settings

from .leitor_documentos import ler_documento_material
from .leitor_pdf import PaginaPDFExtraida, ler_pdf

logger = logging.getLogger("studybuddy.multimodal.materiais")

_CARACTERES_COLECAO = re.compile(r"[^a-zA-Z0-9_-]+")
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 50


@dataclass(frozen=True)
class RegistroIndexacao:
    estudante_id: str
    colecao: str
    documento_id: str
    arquivo: str
    paginas_indexadas: int
    trechos_indexados: int
    sha256: str


def nome_colecao_estudante(estudante_id: str) -> str:
    """Gera nome válido e INJETIVO de coleção Chroma por estudante.

    Formato: `materiais_<slug legível até 20 chars>_<sha256(estudante_id)[:32]>` (máx. 63 chars).
    O hash do id exato impede que "ana.silva", "ana_silva" e ids longos colidam.
    """
    if not estudante_id or not estudante_id.strip():
        raise ValueError("estudante_id inválido para nome de coleção.")
    slug = _CARACTERES_COLECAO.sub("_", estudante_id.strip()).strip("_-")[:20].strip("_-")
    digest = hashlib.sha256(estudante_id.encode("utf-8")).hexdigest()[:32]
    nome = f"materiais_{slug}_{digest}" if slug else f"materiais_{digest}"
    if nome == settings.chroma_collection:
        raise ValueError("A coleção de materiais do estudante não pode coincidir com a base de artigos.")
    return nome


def _fatiar_texto(texto: str, chunk_size: int = DEFAULT_CHUNK_SIZE, chunk_overlap: int = DEFAULT_CHUNK_OVERLAP) -> list[str]:
    limpo = texto.strip()
    if not limpo:
        return []
    if len(limpo) <= chunk_size:
        return [limpo]

    passo = max(1, chunk_size - chunk_overlap)
    pedacos: list[str] = []
    inicio = 0
    while inicio < len(limpo):
        fim = min(len(limpo), inicio + chunk_size)
        if fim < len(limpo):
            # Prefere cortar em quebra de linha ou espaço próximo ao fim
            corte = max(limpo.rfind("\n", inicio + passo // 2, fim), limpo.rfind(" ", inicio + passo // 2, fim))
            if corte > inicio:
                fim = corte
        trecho = limpo[inicio:fim].strip()
        if trecho:
            pedacos.append(trecho)
        if fim >= len(limpo):
            break
        inicio = max(inicio + 1, fim - chunk_overlap)
    return pedacos


def segmentar_paginas(
    paginas: list[PaginaPDFExtraida],
    *,
    estudante_id: str,
    documento_id: str,
    nome_arquivo: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[Document]:
    """Segmenta páginas de PDF em trechos com metadados de arquivo e página."""
    arquivo_limpo = Path(nome_arquivo).name
    docs: list[Document] = []
    for pag in paginas:
        for idx, trecho in enumerate(_fatiar_texto(pag.texto, chunk_size=chunk_size, chunk_overlap=chunk_overlap)):
            docs.append(
                Document(
                    page_content=trecho,
                    metadata={
                        "estudante_id": estudante_id,
                        "documento_id": documento_id,
                        "arquivo": arquivo_limpo,
                        "source": arquivo_limpo,
                        "pagina": int(pag.numero),
                        "chunk_id": idx,
                    },
                )
            )
    return docs


def _embeddings_padrao():
    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(
        model=settings.ollama_embedding_model,
        base_url=settings.ollama_base_url,
        client_kwargs={"timeout": settings.ollama_timeout_embedding},
    )


class RepositorioMateriaisChroma:
    """Acesso ao ChromaDB para materiais enviados, com uma coleção isolada por estudante."""

    def __init__(
        self,
        *,
        persist_directory: str | Path | None = None,
        client: Any | None = None,
        embedding_function: Any | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    ) -> None:
        self._persist_directory = Path(persist_directory) if persist_directory is not None else settings.chroma_dir
        self._client = client
        self._embedding_function = embedding_function
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def _obter_client(self):
        if self._client is None:
            self._persist_directory.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self._persist_directory))
        return self._client

    def _obter_embeddings(self):
        if self._embedding_function is None:
            self._embedding_function = _embeddings_padrao()
        return self._embedding_function

    def _colecao(self, estudante_id: str):
        nome = nome_colecao_estudante(estudante_id)
        return self._obter_client().get_or_create_collection(name=nome, metadata={"hnsw:space": "l2"})

    def indexar_paginas(
        self,
        estudante_id: str,
        paginas: list[PaginaPDFExtraida],
        *,
        documento_id: str,
        nome_arquivo: str,
        sha256: str = "",
    ) -> RegistroIndexacao:
        """Indexa páginas já extraídas na coleção exclusiva `materiais_<estudante_id>`."""
        colecao_nome = nome_colecao_estudante(estudante_id)
        col = self._colecao(estudante_id)

        # Remove versão anterior do mesmo documento para evitar trechos duplicados
        col.delete(where={"$and": [{"estudante_id": estudante_id}, {"documento_id": documento_id}]})

        docs = segmentar_paginas(
            paginas,
            estudante_id=estudante_id,
            documento_id=documento_id,
            nome_arquivo=nome_arquivo,
            chunk_size=self._chunk_size,
            chunk_overlap=self._chunk_overlap,
        )
        if docs:
            emb = self._obter_embeddings()
            textos = [d.page_content for d in docs]
            vetores = emb.embed_documents(textos)
            ids = [f"{documento_id}:p{d.metadata['pagina']}:c{d.metadata['chunk_id']}" for d in docs]
            metadados = [dict(d.metadata) for d in docs]
            col.add(ids=ids, documents=textos, embeddings=vetores, metadatas=metadados)

        paginas_com_texto = len({d.metadata["pagina"] for d in docs})
        logger.info(
            "Indexado %s na coleção %s (%d páginas, %d trechos)",
            nome_arquivo,
            colecao_nome,
            paginas_com_texto,
            len(docs),
        )
        return RegistroIndexacao(
            estudante_id=estudante_id,
            colecao=colecao_nome,
            documento_id=documento_id,
            arquivo=Path(nome_arquivo).name,
            paginas_indexadas=paginas_com_texto,
            trechos_indexados=len(docs),
            sha256=sha256,
        )

    def indexar_pdf(
        self,
        estudante_id: str,
        origem: str | Path | bytes,
        *,
        documento_id: str | None = None,
        nome_arquivo: str | None = None,
    ) -> RegistroIndexacao:
        """Lê um PDF com `pypdf` e indexa seus trechos por página na coleção do estudante."""
        paginas, sha256 = ler_pdf(origem)
        arquivo = nome_arquivo or (Path(origem).name if isinstance(origem, (str, Path)) else "documento.pdf")
        doc_id = documento_id or f"doc-{Path(arquivo).stem}-{sha256[:8]}"
        return self.indexar_paginas(
            estudante_id,
            paginas,
            documento_id=doc_id,
            nome_arquivo=arquivo,
            sha256=sha256,
        )

    def indexar_arquivo(
        self,
        estudante_id: str,
        origem: str | Path | bytes,
        *,
        documento_id: str | None = None,
        nome_arquivo: str | None = None,
    ) -> RegistroIndexacao:
        """Valida e indexa qualquer material textual suportado (PDF, DOCX/PPTX sem macros, TXT/MD)."""
        lido = ler_documento_material(origem, nome_arquivo=nome_arquivo)
        doc_id = documento_id or f"doc-{Path(lido.nome_arquivo).stem}-{lido.sha256[:8]}"
        return self.indexar_paginas(
            estudante_id,
            lido.paginas,
            documento_id=doc_id,
            nome_arquivo=lido.nome_arquivo,
            sha256=lido.sha256,
        )

    def buscar(self, estudante_id: str, consulta: str, *, k: int | None = None) -> list[tuple[Document, float]]:
        """Busca trechos APENAS na coleção do próprio estudante, devolvendo `(Document, distancia_L2)`."""
        col = self._colecao(estudante_id)
        total = col.count()
        if total == 0:
            return []

        limite = min(k or settings.top_k, total)
        vetor_consulta = self._obter_embeddings().embed_query(consulta)
        res = col.query(
            query_embeddings=[vetor_consulta],
            n_results=limite,
            where={"estudante_id": estudante_id},
            include=["documents", "metadatas", "distances"],
        )

        docs_raw = (res.get("documents") or [[]])[0]
        metas_raw = (res.get("metadatas") or [[]])[0]
        dists_raw = (res.get("distances") or [[]])[0]

        pares: list[tuple[Document, float]] = []
        for texto, meta, dist in zip(docs_raw, metas_raw, dists_raw):
            pares.append((Document(page_content=texto, metadata=dict(meta or {})), float(dist)))
        pares.sort(key=lambda item: item[1])
        return pares

    def apagar_documento(self, estudante_id: str, documento_id: str) -> int:
        """Remove todos os trechos do documento na coleção do estudante. Retorna quantos foram apagados."""
        nome = nome_colecao_estudante(estudante_id)
        if self._client is None and not self._persist_directory.exists():
            return 0
        try:
            col = self._obter_client().get_collection(name=nome)
        except NotFoundError:
            return 0
        existentes = col.get(
            where={"$and": [{"estudante_id": estudante_id}, {"documento_id": documento_id}]}, include=[]
        )
        ids = existentes.get("ids") or []
        if not ids:
            return 0
        col.delete(ids=ids)
        logger.info("Removidos %d trecho(s) de %s na coleção %s", len(ids), documento_id, col.name)
        return len(ids)

    def excluir_estudante(self, estudante_id: str) -> bool:
        """Apaga a coleção inteira e indica se ela existia."""
        nome = nome_colecao_estudante(estudante_id)
        if self._client is None:
            try:
                self._persist_directory.stat()
            except FileNotFoundError:
                return False
        try:
            self._obter_client().delete_collection(name=nome)
        except NotFoundError:
            return False
        return True

    def apagar_colecao_estudante(self, estudante_id: str) -> None:
        self.excluir_estudante(estudante_id)


    def contar_trechos(self, estudante_id: str) -> int:
        if self._client is None and not self._persist_directory.exists():
            return 0
        col = self._colecao(estudante_id)
        return len(col.get(where={"estudante_id": estudante_id}, include=[]).get("ids") or [])

    def listar_documentos(self, estudante_id: str) -> list[str]:
        col = self._colecao(estudante_id)
        dados = col.get(where={"estudante_id": estudante_id}, include=["metadatas"])
        ids = {m["documento_id"] for m in (dados.get("metadatas") or []) if m and m.get("documento_id")}
        return sorted(ids)
