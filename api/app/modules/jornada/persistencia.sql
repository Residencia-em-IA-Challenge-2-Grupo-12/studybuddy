CREATE TABLE IF NOT EXISTS jornada_contas (
    estudante_id TEXT PRIMARY KEY NOT NULL,
    nome TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    senha_sal BLOB,
    senha_hash BLOB,
    google_sub TEXT UNIQUE,
    email_verificado INTEGER NOT NULL DEFAULT 0 CHECK (email_verificado IN (0, 1)),
    lgpd_versao TEXT,
    lgpd_aceito_em TEXT,
    lgpd_pendente INTEGER NOT NULL DEFAULT 0 CHECK (lgpd_pendente IN (0, 1)),
    consentimento_revogado_em TEXT,
    revisao INTEGER NOT NULL DEFAULT 0,
    versao_estado INTEGER NOT NULL DEFAULT 0,
    provedor_agenda TEXT NOT NULL DEFAULT 'nenhum' CHECK (provedor_agenda IN ('nenhum', 'calendarpit', 'google_calendar')),
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    CHECK ((senha_sal IS NULL) = (senha_hash IS NULL))
);

CREATE TABLE IF NOT EXISTS jornada_exclusoes_pendentes (
    estudante_id TEXT PRIMARY KEY NOT NULL
);

CREATE TABLE IF NOT EXISTS jornada_exclusoes_materiais_pendentes (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    material_id TEXT NOT NULL,
    PRIMARY KEY (estudante_id, material_id)
);

CREATE TABLE IF NOT EXISTS jornada_sessoes (
    token_hash TEXT PRIMARY KEY NOT NULL,
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    criado_em TEXT NOT NULL,
    expira_em TEXT NOT NULL,
    revogada_em TEXT,
    autenticado_em TEXT
);
CREATE INDEX IF NOT EXISTS jornada_sessoes_estudante ON jornada_sessoes(estudante_id);

CREATE TABLE IF NOT EXISTS jornada_oauth_estados (
    state_hash TEXT PRIMARY KEY NOT NULL,
    finalidade TEXT NOT NULL CHECK (finalidade IN ('login_google', 'agenda_google_rw', 'calendarpit')),
    estudante_id TEXT REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    code_verifier_enc BLOB NOT NULL,
    redirect_uri TEXT NOT NULL,
    escopos TEXT NOT NULL,
    expira_em TEXT NOT NULL,
    consumido_em TEXT,
    origem_hash TEXT,
    CHECK ((finalidade = 'login_google') = (estudante_id IS NULL))
);
CREATE INDEX IF NOT EXISTS jornada_oauth_estados_estudante ON jornada_oauth_estados(estudante_id);
CREATE INDEX IF NOT EXISTS jornada_oauth_estados_validade ON jornada_oauth_estados(expira_em);

CREATE TABLE IF NOT EXISTS jornada_oauth_trocas (
    codigo_hash TEXT PRIMARY KEY NOT NULL,
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    lgpd_pendente INTEGER NOT NULL CHECK (lgpd_pendente IN (0, 1)),
    expira_em TEXT NOT NULL,
    consumido_em TEXT
);
CREATE INDEX IF NOT EXISTS jornada_oauth_trocas_estudante ON jornada_oauth_trocas(estudante_id);

CREATE TABLE IF NOT EXISTS jornada_credenciais_escrita (
    estudante_id TEXT PRIMARY KEY NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    provedor TEXT NOT NULL CHECK (provedor IN ('calendarpit', 'google_calendar')),
    calendar_id TEXT NOT NULL,
    access_token_enc BLOB NOT NULL,
    refresh_token_enc BLOB,
    escopo TEXT NOT NULL,
    expira_em TEXT,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jornada_perfil (
    estudante_id TEXT PRIMARY KEY NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    perfil_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jornada_consentimentos_llm (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    consentimento_id TEXT NOT NULL,
    consentido INTEGER NOT NULL CHECK (consentido IN (0, 1)),
    registrado_em TEXT NOT NULL,
    consentimento_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, consentimento_id)
);

CREATE TABLE IF NOT EXISTS jornada_compromissos (
    estudante_id TEXT PRIMARY KEY NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    compromissos_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jornada_materiais (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    material_id TEXT NOT NULL,
    material_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, material_id)
);

CREATE TABLE IF NOT EXISTS jornada_arquivos (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    arquivo_id TEXT NOT NULL,
    nome TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    tamanho_bytes INTEGER NOT NULL CHECK (tamanho_bytes >= 0),
    criado_em TEXT NOT NULL,
    PRIMARY KEY (estudante_id, arquivo_id)
);

CREATE TABLE IF NOT EXISTS jornada_extracoes (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    extracao_id TEXT NOT NULL,
    arquivo_id TEXT,
    extracao_json TEXT NOT NULL,
    confirmacao_json TEXT,
    PRIMARY KEY (estudante_id, extracao_id),
    FOREIGN KEY (estudante_id, arquivo_id) REFERENCES jornada_arquivos(estudante_id, arquivo_id)
);

CREATE TABLE IF NOT EXISTS jornada_janelas_extraidas (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    janela_id TEXT NOT NULL,
    extracao_id TEXT NOT NULL,
    janela_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, janela_id),
    FOREIGN KEY (estudante_id, extracao_id) REFERENCES jornada_extracoes(estudante_id, extracao_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS jornada_fontes_materiais (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    fonte_id TEXT NOT NULL,
    material_id TEXT NOT NULL,
    fonte_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, fonte_id),
    FOREIGN KEY (estudante_id, material_id) REFERENCES jornada_materiais(estudante_id, material_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS jornada_checkins_diarios (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    data_referencia TEXT NOT NULL,
    checkin_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, data_referencia)
);

CREATE TABLE IF NOT EXISTS jornada_checkins_sessoes (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    bloco_ocorrencia_id TEXT NOT NULL,
    checkin_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, bloco_ocorrencia_id)
);

CREATE TABLE IF NOT EXISTS jornada_previas (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    previa_id TEXT NOT NULL,
    semana_inicio TEXT NOT NULL,
    revisao_entrada INTEGER NOT NULL,
    digest_agenda TEXT NOT NULL,
    previa_json TEXT NOT NULL,
    entrada_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, previa_id)
);

CREATE TABLE IF NOT EXISTS jornada_planos (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    plano_id TEXT NOT NULL,
    semana_inicio TEXT NOT NULL,
    versao_plano INTEGER NOT NULL,
    plano_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, semana_inicio, versao_plano)
);

CREATE TABLE IF NOT EXISTS jornada_confirmacoes (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    client_request_id TEXT NOT NULL,
    previa_id TEXT NOT NULL,
    entrada_json TEXT NOT NULL,
    resposta_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, client_request_id)
);

CREATE TABLE IF NOT EXISTS jornada_conversas (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    conversa_id TEXT NOT NULL,
    PRIMARY KEY (estudante_id, conversa_id)
);

CREATE TABLE IF NOT EXISTS jornada_turnos (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    client_turn_id TEXT NOT NULL,
    conversa_id TEXT NOT NULL,
    entrada_json TEXT NOT NULL,
    resposta_json TEXT NOT NULL,
    PRIMARY KEY (estudante_id, client_turn_id),
    FOREIGN KEY (estudante_id, conversa_id) REFERENCES jornada_conversas(estudante_id, conversa_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS jornada_claims_escrita (
    claim_id TEXT PRIMARY KEY NOT NULL,
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    plano_id TEXT NOT NULL,
    secao TEXT NOT NULL CHECK (secao IN ('semana_atual', 'proxima_semana')),
    provedor TEXT NOT NULL CHECK (provedor IN ('calendarpit', 'google_calendar')),
    status TEXT NOT NULL CHECK (status IN ('pendente', 'enviado', 'sincronizado', 'conflito_versao', 'falha_parcial', 'erro')),
    aprovacao_humana_explicita INTEGER NOT NULL CHECK (aprovacao_humana_explicita = 1),
    revisao_entrada INTEGER NOT NULL,
    digest_agenda TEXT NOT NULL,
    acoes_json TEXT NOT NULL,
    passos_json TEXT NOT NULL,
    etag_verificado INTEGER NOT NULL CHECK (etag_verificado IN (0, 1)),
    criado_em TEXT NOT NULL,
    atualizado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jornada_claims_estudante ON jornada_claims_escrita(estudante_id);

CREATE TABLE IF NOT EXISTS fluxo_agenda_registros (
    estudante_id TEXT NOT NULL REFERENCES jornada_contas(estudante_id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('previa', 'confirmacao')),
    chave TEXT NOT NULL,
    dados TEXT NOT NULL,
    PRIMARY KEY (estudante_id, tipo, chave)
);
