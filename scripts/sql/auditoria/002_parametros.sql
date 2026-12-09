-- Parâmetros da auditoria que precisam sobreviver a reinícios da API ([0.6], [18.4]).
-- `sal_pseudonimo`: sal do HMAC que pseudonimiza o `estudante_id` quando AUDITORIA_SAL não está no .env.
-- Sem ele persistido, o pseudônimo mudaria a cada reinício e a exclusão LGPD não acharia as chamadas antigas.
CREATE SCHEMA IF NOT EXISTS auditoria;

CREATE TABLE IF NOT EXISTS auditoria.parametros (
    chave     TEXT PRIMARY KEY,
    valor     TEXT NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now()
);
