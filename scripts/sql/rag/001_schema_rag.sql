-- Base científica vetorial (pgvector) e ponteiro atômico da versão publicada ([18.2]).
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

-- Índice HNSW por distância L2 (usado por `ORDER BY embedding <-> $1`)
CREATE INDEX IF NOT EXISTS ix_rag_chunks_embedding_hnsw
    ON rag.chunks USING hnsw (embedding vector_l2_ops);

CREATE INDEX IF NOT EXISTS ix_rag_chunks_versao_tema
    ON rag.chunks (versao_publicacao, tema);

-- Ponteiro único (id = 1) no lugar de `api/chroma_db/ativa.json`; rollback vira UPDATE.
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
