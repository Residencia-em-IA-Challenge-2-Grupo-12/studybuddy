"""Geração reproduzível e idempotente do índice vetorial ChromaDB a partir de `api/data/`.

Substitui a dependência do notebook `pesquisa/rag_pipeline_semana2.ipynb` para subir a aplicação
do zero (`make indice` ou `python -m app.modules.rag.indice`).

Características:
- Lê documentos `.txt`/`.md` (e `.pdf` quando presentes) em `api/data/` em ordem determinística.
- Segmenta com hierarquia recursiva (`chunk_size=500`, `chunk_overlap=50`), preservando `source`,
  `artigo_id`, `chunk_id` e `start_index` no formato esperado por `rag/fontes.py` e `rag/verificador.py`.
- Idempotente: usa IDs determinísticos + `upsert` + remoção de trechos órfãos, de modo que rodar
  várias vezes nunca duplica chunks.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
import time
from typing import Any

from app.core.config import API_DIR, settings
from app.modules.rag import repository

logger = logging.getLogger("studybuddy.rag.indice")

# Os 20 resumos da demo offline saíram de api/data/ quando os agentes passaram a citar a ouro
DEFAULT_DATA_DIR = API_DIR.parent / "pesquisa" / "dados" / "base_legada"
DEFAULT_CHUNK_SIZE = 500
DEFAULT_CHUNK_OVERLAP = 50
SEPARADORES_RECURSIVOS: tuple[str, ...] = ("\n\n", "\n", ". ", " ", "")
EXTENSOES_SUPORTADAS = frozenset({".txt", ".md", ".pdf"})
_ARTIGO_ID_RE = re.compile(r"^(artigo_\d+)", re.IGNORECASE)


@dataclass(frozen=True)
class ResumoIndexacao:
    data_dir: str
    chroma_dir: str
    colecao: str
    arquivos_lidos: int
    trechos_gravados: int
    trechos_removidos: int
    total_na_colecao: int
    segundos: float


def extrair_artigo_id(nome_arquivo: str) -> str:
    """Extrai prefixo `artigo_NN` quando presente, ou usa o stem do arquivo."""
    m = _ARTIGO_ID_RE.match(nome_arquivo)
    if m:
        return m.group(1).lower()
    return Path(nome_arquivo).stem


def _dividir_recursivo(texto: str, chunk_size: int, separadores: tuple[str, ...]) -> list[str]:
    if len(texto) <= chunk_size:
        return [texto] if texto else []
    if not separadores:
        return [texto[i : i + chunk_size] for i in range(0, len(texto), chunk_size)]

    sep = separadores[0]
    resto = separadores[1:]
    if sep == "":
        return [texto[i : i + chunk_size] for i in range(0, len(texto), chunk_size)]

    if sep not in texto:
        return _dividir_recursivo(texto, chunk_size, resto)

    partes_brutas = texto.split(sep)
    blocos: list[str] = []
    for idx, parte in enumerate(partes_brutas):
        pedaco = parte if idx == len(partes_brutas) - 1 else parte + sep
        if not pedaco:
            continue
        if len(pedaco) <= chunk_size:
            blocos.append(pedaco)
        else:
            blocos.extend(_dividir_recursivo(pedaco, chunk_size, resto))

    # Agrupa pedaços adjacentes até caber em chunk_size
    agrupados: list[str] = []
    atual = ""
    for bloco in blocos:
        if not atual:
            atual = bloco
        elif len(atual) + len(bloco) <= chunk_size:
            atual += bloco
        else:
            agrupados.append(atual)
            atual = bloco
    if atual:
        agrupados.append(atual)
    return agrupados


def segmentar_texto(
    texto: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[tuple[str, int]]:
    """Segmenta `texto` em `(trecho, start_index)` respeitando `chunk_size` e `chunk_overlap`."""
    limpo = texto.strip()
    if not limpo:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size deve ser positivo")
    overlap = max(0, min(chunk_overlap, chunk_size - 1))

    if len(limpo) <= chunk_size:
        return [(limpo, 0)]

    base = _dividir_recursivo(limpo, chunk_size, SEPARADORES_RECURSIVOS)
    resultado: list[tuple[str, int]] = []
    cursor = 0
    for idx, bloco in enumerate(base):
        pos = limpo.find(bloco, cursor)
        if pos == -1:
            pos = cursor
        if idx > 0 and overlap > 0:
            inicio = max(0, pos - overlap)
            trecho = limpo[inicio : pos + len(bloco)].strip()
            if len(trecho) > chunk_size:
                trecho = bloco.strip()
                inicio = pos
        else:
            inicio = pos
            trecho = bloco.strip()
        if trecho:
            resultado.append((trecho, inicio))
        cursor = pos + len(bloco)
    return resultado


def _ler_arquivo_fonte(caminho: Path) -> str:
    sufixo = caminho.suffix.lower()
    if sufixo in {".txt", ".md"}:
        return caminho.read_text(encoding="utf-8")
    if sufixo == ".pdf":
        from pypdf import PdfReader

        leitor = PdfReader(str(caminho))
        return "\n\n".join((p.extract_text() or "").strip() for p in leitor.pages if (p.extract_text() or "").strip())
    return ""


def listar_arquivos_dados(data_dir: Path) -> list[Path]:
    """Lista arquivos suportados em `data_dir` em ordem determinística."""
    if not data_dir.is_dir():
        raise FileNotFoundError(f"Diretório de dados não encontrado: {data_dir}")
    arquivos = [
        p
        for p in sorted(data_dir.iterdir(), key=lambda x: x.name.lower())
        if p.is_file() and p.suffix.lower() in EXTENSOES_SUPORTADAS
    ]
    if not arquivos:
        raise ValueError(f"Nenhum documento suportado (.txt, .md, .pdf) encontrado em {data_dir}")
    return arquivos


def _embeddings_padrao(modelo: str | None = None):
    from langchain_ollama import OllamaEmbeddings

    return OllamaEmbeddings(
        model=modelo or settings.ollama_embedding_model,
        base_url=settings.ollama_base_url,
        client_kwargs={"timeout": settings.ollama_timeout_embedding},
    )


_DDL_RAG_PG = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS rag;

CREATE TABLE IF NOT EXISTS rag.chunks (
    versao_publicacao TEXT NOT NULL,
    chunk_id          TEXT NOT NULL,
    content_sha256    TEXT NOT NULL DEFAULT '',
    artigo_id         TEXT NOT NULL,
    secao_id          TEXT NOT NULL DEFAULT '',
    secao             TEXT NOT NULL DEFAULT '',
    pagina            INTEGER NOT NULL DEFAULT 0,
    ordem_chunk       INTEGER NOT NULL DEFAULT 0,
    texto             TEXT NOT NULL,
    licenca           TEXT NOT NULL DEFAULT '',
    tema              TEXT NOT NULL DEFAULT '',
    titulo            TEXT NOT NULL DEFAULT '',
    ano               INTEGER NOT NULL DEFAULT 0,
    doi               TEXT NOT NULL DEFAULT '',
    url               TEXT NOT NULL DEFAULT '',
    idioma            TEXT NOT NULL DEFAULT '',
    fonte             TEXT NOT NULL DEFAULT '',
    autores           TEXT NOT NULL DEFAULT '',
    revista           TEXT NOT NULL DEFAULT '',
    versao_chunker    TEXT NOT NULL DEFAULT '',
    metadados         JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding         vector(1024) NOT NULL,
    criado_em         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (versao_publicacao, chunk_id)
);

CREATE INDEX IF NOT EXISTS ix_rag_chunks_embedding_hnsw
    ON rag.chunks USING hnsw (embedding vector_l2_ops);

CREATE INDEX IF NOT EXISTS ix_rag_chunks_versao_tema
    ON rag.chunks (versao_publicacao, tema);

CREATE TABLE IF NOT EXISTS rag.publicacao_ativa (
    id                 SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    versao_publicacao  TEXT NOT NULL,
    colecao            TEXT NOT NULL,
    embedding_model    TEXT NOT NULL DEFAULT 'bge-m3',
    metrica_distancia  TEXT NOT NULL DEFAULT 'l2_quadrado',
    tau                DOUBLE PRECISION,
    chunk_size         INTEGER NOT NULL DEFAULT 0,
    chunk_overlap      INTEGER NOT NULL DEFAULT 0,
    versao_chunker     TEXT NOT NULL DEFAULT '',
    total_docs         INTEGER NOT NULL DEFAULT 0,
    total_chunks       INTEGER NOT NULL DEFAULT 0,
    portao             JSONB,
    anterior           JSONB,
    historico          JSONB NOT NULL DEFAULT '[]'::jsonb,
    publicado_em       TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em      TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def _preparar_trechos(
    origem: Path,
    *,
    chunk_size: int,
    chunk_overlap: int,
) -> tuple[list[Path], list[str], list[str], list[dict[str, Any]]]:
    arquivos = listar_arquivos_dados(origem)
    ids: list[str] = []
    documentos: list[str] = []
    metadados: list[dict[str, Any]] = []

    chunk_global = 0
    for arq in arquivos:
        texto = _ler_arquivo_fonte(arq)
        partes = segmentar_texto(texto, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
        artigo_id = extrair_artigo_id(arq.name)
        sha_arquivo = hashlib.sha256(texto.encode("utf-8")).hexdigest()[:16]
        for idx_local, (trecho, start_index) in enumerate(partes):
            chunk_uid = f"{arq.name}::c{idx_local:04d}"
            ids.append(chunk_uid)
            documentos.append(trecho)
            metadados.append(
                {
                    "source": arq.name,
                    "artigo_id": artigo_id,
                    "chunk_id": chunk_global,
                    "chunk_local": idx_local,
                    "start_index": start_index,
                    "content_sha256": sha_arquivo,
                }
            )
            chunk_global += 1

    if not documentos:
        raise ValueError(f"Os arquivos em {origem} não continham texto indexável.")
    return arquivos, ids, documentos, metadados


def gerar_indice_pg(
    *,
    database_url: str | None = None,
    data_dir: Path | str | None = None,
    colecao: str | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    embedding_function: Any | None = None,
    ativar: bool = True,
    conexao: Any | None = None,
) -> ResumoIndexacao:
    """Gera ou atualiza o índice da base legada no PostgreSQL + pgvector de forma idempotente."""
    inicio = time.perf_counter()
    origem = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    versao = colecao or settings.chroma_collection

    arquivos, ids, documentos, metadados = _preparar_trechos(
        origem, chunk_size=chunk_size, chunk_overlap=chunk_overlap
    )
    emb = embedding_function or _embeddings_padrao()
    vetores = emb.embed_documents(documentos)

    def _executar(conn) -> tuple[int, int]:
        conn.execute(_DDL_RAG_PG)
        with conn.transaction():
            removidos_row = conn.execute(
                """
                DELETE FROM rag.chunks
                 WHERE versao_publicacao = %s
                   AND NOT (chunk_id = ANY(%s))
                """,
                (versao, ids),
            )
            removidos = int(removidos_row.rowcount or 0)

            for chunk_uid, trecho, meta, vetor in zip(ids, documentos, metadados, vetores):
                v_lit = repository._formatar_vetor(vetor)
                conn.execute(
                    """
                    INSERT INTO rag.chunks (
                        versao_publicacao, chunk_id, content_sha256, artigo_id,
                        ordem_chunk, texto, metadados, embedding
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::vector)
                    ON CONFLICT (versao_publicacao, chunk_id) DO UPDATE SET
                        content_sha256 = EXCLUDED.content_sha256,
                        artigo_id      = EXCLUDED.artigo_id,
                        ordem_chunk    = EXCLUDED.ordem_chunk,
                        texto          = EXCLUDED.texto,
                        metadados      = EXCLUDED.metadados,
                        embedding      = EXCLUDED.embedding
                    """,
                    (
                        versao,
                        chunk_uid,
                        meta["content_sha256"],
                        meta["artigo_id"],
                        int(meta["chunk_local"]),
                        trecho,
                        json.dumps(meta, ensure_ascii=False),
                        v_lit,
                    ),
                )

            total_row = conn.execute(
                "SELECT count(*) FROM rag.chunks WHERE versao_publicacao = %s",
                (versao,),
            ).fetchone()
            total = int(total_row[0]) if total_row else 0

            if ativar:
                atual = conn.execute(
                    "SELECT versao_publicacao FROM rag.publicacao_ativa WHERE id = 1"
                ).fetchone()
                if atual is None or atual[0] == versao:
                    modelo = settings.ollama_embedding_model
                    tau = repository.PORTEIRO_TAU_CALIBRADO.get(modelo.split(":")[0])
                    agora = datetime.now(timezone.utc)
                    conn.execute(
                        """
                        INSERT INTO rag.publicacao_ativa (
                            id, versao_publicacao, colecao, embedding_model, metrica_distancia,
                            tau, chunk_size, chunk_overlap, versao_chunker, total_docs,
                            total_chunks, publicado_em, atualizado_em
                        )
                        VALUES (1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            versao_publicacao = EXCLUDED.versao_publicacao,
                            colecao           = EXCLUDED.colecao,
                            embedding_model   = EXCLUDED.embedding_model,
                            metrica_distancia = EXCLUDED.metrica_distancia,
                            tau               = EXCLUDED.tau,
                            chunk_size        = EXCLUDED.chunk_size,
                            chunk_overlap     = EXCLUDED.chunk_overlap,
                            versao_chunker    = EXCLUDED.versao_chunker,
                            total_docs        = EXCLUDED.total_docs,
                            total_chunks      = EXCLUDED.total_chunks,
                            atualizado_em     = EXCLUDED.atualizado_em
                        """,
                        (
                            versao, versao, modelo, repository.METRICA_DISTANCIA,
                            tau, chunk_size, chunk_overlap, "legada-recursiva-v1",
                            len(arquivos), total, agora, agora,
                        ),
                    )
        return removidos, total

    if conexao is not None:
        removidos, total_final = _executar(conexao)
    else:
        with repository._conectar_pg(database_url) as conn:
            removidos, total_final = _executar(conn)

    repository.limpar_cache_vectorstore()
    segundos = round(time.perf_counter() - inicio, 2)
    logger.info(
        "Índice pgvector gerado (versão=%s): %d arquivos, %d chunks gravados, %d órfãos removidos, total=%d (%.2fs)",
        versao, len(arquivos), len(ids), removidos, total_final, segundos,
    )
    return ResumoIndexacao(
        data_dir=str(origem),
        chroma_dir="pgvector",
        colecao=versao,
        arquivos_lidos=len(arquivos),
        trechos_gravados=len(ids),
        trechos_removidos=removidos,
        total_na_colecao=total_final,
        segundos=segundos,
    )


def gerar_indice(
    *,
    data_dir: Path | str | None = None,
    chroma_dir: Path | str | None = None,
    colecao: str | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    embedding_function: Any | None = None,
    client: Any | None = None,
    database_url: str | None = None,
) -> ResumoIndexacao:
    """Gera ou atualiza o índice da base legada de forma idempotente (pgvector ou fallback Chroma)."""
    if database_url or (chroma_dir is None and client is None and repository.usar_pgvector()):
        return gerar_indice_pg(
            database_url=database_url,
            data_dir=data_dir,
            colecao=colecao,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            embedding_function=embedding_function,
        )

    import chromadb

    inicio = time.perf_counter()
    origem = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
    destino = Path(chroma_dir) if chroma_dir is not None else Path(settings.chroma_dir)
    nome_colecao = colecao or settings.chroma_collection

    arquivos, ids, documentos, metadados = _preparar_trechos(
        origem, chunk_size=chunk_size, chunk_overlap=chunk_overlap
    )

    emb = embedding_function or _embeddings_padrao()
    vetores = emb.embed_documents(documentos)

    if client is None:
        destino.mkdir(parents=True, exist_ok=True)
        chroma_client = chromadb.PersistentClient(path=str(destino))
    else:
        chroma_client = client

    col = chroma_client.get_or_create_collection(name=nome_colecao, metadata={"hnsw:space": "l2"})

    # Idempotência: upsert dos IDs determinísticos + remoção de qualquer ID órfão de execuções anteriores
    existentes = set((col.get(include=[]).get("ids")) or [])
    novos_set = set(ids)
    orfaos = sorted(existentes - novos_set)
    if orfaos:
        col.delete(ids=orfaos)

    col.upsert(ids=ids, documents=documentos, embeddings=vetores, metadatas=metadados)
    total_final = int(col.count())
    repository.limpar_cache_vectorstore()

    segundos = round(time.perf_counter() - inicio, 2)
    logger.info(
        "Índice ChromaDB gerado em %s (coleção=%s): %d arquivos, %d chunks gravados, %d órfãos removidos, total=%d (%.2fs)",
        destino,
        nome_colecao,
        len(arquivos),
        len(ids),
        len(orfaos),
        total_final,
        segundos,
    )
    return ResumoIndexacao(
        data_dir=str(origem),
        chroma_dir=str(destino),
        colecao=nome_colecao,
        arquivos_lidos=len(arquivos),
        trechos_gravados=len(ids),
        trechos_removidos=len(orfaos),
        total_na_colecao=total_final,
        segundos=segundos,
    )


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(
        description="Gera o índice vetorial da base legada de forma reproduzível e idempotente."
    )
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Diretório com os documentos de entrada.")
    parser.add_argument("--database-url", default="", help="URL do Postgres/pgvector (padrão: DATABASE_URL).")
    parser.add_argument("--destino", choices=("auto", "pgvector", "chroma"), default="auto")
    parser.add_argument("--chroma-dir", type=Path, default=None, help="Diretório do ChromaDB (modo legado).")
    parser.add_argument("--colecao", default=settings.chroma_collection, help="Versão/coleção do índice.")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--chunk-overlap", type=int, default=DEFAULT_CHUNK_OVERLAP)
    args = parser.parse_args(argv)

    usar_pg = args.destino == "pgvector" or (
        args.destino == "auto" and bool(args.database_url or repository.usar_pgvector())
    )
    if usar_pg:
        resumo = gerar_indice_pg(
            database_url=args.database_url or None,
            data_dir=args.data_dir,
            colecao=args.colecao,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
        )
    else:
        resumo = gerar_indice(
            data_dir=args.data_dir,
            chroma_dir=args.chroma_dir,
            colecao=args.colecao,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
        )
    print(
        f"Índice pronto em {resumo.chroma_dir} (coleção={resumo.colecao}): "
        f"{resumo.arquivos_lidos} arquivos, {resumo.total_na_colecao} chunks ({resumo.segundos:.2f}s)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
