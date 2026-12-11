"""Repositório pgvector isolado por estudante para materiais enviados ([6.4], [18.3], [18.5]).

Os trechos ficam em `app.material_trechos` (`vector(1024)` + HNSW L2), fisicamente separados da
base científica (`rag.chunks`) e protegidos por dupla barreira:
  1. filtro explícito `WHERE estudante_id = %s` em toda consulta e escrita;
  2. Row-Level Security (`set_config('app.estudante_id', estudante_id, true)` na transação).
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from langchain_core.documents import Document

from app.core.config import settings
from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.rag import repository as rag_repository

from .leitor_documentos import ler_documento_material
from .leitor_pdf import PaginaPDFExtraida, ler_pdf

logger = logging.getLogger("studybuddy.multimodal.materiais")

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


class _EmprestimoConexao:
    """Wrapper para usar uma conexão injetada em testes sem fechá-la ao sair do `with`."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def __enter__(self):
        return self._conn

    def __exit__(self, *_a):
        return False


class RepositorioMateriaisPgvector:
    """Repositório de materiais do estudante no PostgreSQL + pgvector (`app.material_trechos`)."""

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
        exigir_conta: bool = False,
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
                if exigir_conta and conn.execute(
                    "SELECT 1 FROM app.contas WHERE estudante_id = %s AND deletando_em IS NULL FOR UPDATE",
                    (est_id,),
                ).fetchone() is None:
                    raise ContaIndisponivelError("Conta indisponível para confirmar a extração.")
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
                        # Material que estava em outro documento: apagar o vínculo antigo dispara o trigger
                        # AFTER DELETE, que remove o documento anterior (e os trechos, em cascata) se ele ficou
                        # sem material. Um UPDATE do vínculo não dispararia a limpeza e deixaria trechos órfãos.
                        conn.execute(
                            """
                            DELETE FROM app.documento_materiais
                             WHERE estudante_id = %s AND material_id = %s AND documento_id <> %s
                            """,
                            (est_id, mid, documento_id),
                        )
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
            "Documento indexado (%d páginas, %d trechos)",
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
        """Remove vínculo do material; se era o último do documento, trigger + CASCADE apagam os trechos."""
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
        """Remove vínculos dos materiais excluídos; trigger + CASCADE apagam documentos/trechos órfãos."""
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

    def listar_documentos_metadados(self, estudante_id: str) -> list[dict[str, Any]]:
        """Retorna metadados dos documentos do estudante (arquivo, data, trechos e materiais vinculados)."""
        est_id = _validar_estudante_id(estudante_id)
        with self._abrir_conexao() as conn:
            with conn.transaction():
                self._definir_contexto_rls(conn, est_id)
                linhas = conn.execute(
                    """
                    SELECT d.documento_id,
                           d.arquivo,
                           d.sha256,
                           d.criado_em,
                           COALESCE(
                               (SELECT array_agg(dm.material_id ORDER BY dm.material_id)
                                  FROM app.documento_materiais dm
                                 WHERE dm.estudante_id = d.estudante_id
                                   AND dm.documento_id = d.documento_id),
                               ARRAY[]::text[]
                           ) AS materiais_vinculados,
                           (SELECT count(*)
                              FROM app.material_trechos mt
                             WHERE mt.estudante_id = d.estudante_id
                               AND mt.documento_id = d.documento_id) AS trechos_indexados
                      FROM app.documentos d
                     WHERE d.estudante_id = %s
                     ORDER BY d.criado_em DESC, d.documento_id ASC
                    """,
                    (est_id,),
                ).fetchall()
        saida: list[dict[str, Any]] = []
        for doc_id, arquivo, sha256, criado_em, materiais_vinculados, trechos_indexados in linhas:
            criado_str = criado_em.isoformat() if hasattr(criado_em, "isoformat") else (str(criado_em) if criado_em else None)
            saida.append(
                {
                    "documento_id": str(doc_id),
                    "nome_arquivo": str(arquivo),
                    "sha256": str(sha256 or ""),
                    "criado_em": criado_str,
                    "materiais_vinculados": [str(m) for m in (materiais_vinculados or [])],
                    "trechos_indexados": int(trechos_indexados or 0),
                }
            )
        return saida


def criar_repositorio_materiais() -> RepositorioMateriaisPgvector:
    """Fábrica do repositório vetorial de materiais do estudante no PostgreSQL + pgvector."""
    return RepositorioMateriaisPgvector(database_url=settings.database_url)
