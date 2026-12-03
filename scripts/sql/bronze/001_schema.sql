-- Camada bronze: o PDF exatamente como veio da fonte. Nunca é alterado depois de gravado.
CREATE SCHEMA IF NOT EXISTS bronze;

-- Cada execução da esteira (run_id) liga as linhas gravadas ao comando que as gerou
CREATE TABLE IF NOT EXISTS bronze.execucoes (
    run_id        UUID PRIMARY KEY,
    comando       TEXT NOT NULL,
    iniciada_em   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finalizada_em TIMESTAMPTZ,
    status        TEXT NOT NULL DEFAULT 'rodando'
                  CHECK (status IN ('rodando', 'concluida', 'falhou')),
    resumo        JSONB
);
