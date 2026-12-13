import pytest
from fakes_pg import ConexaoMateriaisPgFake

from app import dependencias
from app.core import limite_llm, limite_tentativas
from app.core.config import settings
from app.infra import auditoria
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.multimodal import repositorio_materiais as repo_mat_mod


@pytest.fixture(autouse=True)
def _isolamento(monkeypatch, tmp_path):
    """Testes unitários rodam em memória, sem tocar o Postgres local."""
    limite_tentativas.zerar_todos()
    limite_llm.zerar()
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(dependencias, "_servico_padrao", None)
    monkeypatch.setattr(settings, "estudantes_db_path", tmp_path / "estudantes.db")
    monkeypatch.setattr(settings, "arquivos_upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(auditoria, "_MEMORIA", auditoria.AuditoriaMemoria())
    # Sem DATABASE_URL, os repositórios padrão são em memória: um novo por teste, para não vazar estado
    monkeypatch.setattr(dependencias, "_REPOSITORIO_MEMORIA", RepositorioEstudanteMemoria())
    monkeypatch.setattr(settings, "auditoria_sal", "sal-de-teste")
    monkeypatch.setattr(settings, "credenciais_chave", "chave-de-teste-PG-com-mais-de-32-bytes")
    monkeypatch.setattr(settings, "estudante_crypto_key", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    monkeypatch.setattr(settings, "mlflow_tracking_uri", "")
    # Guardrails ([4.8]) só com as regras: os testes que precisam do gatekeeper passam um classificador falso
    monkeypatch.setattr(settings, "guardrails_llm", False)
    # Intenção pelas regras e sem agendador de fundo: os testes deles chamam as peças direto
    monkeypatch.setattr(settings, "maestro_intencao_llm", False)
    monkeypatch.setattr(settings, "maestro_agendador", False)
    # Conta ([8.2]): os testes anteriores à sessão usam X-Estudante-Id; os de conta religam a exigência
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    # Isola testes unitários do api/.env local do desenvolvedor
    monkeypatch.setattr(settings, "llm_perfil", None)
    monkeypatch.setattr(settings, "llm_provedor", "ollama")
    monkeypatch.setattr(settings, "llm_permitir_remoto_dev", False)
    monkeypatch.setattr(settings, "llm_openai_compat_base_url", "http://localhost:8000/v1")
    monkeypatch.setattr(settings, "llm_openai_compat_api_key", None)
    monkeypatch.setattr(settings, "llm_openai_compat_model", None)
    monkeypatch.setattr(settings, "llm_openai_compat_max_tokens", None)
    monkeypatch.setattr(settings, "llm_openai_compat_reasoning_effort", None)
    monkeypatch.setattr(settings, "llm_temperature", 0.0)
    monkeypatch.setattr(settings, "ollama_guardrails_max_tokens", 160)

    fabrica_real = repo_mat_mod.criar_repositorio_materiais
    conn_materiais_fake = ConexaoMateriaisPgFake()

    def _criar_repositorio_materiais_teste():
        if settings.database_url.strip():
            return fabrica_real()
        return repo_mat_mod.RepositorioMateriaisPgvector(conexao=conn_materiais_fake)

    monkeypatch.setattr(repo_mat_mod, "criar_repositorio_materiais", _criar_repositorio_materiais_teste)
