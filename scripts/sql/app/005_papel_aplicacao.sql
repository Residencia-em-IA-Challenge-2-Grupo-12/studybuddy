-- Papel local da API. Execute as migrações e a ingestão com o usuário mantenedor.
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'studybuddy_app') THEN
        CREATE ROLE studybuddy_app;
    END IF;
END;
$$;
ALTER ROLE studybuddy_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD 'studybuddy_app';

CREATE SCHEMA IF NOT EXISTS rag;
CREATE SCHEMA IF NOT EXISTS app;
CREATE SCHEMA IF NOT EXISTS auditoria;

GRANT USAGE ON SCHEMA rag, app, auditoria TO studybuddy_app;
GRANT SELECT ON ALL TABLES IN SCHEMA rag TO studybuddy_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA rag GRANT SELECT ON TABLES TO studybuddy_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app, auditoria TO studybuddy_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app, auditoria TO studybuddy_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA app, auditoria GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO studybuddy_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA app, auditoria GRANT USAGE, SELECT ON SEQUENCES TO studybuddy_app;
COMMIT;
