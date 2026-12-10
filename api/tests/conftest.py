import pytest
from fakes_pg import ConexaoMateriaisPgFake

from app import dependencias
from app.core.config import settings
from app.modules.conta.repositorio_memoria import RepositorioContasMemoria
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.multimodal import repositorio_materiais as repo_mat_mod


@pytest.fixture(autouse=True)
def _auditoria_em_pasta_temporaria(tmp_path, monkeypatch):
    """Testes unitários rodam isolados em memória/pasta temporária sem tocar Postgres local."""
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "auditoria_db", tmp_path / "auditoria.db")
    # Sem DATABASE_URL, os repositórios padrão são em memória: um novo por teste, para não vazar estado
    monkeypatch.setattr(dependencias, "_REPOSITORIO_MEMORIA", RepositorioEstudanteMemoria())
    monkeypatch.setattr(dependencias, "_CONTAS_MEMORIA", RepositorioContasMemoria())
    monkeypatch.setattr(settings, "auditoria_sal", "sal-de-teste")
    monkeypatch.setattr(settings, "credenciais_chave", "chave-de-teste")
    monkeypatch.setattr(settings, "mlflow_tracking_uri", "")
    # Guardrails ([4.8]) só com as regras: os testes que precisam do gatekeeper passam um classificador falso
    monkeypatch.setattr(settings, "guardrails_llm", False)
    # Conta ([8.2]): os testes anteriores à sessão usam X-Estudante-Id; os de conta religam a exigência
    monkeypatch.setattr(settings, "auth_obrigatoria", False)

    fabrica_real = repo_mat_mod.criar_repositorio_materiais
    conn_materiais_fake = ConexaoMateriaisPgFake()

    def _criar_repositorio_materiais_teste():
        if settings.database_url.strip():
            return fabrica_real()
        return repo_mat_mod.RepositorioMateriaisPgvector(conexao=conn_materiais_fake)

    monkeypatch.setattr(repo_mat_mod, "criar_repositorio_materiais", _criar_repositorio_materiais_teste)
