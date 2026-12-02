-- Candidatos encontrados pela busca. É a fila do download: guarda a nota de relevância de todos,
-- então dá para mudar o corte sem buscar de novo.
CREATE TABLE IF NOT EXISTS bronze.candidatos (
    id            BIGSERIAL PRIMARY KEY,
    source_url    TEXT NOT NULL UNIQUE,
    fonte         TEXT NOT NULL,
    doi           TEXT,
    licenca       TEXT,
    origem        TEXT NOT NULL DEFAULT 'automatica' CHECK (origem IN ('curada', 'automatica')),
    tema          TEXT NOT NULL,
    metadados     JSONB,
    relevancia    REAL,                                  -- NULL: ainda não avaliado
    pdf_pendente  BOOLEAN NOT NULL DEFAULT false,         -- source_url é a página do artigo, não o PDF
    status        TEXT NOT NULL DEFAULT 'pendente'
                  CHECK (status IN ('pendente', 'baixado', 'rejeitado')),
    motivo        TEXT,
    tentativas    INT NOT NULL DEFAULT 0,
    run_id        UUID REFERENCES bronze.execucoes (run_id),
    descoberto_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- O mesmo artigo vindo de duas fontes (mesmo DOI) vira um candidato só
CREATE UNIQUE INDEX IF NOT EXISTS candidatos_doi_uidx ON bronze.candidatos (doi) WHERE doi IS NOT NULL;
CREATE INDEX IF NOT EXISTS candidatos_fila_idx ON bronze.candidatos (status, relevancia DESC);
CREATE INDEX IF NOT EXISTS candidatos_tema_idx ON bronze.candidatos (tema);

-- Até onde cada busca (fonte + tema + termo) já paginou: a coleta retoma daqui
CREATE TABLE IF NOT EXISTS bronze.cursores (
    fonte         TEXT NOT NULL,
    tema          TEXT NOT NULL,
    termo         TEXT NOT NULL,
    cursor        TEXT,
    esgotado      BOOLEAN NOT NULL DEFAULT false,
    paginas       INT NOT NULL DEFAULT 0,
    atualizado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (fonte, tema, termo)
);
