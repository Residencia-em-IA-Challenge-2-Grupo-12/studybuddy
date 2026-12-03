-- Metadados como vieram da fonte (título, autores, ano, tema da busca). A silver usa para o catálogo.
ALTER TABLE bronze.documentos_brutos ADD COLUMN IF NOT EXISTS metadados JSONB;
