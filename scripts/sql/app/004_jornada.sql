-- Estado da Jornada, isolado por estudante no Postgres.
BEGIN;

CREATE TABLE IF NOT EXISTS app.jornada_oauth_login_estados (
    state_hash TEXT PRIMARY KEY,
    code_verifier_enc BYTEA NOT NULL,
    redirect_uri TEXT NOT NULL,
    escopos TEXT NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    expira_em TIMESTAMPTZ NOT NULL,
    consumido_em TIMESTAMPTZ,
    origem_hash TEXT
);
CREATE INDEX IF NOT EXISTS ix_jornada_login_expira ON app.jornada_oauth_login_estados (expira_em);
CREATE INDEX IF NOT EXISTS ix_jornada_login_origem ON app.jornada_oauth_login_estados (origem_hash, expira_em);

-- O código de troca identifica a conta antes de existir uma sessão. Como em
-- app.sessoes, a autenticação começa pela busca do hash, fora do RLS.
CREATE TABLE IF NOT EXISTS app.jornada_oauth_trocas (
    codigo_hash TEXT PRIMARY KEY,
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    lgpd_pendente BOOLEAN NOT NULL,
    expira_em TIMESTAMPTZ NOT NULL,
    consumido_em TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_jornada_trocas_estudante ON app.jornada_oauth_trocas (estudante_id, expira_em);
CREATE INDEX IF NOT EXISTS ix_jornada_trocas_expira ON app.jornada_oauth_trocas (expira_em);

-- Fila operacional da API, consultada na inicialização sem um titular autenticado.
-- A revogação pode ser repetida mesmo depois de a conta ser apagada.
CREATE TABLE IF NOT EXISTS app.jornada_exclusoes_pendentes (
    estudante_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('revogar_google_ro', 'revogar_google_rw')),
    alvo_id TEXT NOT NULL,
    segredo_enc BYTEA NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (estudante_id, tipo, alvo_id)
);

CREATE TABLE IF NOT EXISTS app.jornada_oauth_agenda_estados (
    state_hash TEXT PRIMARY KEY,
    finalidade TEXT NOT NULL CHECK (finalidade IN ('agenda_google_rw', 'calendarpit')),
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    code_verifier_enc BYTEA NOT NULL,
    redirect_uri TEXT NOT NULL,
    escopos TEXT NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now(),
    expira_em TIMESTAMPTZ NOT NULL,
    consumido_em TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_jornada_agenda_oauth_estudante
    ON app.jornada_oauth_agenda_estados (estudante_id, finalidade, expira_em);

CREATE TABLE IF NOT EXISTS app.jornada_credenciais_escrita (
    estudante_id TEXT PRIMARY KEY REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    provedor TEXT NOT NULL CHECK (provedor IN ('calendarpit', 'google_calendar')),
    calendar_id TEXT NOT NULL,
    access_token_enc BYTEA NOT NULL,
    refresh_token_enc BYTEA,
    escopo TEXT NOT NULL,
    expira_em TIMESTAMPTZ,
    atualizado_em TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS app.jornada_consentimentos_llm (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    ordem INTEGER NOT NULL CHECK (ordem >= 0),
    consentido BOOLEAN NOT NULL,
    versao_termo TEXT NOT NULL,
    registrado_em TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (estudante_id, ordem)
);

CREATE TABLE IF NOT EXISTS app.jornada_compromissos (
    estudante_id TEXT PRIMARY KEY REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    compromissos_json JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS app.jornada_arquivos (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    arquivo_id TEXT NOT NULL,
    nome TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    tamanho_bytes INTEGER NOT NULL CHECK (tamanho_bytes = octet_length(conteudo)),
    criado_em TIMESTAMPTZ NOT NULL,
    conteudo BYTEA NOT NULL,
    PRIMARY KEY (estudante_id, arquivo_id)
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'app.jornada_arquivos'::regclass AND conname = 'ck_jornada_arquivos_limite_conteudo'
    ) THEN
        ALTER TABLE app.jornada_arquivos ADD CONSTRAINT ck_jornada_arquivos_limite_conteudo
            CHECK (octet_length(conteudo) <= 10485760);
    END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS app.jornada_extracoes (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    extracao_id TEXT NOT NULL,
    arquivo_id TEXT,
    extracao_json JSONB NOT NULL,
    confirmacao_json JSONB,
    PRIMARY KEY (estudante_id, extracao_id),
    FOREIGN KEY (estudante_id, arquivo_id)
        REFERENCES app.jornada_arquivos(estudante_id, arquivo_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.jornada_janelas_extraidas (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    janela_id TEXT NOT NULL,
    extracao_id TEXT NOT NULL,
    janela_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, janela_id),
    FOREIGN KEY (estudante_id, extracao_id)
        REFERENCES app.jornada_extracoes(estudante_id, extracao_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.jornada_fontes_materiais (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    fonte_id TEXT NOT NULL,
    material_id TEXT NOT NULL,
    extracao_id TEXT NOT NULL,
    fonte_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, fonte_id),
    FOREIGN KEY (estudante_id, material_id) REFERENCES app.materiais(estudante_id, id) ON DELETE CASCADE,
    FOREIGN KEY (estudante_id, extracao_id)
        REFERENCES app.jornada_extracoes(estudante_id, extracao_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.jornada_checkins_diarios (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    data_referencia DATE NOT NULL,
    checkin_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, data_referencia)
);

CREATE TABLE IF NOT EXISTS app.jornada_checkins_sessoes (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    bloco_ocorrencia_id TEXT NOT NULL,
    planejado_min INTEGER NOT NULL CHECK (planejado_min > 0),
    minutos_reais INTEGER CHECK (minutos_reais IS NULL OR minutos_reais >= 0),
    checkin_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, bloco_ocorrencia_id)
);

DROP TRIGGER IF EXISTS trg_jornada_planejado_imutavel ON app.jornada_checkins_sessoes;
CREATE TRIGGER trg_jornada_planejado_imutavel BEFORE UPDATE OF planejado_min ON app.jornada_checkins_sessoes
    FOR EACH ROW EXECUTE FUNCTION app.historico_planejado_imutavel();

CREATE TABLE IF NOT EXISTS app.jornada_previas (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    previa_id TEXT NOT NULL,
    semana_inicio DATE NOT NULL,
    revisao_entrada INTEGER NOT NULL,
    digest_agenda TEXT NOT NULL,
    previa_json JSONB NOT NULL,
    entrada_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, previa_id)
);

CREATE TABLE IF NOT EXISTS app.jornada_planos (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    plano_id TEXT NOT NULL,
    semana_inicio DATE NOT NULL,
    versao_plano INTEGER NOT NULL CHECK (versao_plano > 0),
    plano_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, plano_id, versao_plano),
    UNIQUE (estudante_id, semana_inicio, versao_plano)
);

CREATE TABLE IF NOT EXISTS app.jornada_confirmacoes (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    client_request_id TEXT NOT NULL,
    previa_id TEXT NOT NULL,
    entrada_json JSONB NOT NULL,
    resposta_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, client_request_id)
);

CREATE TABLE IF NOT EXISTS app.jornada_conversas (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    conversa_id TEXT NOT NULL,
    PRIMARY KEY (estudante_id, conversa_id)
);

CREATE TABLE IF NOT EXISTS app.jornada_turnos (
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    client_turn_id TEXT NOT NULL,
    conversa_id TEXT NOT NULL,
    entrada_json JSONB NOT NULL,
    resposta_json JSONB NOT NULL,
    PRIMARY KEY (estudante_id, client_turn_id),
    FOREIGN KEY (estudante_id, conversa_id)
        REFERENCES app.jornada_conversas(estudante_id, conversa_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.jornada_claims_escrita (
    claim_id TEXT PRIMARY KEY,
    estudante_id TEXT NOT NULL REFERENCES app.contas(estudante_id) ON DELETE CASCADE,
    plano_id TEXT NOT NULL,
    versao_plano INTEGER NOT NULL,
    secao TEXT NOT NULL CHECK (secao IN ('semana_atual', 'proxima_semana')),
    provedor TEXT NOT NULL CHECK (provedor IN ('calendarpit', 'google_calendar')),
    status TEXT NOT NULL CHECK (status IN ('pendente', 'enviado', 'sincronizado', 'conflito_versao', 'falha_parcial', 'erro')),
    aprovacao_humana_explicita BOOLEAN NOT NULL CHECK (aprovacao_humana_explicita),
    revisao_entrada INTEGER NOT NULL,
    digest_agenda TEXT NOT NULL,
    acoes_json JSONB NOT NULL,
    passos_json JSONB NOT NULL,
    etag_verificado BOOLEAN NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL,
    atualizado_em TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (estudante_id, plano_id, versao_plano)
        REFERENCES app.jornada_planos(estudante_id, plano_id, versao_plano) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_jornada_claims_plano ON app.jornada_claims_escrita (estudante_id, plano_id, versao_plano);
CREATE UNIQUE INDEX IF NOT EXISTS ux_jornada_claims_ativos ON app.jornada_claims_escrita (estudante_id)
    WHERE status IN ('pendente', 'enviado');

DO $$
DECLARE
    tabela TEXT;
BEGIN
    FOREACH tabela IN ARRAY ARRAY[
        'jornada_oauth_agenda_estados', 'jornada_credenciais_escrita', 'jornada_consentimentos_llm',
        'jornada_compromissos', 'jornada_arquivos', 'jornada_extracoes', 'jornada_janelas_extraidas',
        'jornada_fontes_materiais', 'jornada_checkins_diarios', 'jornada_checkins_sessoes', 'jornada_previas',
        'jornada_planos', 'jornada_confirmacoes', 'jornada_conversas', 'jornada_turnos', 'jornada_claims_escrita'
    ]
    LOOP
        EXECUTE format('ALTER TABLE app.%I ENABLE ROW LEVEL SECURITY', tabela);
        EXECUTE format('ALTER TABLE app.%I FORCE ROW LEVEL SECURITY', tabela);
        EXECUTE format('DROP POLICY IF EXISTS isolamento_estudante ON app.%I', tabela);
        EXECUTE format(
            'CREATE POLICY isolamento_estudante ON app.%I
             USING (estudante_id = NULLIF(current_setting(''app.estudante_id'', true), ''''))
             WITH CHECK (estudante_id = NULLIF(current_setting(''app.estudante_id'', true), ''''))',
            tabela
        );
    END LOOP;
END;
$$;

COMMIT;
