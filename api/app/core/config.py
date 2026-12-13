import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


@lru_cache
def carregar_perfis() -> dict[str, dict]:
    return json.loads(Path(__file__).resolve().parents[1].joinpath("infra", "modelos.json").read_text(encoding="utf-8"))

API_DIR = Path(__file__).resolve().parents[2]  # api/


# Segredos versionados no repositório: servem só para desenvolvimento e são recusados em produção
CHAVE_CREDENCIAIS_DEV = "studybuddy-dev-only-chave-de-credenciais"
SENHAS_BANCO_DEV = frozenset({"studybuddy", "studybuddy_app"})


class Settings(BaseSettings):
    app_name: str = "desafio2-api"
    debug: bool = False
    cors_origins: list[str] = ["http://localhost:3000"]
    # "producao" recusa iniciar com segredos ou atalhos de desenvolvimento (compose.prod.yml)
    ambiente: Literal["dev", "producao"] = "dev"
    # Cadastro só para convidados: e-mails ou domínios (@exemplo.com) separados por vírgula; vazio = aberto
    cadastro_convites: str = ""
    # Limites do LLM (#243): pedidos por estudante por hora (0 desliga), pedidos simultâneos por estudante,
    # pedidos simultâneos no total (a GPU é uma só) e quanto tempo um pedido espera vaga antes do 429 "ocupado"
    llm_limite_por_hora: int = Field(default=40, ge=0)
    llm_concorrencia_por_estudante: int = Field(default=2, ge=1)
    llm_concorrencia: int = Field(default=4, ge=1)
    llm_fila_espera_s: float = Field(default=20.0, ge=0)
    # Prefixo público da API atrás do proxy (ex.: "/api"); o mesmo valor vai no --root-path do Uvicorn
    api_raiz: str = ""

    # Qual pipeline responde em /perguntar: "classico" (T3 + porteiro) ou "agentes" (Triagem + Planejador)
    pipeline: Literal["classico", "agentes"] = "classico"

    # Banco único da aplicação: PostgreSQL + pgvector (schemas rag, app e auditoria)
    database_url: str = ""
    rag_versao_padrao: str = "residencia_ia_semana2"
    top_k: int = 5

    # Alternativa para papéis textuais em um processo explícito de desenvolvimento/avaliação.
    llm_perfil: str | None = None
    llm_provedor: Literal["ollama", "openai_compat"] = "ollama"
    llm_permitir_remoto_dev: bool = False
    llm_openai_compat_base_url: str = "http://localhost:8000/v1"
    llm_openai_compat_api_key: SecretStr | None = None
    llm_openai_compat_model: str | None = None
    llm_temperature: float = 0.0
    llm_openai_compat_max_tokens: int | None = None
    llm_openai_compat_reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None = None

    # Modelos locais (Ollama). Mesmos nomes de variável do notebook.
    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "bge-m3"
    ollama_llm_model: str = "qwen3:8b"
    # Triagem (diagnóstico em JSON). Por padrão, o mesmo modelo do gerador
    ollama_triagem_model: str = "qwen3:8b"
    # Maestro: classifica a intenção e a rota de cada mensagem. Chamado sempre, então precisa ser pequeno e rápido.
    # Escolha em pesquisa/experimentos/modelos/maestro_escolha.md
    ollama_maestro_model: str = "qwen3:4b-q8_0"
    ollama_timeout_maestro: float = 30.0
    # Analysis (técnica + justificativa de cada material, em JSON). A alocação não usa LLM.
    # Escolha em pesquisa/experimentos/modelos/analysis_escolha.md; alternativa leve: qwen3.5:4b
    ollama_analysis_model: str = "llama3.1:8b"
    # Research (curadoria bibliotecária e síntese de evidências científicas em JSON)
    ollama_research_model: str = "llama3.1:8b"
    # Communication (abertura da mensagem). Separado para trocar o modelo sem tocar no RAG
    ollama_communication_model: str = "qwen3:8b"
    # Guardrails (barreiras 4.4 a 4.7: injection, ódio, saúde e domínio).
    # Escolha justificada em pesquisa/experimentos/modelos/guardrails.md e barreira_hate_speech.md
    ollama_guardrails_model: str = "qwen3:4b-q8_0"
    ollama_guardrails_fallback_model: str = "phi4-mini"
    ollama_moderacao_model: str = "qwen3:4b-q8_0"
    ollama_guardrails_max_tokens: int | None = 160
    ollama_timeout_guardrails: float = 30.0
    # Pipeline de guardrails ([4.8], app/modules/guardrails/pipeline.py): regras sempre; o LLM só se ligado.
    # Em falha ou timeout do classificador: "bloquear" (padrão, só o ódio disfarçado depende do LLM) ou "liberar"
    guardrails_llm: bool = True
    guardrails_em_falha: Literal["bloquear", "liberar"] = "bloquear"
    # Multimodal (extração de PDFs escaneados, imagens e áudio — escolha em pesquisa/experimentos/modelos/multimodal.md)
    ollama_multimodal_model: str = "qwen3.5:4b"
    ollama_multimodal_fallback_model: str = "gemma4:e4b"
    ollama_audio_model: str = "gemma4:e4b"
    audio_transcritor: Literal["gemma4", "whisper"] = "gemma4"
    ollama_timeout_multimodal: float = 120.0
    ollama_multimodal_keep_alive: str = "5m"  # use "0" em máquinas com 8 GB RAM para descarregar após cada uso
    multimodal_resolucao_max: int = 1200      # reduza para 768 em máquinas sem GPU dedicada
    multimodal_usar_texto_pdf: bool = True    # envia camada de texto do PDF junto com a imagem quando disponível
    # Guardrails de arquivo ([6.5]: tipo por conteúdo, tamanho, páginas, pixels e bloqueio de conteúdo ativo)
    arquivo_max_bytes: int = 10 * 1024 * 1024        # 10 MiB
    arquivo_pdf_max_paginas: int = 50                # limite máximo de páginas por PDF (RNF06: até 50 páginas)
    arquivo_imagem_min_lado_px: int = 200            # lado mínimo da imagem (recusa miniaturas)
    arquivo_imagem_max_pixels: int = 25_000_000      # 25 MP (proteção contra decompression bomb)
    arquivo_audio_max_segundos: int = 600            # 10 min de áudio (para WAV/áudio)
    arquivo_zip_max_descompactado_bytes: int = 50 * 1024 * 1024  # 50 MiB (anti zip-bomb para DOCX/PPTX)
    # Timeouts (s) das chamadas ao Ollama: sem eles, uma geração travada prende a thread para sempre
    ollama_timeout_llm: float = 300
    ollama_timeout_embedding: float = 30

    # Limiares legados de ritmo(indice_capacidade).
    analysis_indice_alto: float = 0.7    # >= isto: blocos longos (50/10)
    analysis_indice_baixo: float = 0.4   # < isto: fadiga (25/10)
    # Prioridade: prazo a até N dias do início da semana conta como urgente (entra primeiro e ganha +1 bloco)
    analysis_dias_urgencia: int = 3
    # Redução de danos (rota pedida pelo Maestro): só baixa carga, pausas maiores, poucos blocos por dia
    analysis_reducao_pausa_min: int = 15
    analysis_reducao_max_blocos_dia: int = 3
    # Maestro ([8.6]): loop Analysis <-> Validation, rota de redução de danos e partes com LLM
    maestro_max_reajustes: int = 3
    maestro_indice_reducao_danos: float = 0.2  # índice de capacidade abaixo disto: fadiga extrema
    maestro_intencao_llm: bool = True  # false: intenção e rota só pelas regras de agentes/intencao.py
    maestro_agendador: bool = True     # check-in matinal agendado ([1.4]); só roda com DATABASE_URL
    maestro_llm: bool = True  # false: sem gatekeeper, justificativa e abertura por LLM (só regras)
    # Validation determinístico (agenda, integridade circadiana e sobrecarga pelo check-in)
    validation_carga_max_diaria_min: int = 240       # carga máxima diária em condições normais (4h/dia)
    validation_bloco_continuo_max_min: int = 90      # máximo de foco contínuo sem pausa (1h30)
    validation_percentual_corte: float = 0.30        # corte máximo automático (30%) em estresse alto / privação de sono
    validation_margem_sono_min: int = 60             # margem de higiene do sono antes de dormir (1h)
    validation_estresse_alto: int = 4                # check-in estresse >= 4 (1..5) reduz limiares
    validation_sono_min_horas: float = 6.0           # check-in horas_sono < 6h (privação de sono) reduz limiares

    # Conta e sessão ([8.2]): rota da jornada sem token responde 401; false só para desenvolvimento local
    auth_obrigatoria: bool = True
    sessao_horas: float = 12.0
    reautenticacao_exclusao_minutos: int = Field(default=15, gt=0)

    # Chave de cifragem das credenciais OAuth da agenda (vazio: deriva de AUDITORIA_SAL ou chave em memória)
    credenciais_chave: str = Field(default="", repr=False)
    # Caminhos SQLite usados apenas nos testes unitários (com DATABASE_URL vazia)

    estudante_crypto_key: str | bytes = Field(default="", repr=False)
    sessao_ttl_horas: int = Field(default=168, gt=0)
    estudantes_db_path: Path = API_DIR / "data" / "estudantes.db"  # fallback SQLite da Jornada nos testes
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = Field(default="", repr=False)
    google_oauth_redirect_uri: str = ""
    google_oauth_frontend_url: str = ""
    google_calendar_rw_redirect_uri: str = ""
    google_calendar_fluxo_rw_redirect_uri: str = ""
    google_calendar_rw_escopo: str = "https://www.googleapis.com/auth/calendar.events"
    calendarpit_origin: str = ""
    calendarpit_estudante_sintetico: str = ""
    calendarpit_client_id: str = ""
    calendarpit_client_secret: str = Field(default="", repr=False)
    calendarpit_redirect_uri: str = ""
    arquivos_upload_dir: Path = API_DIR / "data" / "uploads"

    # Google Calendar somente leitura (ADR-0007 / RNF09: escopo calendar.readonly; tokens nunca vão para log/prompt)
    frontend_url: str = "http://localhost:3000"
    google_calendar_client_id: str = ""
    google_calendar_client_secret: str = ""
    google_calendar_redirect_uri: str = "http://localhost:8000/fluxo/agenda/callback"
    google_calendar_web_origin: str = ""
    google_calendar_access_token: str = ""
    google_calendar_id: str = "primary"

    # Porteiro: vazio = corte calibrado do embedding ativo; número = corte manual; "desligado" = sem porteiro
    porteiro_tau: str = ""

    # Nível dos logs em JSON de app/core/logs.py ([11.1]): DEBUG, INFO, WARNING, ERROR
    log_level: str = "INFO"

    # Rastreamento e auditoria das chamadas de LLM ([0.6]); ver app/core/rastreio.py
    auditoria_ativa: bool = True
    auditoria_retencao_dias: int = 90
    auditoria_sal: str = ""  # vazio: sal aleatório guardado em auditoria.parametros no Postgres na primeira vez
    # "databricks" manda os traces ao MLflow do workspace (DATABRICKS_HOST e DATABRICKS_TOKEN do .env); vazio desliga
    mlflow_tracking_uri: str = ""
    mlflow_experimento: str = "/Shared/studybuddy/api_traces"

    # .env de api/, de onde quer que o processo seja iniciado.
    # extra="ignore": o api/.env também guarda chaves do notebook (OPENAI_API_KEY, LLM_PROVIDER...)
    model_config = SettingsConfigDict(env_file=API_DIR / ".env", extra="ignore")

    @field_validator(
        "llm_perfil", "llm_openai_compat_reasoning_effort",
        "llm_openai_compat_max_tokens", "ollama_guardrails_max_tokens", mode="before",
    )
    @classmethod
    def _vazio_como_none(cls, valor: object) -> object:
        return None if isinstance(valor, str) and not valor.strip() else valor

    @field_validator("llm_perfil")
    @classmethod
    def _validar_perfil(cls, perfil: str | None) -> str | None:
        if perfil is not None and perfil not in carregar_perfis():
            raise ValueError(f"LLM_PERFIL desconhecido: {perfil!r}. Consulte modelos.json.")
        return perfil

    @field_validator("api_raiz")
    @classmethod
    def _normalizar_raiz(cls, raiz: str) -> str:
        raiz = raiz.strip().rstrip("/")
        if raiz and not raiz.startswith("/"):
            raise ValueError("API_RAIZ deve começar com '/', por exemplo '/api'.")
        return raiz

    @model_validator(mode="after")
    def _exigir_segredos_de_producao(self) -> "Settings":
        if self.ambiente != "producao":
            return self
        problemas = []
        chave = self.credenciais_chave.strip()
        if chave == CHAVE_CREDENCIAIS_DEV or len(chave.encode()) < 32:
            problemas.append("CREDENCIAIS_CHAVE própria com pelo menos 32 bytes")
        senha = urlsplit(self.database_url).password if self.database_url else None
        if not senha or senha in SENHAS_BANCO_DEV:
            problemas.append("DATABASE_URL com senha própria")
        if not self.auth_obrigatoria:
            problemas.append("AUTH_OBRIGATORIA=true")
        if self.debug:
            problemas.append("DEBUG=false")
        if self.google_calendar_access_token:
            problemas.append("GOOGLE_CALENDAR_ACCESS_TOKEN vazio (token único de desenvolvimento)")
        if not self.cadastro_convites.strip():
            problemas.append("CADASTRO_CONVITES com os e-mails convidados")
        if self.llm_limite_por_hora == 0:
            problemas.append("LLM_LIMITE_POR_HORA maior que zero")
        if self.llm_permitir_remoto_dev:
            problemas.append("LLM_PERMITIR_REMOTO_DEV=false (ADR-0009: modelos locais)")
        if problemas:
            raise ValueError("AMBIENTE=producao exige: " + "; ".join(problemas) + ".")
        return self

    def caminho_publico(self, caminho: str) -> str:
        """Caminho como o navegador vê, com o prefixo do proxy (cookies e redirects do OAuth)."""
        return f"{self.api_raiz}{caminho}"


settings = Settings()
