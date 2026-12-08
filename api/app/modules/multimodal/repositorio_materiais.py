"""Repositório ChromaDB separado por estudante para perguntas sobre materiais enviados ([6.4]).

Cada estudante possui sua própria coleção (`materiais_<slug>_<hash do estudante_id>`), fisicamente separada da
base de artigos científicos (`residencia_ia_semana2`) e isolada dos demais estudantes.
Cada trecho guarda metadados de `estudante_id`, `documento_id`, `arquivo`, `source`, `pagina` e `chunk_id`.
Apagar um documento remove todos os seus trechos da coleção do estudante.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from langchain_core.documents import Document

from app.core.config import settings
from app.modules.rag import repository as rag_repository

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
            import chromadb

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
        col = self._colecao(estudante_id)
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
        """Apaga a coleção inteira do estudante ([8.3]). Devolve se havia coleção."""
        nome = nome_colecao_estudante(estudante_id)
        try:
            self._obter_client().delete_collection(nome)
            return True
        except Exception:  # coleção inexistente: nada a apagar
            return False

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


def _validar_estudante_id(estudante_id: str) -> str:
    limpo = (estudante_id or "").strip()
    if not limpo:
        raise ValueError("estudante_id inválido.")
    return limpo


def _formatar_vetor_pg(vetor: Sequence[float]) -> str:
    if not vetor:
        raise ValueError("embedding vazio não pode ser gravado no pgvector")
    partes: list[str] = []
    for x in vetor:
        f = float(x)
        if not math.isfinite(f):
            raise ValueError("embedding contém valor não finito")
        partes.append(repr(f))
    return "[" + ",".join(partes) + "]"


class RepositorioMateriaisPgvector:
    """Repositório de materiais do estudante no PostgreSQL + pgvector (`app.material_trechos` — [18.3]).

    Mantém a mesma interface de `RepositorioMateriaisChroma` (`indexar_paginas`, `buscar`,
    `apagar_documento`, `excluir_estudante`), com isolamento em duas camadas:
    1. filtro explícito `WHERE estudante_id = %s` em toda consulta e escrita;
    2. `set_config('app.estudante_id', estudante_id, true)` na transação para Row-Level Security (RLS).

    Exclusões de documento, último material vinculado ou conta removem `app.material_trechos`
    na mesma transação via chave estrangeira `ON DELETE CASCADE`.
    """

    TABELA_COLECAO = "app.material_trechos"

    def __init__(
        self,
        *,
        database_url: str | None = None,
        conexao: Any | None = None,
        embedding_function: Any | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    ) -> None:
        self._database_url = database_url if database_url is not None else settings.database_url
        self._conexao = conexao
        self._embedding_function = embedding_function
        self._chunk_size = chunk_size
        self._chunk_overlap = chunk_overlap

    def _obter_embeddings(self):
        if self._embedding_function is None:
            self._embedding_function = _embeddings_padrao()
        return self._embedding_function

    def _abrir_conexao(self):
        if self._conexao is not None:
            return _EmprestimoConexao(self._conexao)
        return rag_repository._conectar_pg(self._database_url)

    @staticmethod
    def _definir_contexto_rls(conn, estudante_id: str) -> None:
        conn.execute("SELECT set_config('app.estudante_id', %s, true)", (estudante_id,))

    @staticmethod
    def _ajustar_busca_hnsw(conn) -> None:
        conn.execute("SET LOCAL hnsw.ef_search = 100")
        try:
            conn.execute("SAVEPOINT sp_hnsw_mat_iter")
            conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
            conn.execute("RELEASE SAVEPOINT sp_hnsw_mat_iter")
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT sp_hnsw_mat_iter")

    def indexar_paginas(
        self,
        estudante_id: str,
        paginas: list[PaginaPDFExtraida],
        *,
        documento_id: str,
        nome_arquivo: str,
        sha256: str = "",
        material_ids: list[str] | None = None,
    ) -> RegistroIndexacao:
        """Indexa páginas extraídas em `app.documentos` + `app.material_trechos` numa única transação."""
        est_id = _validar_estudante_id(estudante_id)
        arquivo_limpo = Path(nome_arquivo).name
        docs = segmentar_paginas(
            paginas,
            estudante_id=est_id,
            documento_id=documento_id,
            nome_arquivo=arquivo_limpo,
            chunk_size=self._chunk_size,
            chunk_overlap=self._chunk_overlap,
        )
        vetores: list[list[float]] = []
        if docs:
            emb = self._obter_embeddings()
            vetores = emb.embed_documents([d.page_content for d in docs])

        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                conn.execute(
                    """
                    INSERT INTO app.documentos (estudante_id, documento_id, arquivo, sha256)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (estudante_id, documento_id) DO UPDATE SET
                        arquivo = EXCLUDED.arquivo,
                        sha256  = EXCLUDED.sha256
                    """,
                    (est_id, documento_id, arquivo_limpo, sha256),
                )
                conn.execute(
                    "DELETE FROM app.material_trechos WHERE estudante_id = %s AND documento_id = %s",
                    (est_id, documento_id),
                )
                for doc, vetor in zip(docs, vetores):
                    conn.execute(
                        """
                        INSERT INTO app.material_trechos (
                            estudante_id, documento_id, pagina, chunk_id, arquivo, texto, embedding
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s::vector)
                        """,
                        (
                            est_id,
                            documento_id,
                            int(doc.metadata["pagina"]),
                            int(doc.metadata["chunk_id"]),
                            arquivo_limpo,
                            doc.page_content,
                            _formatar_vetor_pg(vetor),
                        ),
                    )
                if material_ids:
                    for mid in material_ids:
                        conn.execute(
                            """
                            INSERT INTO app.documento_materiais (estudante_id, material_id, documento_id)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (estudante_id, material_id) DO UPDATE SET
                                documento_id = EXCLUDED.documento_id
                            """,
                            (est_id, mid, documento_id),
                        )

        paginas_com_texto = len({d.metadata["pagina"] for d in docs})
        logger.info(
            "Indexado %s em %s para %s (%d páginas, %d trechos)",
            arquivo_limpo,
            self.TABELA_COLECAO,
            est_id,
            paginas_com_texto,
            len(docs),
        )
        return RegistroIndexacao(
            estudante_id=est_id,
            colecao=self.TABELA_COLECAO,
            documento_id=documento_id,
            arquivo=arquivo_limpo,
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
        """Busca trechos APENAS do estudante (filtro SQL + RLS), devolvendo `(Document, distancia_L2_quadrado)`."""
        est_id = _validar_estudante_id(estudante_id)
        limite = int(k or settings.top_k)
        vetor_consulta = self._obter_embeddings().embed_query(consulta)
        v_lit = _formatar_vetor_pg(vetor_consulta)

        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                self._ajustar_busca_hnsw(conn)
                linhas = conn.execute(
                    """
                    SELECT documento_id, pagina, chunk_id, arquivo, texto,
                           power(embedding <-> %s::vector, 2) AS distancia
                      FROM app.material_trechos
                     WHERE estudante_id = %s
                     ORDER BY embedding <-> %s::vector
                     LIMIT %s
                    """,
                    (v_lit, est_id, v_lit, limite),
                ).fetchall()

        pares: list[tuple[Document, float]] = []
        for doc_id, pagina, chunk_id, arquivo, texto, dist in linhas:
            pares.append(
                (
                    Document(
                        page_content=str(texto),
                        metadata={
                            "estudante_id": est_id,
                            "documento_id": str(doc_id),
                            "arquivo": str(arquivo),
                            "source": str(arquivo),
                            "pagina": int(pagina),
                            "chunk_id": int(chunk_id),
                        },
                    ),
                    float(dist),
                )
            )
        return pares

    def apagar_documento(self, estudante_id: str, documento_id: str) -> int:
        """Apaga o documento e seus trechos em `app.material_trechos` na mesma transação (`ON DELETE CASCADE`)."""
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                row = conn.execute(
                    "SELECT count(*) FROM app.material_trechos WHERE estudante_id = %s AND documento_id = %s",
                    (est_id, documento_id),
                ).fetchone()
                total = int(row[0]) if row else 0
                conn.execute(
                    "DELETE FROM app.documentos WHERE estudante_id = %s AND documento_id = %s",
                    (est_id, documento_id),
                )
        if total:
            logger.info("Removidos %d trecho(s) de %s para %s via ON DELETE CASCADE", total, documento_id, est_id)
        return total

    def excluir_estudante(self, estudante_id: str) -> bool:
        """Remove todos os documentos, vínculos e trechos do estudante numa única transação (`ON DELETE CASCADE`)."""
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                res = conn.execute(
                    "DELETE FROM app.documentos WHERE estudante_id = %s",
                    (est_id,),
                )
                return bool(res.rowcount and res.rowcount > 0)

    def desvincular_material(self, estudante_id: str, material_id: str) -> int:
        """Remove vínculo do material em `app.documento_materiais`; se era o último, trigger + CASCADE apagam os trechos."""
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                res = conn.execute(
                    "DELETE FROM app.documento_materiais WHERE estudante_id = %s AND material_id = %s",
                    (est_id, material_id),
                )
                return int(res.rowcount or 0)

    def sincronizar_materiais(self, estudante_id: str, material_ids_restantes: set[str]) -> int:
        """Remove vínculos dos materiais excluídos; trigger + CASCADE apagam documentos/trechos órfãos na mesma transação."""
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                if not material_ids_restantes:
                    res = conn.execute(
                        "DELETE FROM app.documento_materiais WHERE estudante_id = %s",
                        (est_id,),
                    )
                else:
                    res = conn.execute(
                        """
                        DELETE FROM app.documento_materiais
                         WHERE estudante_id = %s
                           AND NOT (material_id = ANY(%s))
                        """,
                        (est_id, sorted(material_ids_restantes)),
                    )
                return int(res.rowcount or 0)

    def contar_trechos(self, estudante_id: str) -> int:
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                row = conn.execute(
                    "SELECT count(*) FROM app.material_trechos WHERE estudante_id = %s",
                    (est_id,),
                ).fetchone()
                return int(row[0]) if row else 0

    def listar_documentos(self, estudante_id: str) -> list[str]:
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                linhas = conn.execute(
                    "SELECT documento_id FROM app.documentos WHERE estudante_id = %s ORDER BY documento_id",
                    (est_id,),
                ).fetchall()
                return [str(doc_id) for (doc_id,) in linhas]


class _EmprestimoConexao:
    """Wrapper para usar uma conexão injetada em testes sem fechá-la ao sair do `with`."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *_a):
        return False


def criar_repositorio_materiais() -> RepositorioMateriaisPgvector | RepositorioMateriaisChroma:
    """Devolve `RepositorioMateriaisPgvector` quando `DATABASE_URL` está ativa (ou fallback Chroma até [18.5])."""
    if rag_repository.usar_pgvector():
        return RepositorioMateriaisPgvector(database_url=settings.database_url)
    return RepositorioMateriaisChroma(persist_directory=settings.chroma_dir)
