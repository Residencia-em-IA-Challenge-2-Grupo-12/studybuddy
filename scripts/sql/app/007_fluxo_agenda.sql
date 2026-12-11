BEGIN;

CREATE TABLE IF NOT EXISTS app.fluxo_agenda_registros (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('previa', 'confirmacao')),
    chave TEXT NOT NULL,
    dados JSONB NOT NULL,
    PRIMARY KEY (estudante_id, tipo, chave)
);

ALTER TABLE app.fluxo_agenda_registros ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.fluxo_agenda_registros FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS isolamento_estudante ON app.fluxo_agenda_registros;
CREATE POLICY isolamento_estudante ON app.fluxo_agenda_registros
    USING (estudante_id = NULLIF(current_setting('app.estudante_id', true), ''))
    WITH CHECK (estudante_id = NULLIF(current_setting('app.estudante_id', true), ''));

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'studybuddy_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE app.fluxo_agenda_registros TO studybuddy_app;
    END IF;
END $$;

COMMIT;
