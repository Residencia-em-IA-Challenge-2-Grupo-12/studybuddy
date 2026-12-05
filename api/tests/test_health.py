import httpx
from fastapi.testclient import TestClient

from app.main import app


def test_health_responde_mesmo_com_o_ollama_fechado(monkeypatch):
    def recusa(*_a, **_kw):
        raise httpx.ConnectError("recusada")

    monkeypatch.setattr(httpx, "get", recusa)
    r = TestClient(app).get("/health")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["ollama"] == "indisponivel" and corpo["status"] in ("ok", "degraded") and "indice" in corpo
