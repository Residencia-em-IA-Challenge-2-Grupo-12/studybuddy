import pytest
from fakes_pg import ConexaoMateriaisPgFake

from app.core.config import settings
from app.modules.jornada import dependencias as jornada_deps
from app.modules.multimodal import repositorio_materiais as repo_mat_mod


@pytest.fixture(autouse=True)
def _auditoria_em_pasta_temporaria(tmp_path, monkeypatch):
    """Testes unitários rodam isolados em memória/pasta temporária sem tocar Postgres local."""
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(jornada_deps, "_servico_padrao", None)
    monkeypatch.setattr(settings, "auditoria_db", tmp_path / "auditoria.db")
    monkeypatch.setattr(settings, "estudantes_db_path", tmp_path / "estudantes.db")
    monkeypatch.setattr(settings, "arquivos_upload_dir", tmp_path / "uploads")
    monkeypatch.setattr(settings, "auditoria_sal", "sal-de-teste")
    monkeypatch.setattr(settings, "credenciais_chave", "chave-de-teste")
    monkeypatch.setattr(settings, "mlflow_tracking_uri", "")
    # Guardrails ([4.8]) só com as regras: os testes que precisam do gatekeeper passam um classificador falso
    monkeypatch.setattr(settings, "guardrails_llm", False)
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
