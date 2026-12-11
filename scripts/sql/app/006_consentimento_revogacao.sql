-- Registro de revogação de consentimento LGPD em app.contas ([19.0]).
BEGIN;

ALTER TABLE app.contas
    ADD COLUMN IF NOT EXISTS consentimento_revogado_em TEXT;

COMMIT;
