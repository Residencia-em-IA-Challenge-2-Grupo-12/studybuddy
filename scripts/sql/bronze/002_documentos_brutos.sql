CREATE TABLE IF NOT EXISTS bronze.documentos_brutos (
    id             BIGSERIAL PRIMARY KEY,
    fonte          TEXT NOT NULL,                        -- openalex | arxiv | europepmc | unpaywall | curada
    source_url     TEXT NOT NULL,
    doi            TEXT,
    licenca        TEXT,
    origem         TEXT NOT NULL DEFAULT 'automatica'
                   CHECK (origem IN ('curada', 'automatica')),
    content_type   TEXT,
    tamanho_bytes  INT NOT NULL,
    pdf            BYTEA NOT NULL,
    content_sha256 CHAR(64) NOT NULL,
    run_id         UUID NOT NULL REFERENCES bronze.execucoes (run_id),
    received_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_url, content_sha256)
);

CREATE INDEX IF NOT EXISTS documentos_brutos_sha_idx ON bronze.documentos_brutos (content_sha256);
CREATE INDEX IF NOT EXISTS documentos_brutos_doi_idx ON bronze.documentos_brutos (doi);
CREATE INDEX IF NOT EXISTS documentos_brutos_url_idx ON bronze.documentos_brutos (source_url);
