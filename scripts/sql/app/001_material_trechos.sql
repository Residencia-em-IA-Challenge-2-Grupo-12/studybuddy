-- Materiais enviados pelo estudante no PostgreSQL + pgvector ([18.3]).
-- Substitui as coleções `materiais_<id>` do ChromaDB com isolamento duplo:
--   1. Filtro explícito `WHERE estudante_id = $1` em toda consulta e exclusão;
--   2. Row-Level Security (RLS) usando `current_setting('app.estudante_id', true)`.
-- Exclusões de documento, último material vinculado ou conta removem os trechos na mesma transação via ON DELETE CASCADE.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS app;

CREATE TABLE IF NOT EXISTS app.documentos (
    estudante_id TEXT NOT NULL,
    documento_id TEXT NOT NULL,
    arquivo      TEXT NOT NULL,
    sha256       TEXT NOT NULL DEFAULT '',
    criado_em    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (estudante_id, documento_id)
);

CREATE TABLE IF NOT EXISTS app.documento_materiais (
    estudante_id TEXT NOT NULL,
    material_id  TEXT NOT NULL,
    documento_id TEXT NOT NULL,
    criado_em    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (estudante_id, material_id),
    FOREIGN KEY (estudante_id, documento_id)
        REFERENCES app.documentos (estudante_id, documento_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_app_documento_materiais_doc
    ON app.documento_materiais (estudante_id, documento_id);

CREATE TABLE IF NOT EXISTS app.material_trechos (
    estudante_id TEXT NOT NULL,
    documento_id TEXT NOT NULL,
    pagina       INTEGER NOT NULL,
    chunk_id     INTEGER NOT NULL,
    arquivo      TEXT NOT NULL,
    texto        TEXT NOT NULL,
    embedding    vector(1024) NOT NULL,
    criado_em    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (estudante_id, documento_id, pagina, chunk_id),
    FOREIGN KEY (estudante_id, documento_id)
        REFERENCES app.documentos (estudante_id, documento_id)
        ON DELETE CASCADE
);

-- Índice HNSW por distância L2 (usado por `ORDER BY embedding <-> $1`)
CREATE INDEX IF NOT EXISTS ix_app_material_trechos_embedding_hnsw
    ON app.material_trechos USING hnsw (embedding vector_l2_ops);

CREATE INDEX IF NOT EXISTS ix_app_material_trechos_estudante_doc
    ON app.material_trechos (estudante_id, documento_id);

-- Ao remover o último material vinculado a um documento, apaga o documento na mesma transação
-- e o ON DELETE CASCADE remove automaticamente os trechos em `app.material_trechos`.
CREATE OR REPLACE FUNCTION app.limpar_documento_sem_materiais()
RETURNS TRIGGER AS $$
BEGIN
    DELETE FROM app.documentos d
     WHERE d.estudante_id = OLD.estudante_id
       AND d.documento_id = OLD.documento_id
       AND NOT EXISTS (
           SELECT 1
             FROM app.documento_materiais dm
            WHERE dm.estudante_id = OLD.estudante_id
              AND dm.documento_id = OLD.documento_id
       );
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_app_limpar_documento_sem_materiais ON app.documento_materiais;
CREATE TRIGGER trg_app_limpar_documento_sem_materiais
    AFTER DELETE ON app.documento_materiais
    FOR EACH ROW
    EXECUTE FUNCTION app.limpar_documento_sem_materiais();

-- Segunda barreira de isolamento por estudante: Row-Level Security (RLS)
ALTER TABLE app.documentos ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.documentos FORCE ROW LEVEL SECURITY;

ALTER TABLE app.documento_materiais ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.documento_materiais FORCE ROW LEVEL SECURITY;

ALTER TABLE app.material_trechos ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.material_trechos FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS isolamento_estudante_documentos ON app.documentos;
CREATE POLICY isolamento_estudante_documentos ON app.documentos
    USING (estudante_id = current_setting('app.estudante_id', true))
    WITH CHECK (estudante_id = current_setting('app.estudante_id', true));

DROP POLICY IF EXISTS isolamento_estudante_documento_materiais ON app.documento_materiais;
CREATE POLICY isolamento_estudante_documento_materiais ON app.documento_materiais
    USING (estudante_id = current_setting('app.estudante_id', true))
    WITH CHECK (estudante_id = current_setting('app.estudante_id', true));

DROP POLICY IF EXISTS isolamento_estudante_material_trechos ON app.material_trechos;
CREATE POLICY isolamento_estudante_material_trechos ON app.material_trechos
    USING (estudante_id = current_setting('app.estudante_id', true))
    WITH CHECK (estudante_id = current_setting('app.estudante_id', true));
