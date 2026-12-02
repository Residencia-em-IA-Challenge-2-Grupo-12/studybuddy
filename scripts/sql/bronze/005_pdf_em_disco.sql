-- PDFs em disco (dados/pdfs/<hash>.pdf); o banco guarda o caminho. Linhas antigas podem ter o BYTEA.
ALTER TABLE bronze.documentos_brutos ALTER COLUMN pdf DROP NOT NULL;
ALTER TABLE bronze.documentos_brutos ADD COLUMN IF NOT EXISTS caminho TEXT;
ALTER TABLE bronze.documentos_brutos ADD COLUMN IF NOT EXISTS candidato_id BIGINT REFERENCES bronze.candidatos (id);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'documentos_brutos_pdf_ou_caminho') THEN
        ALTER TABLE bronze.documentos_brutos
            ADD CONSTRAINT documentos_brutos_pdf_ou_caminho CHECK (pdf IS NOT NULL OR caminho IS NOT NULL);
    END IF;
END $$;
