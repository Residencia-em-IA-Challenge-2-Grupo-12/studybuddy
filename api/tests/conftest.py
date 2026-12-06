import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _auditoria_em_pasta_temporaria(tmp_path, monkeypatch):
    """Nenhum teste grava em api/data/auditoria.db ([0.6])."""
    monkeypatch.setattr(settings, "auditoria_db", tmp_path / "auditoria.db")
    monkeypatch.setattr(settings, "auditoria_sal", "sal-de-teste")
    monkeypatch.setattr(settings, "mlflow_tracking_uri", "")
    # Guardrails ([4.8]) só com as regras: os testes que precisam do gatekeeper passam um classificador falso
    monkeypatch.setattr(settings, "guardrails_llm", False)
    # Conta ([8.2]): os testes anteriores à sessão usam X-Estudante-Id; os de conta religam a exigência
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
