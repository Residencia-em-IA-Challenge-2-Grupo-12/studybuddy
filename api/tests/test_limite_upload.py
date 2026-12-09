"""Limite de tamanho nas rotas de upload ([17.1]): recusa antes de ler o corpo inteiro."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.limite_upload import LimiteUploadMiddleware
from app.main import app
from app.modules.multimodal.router import get_extrator_documentos

HEADERS = {"X-Estudante-Id": "est-limite"}


class _ExtratorQueFalhaSeChamado:
    def extrair(self, *args, **kwargs):  # pragma: no cover - não pode ser chamado
        raise AssertionError("o extrator não deveria rodar para um arquivo acima do limite")


@pytest.fixture
def client():
    app.dependency_overrides[get_extrator_documentos] = lambda: _ExtratorQueFalhaSeChamado()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_extrator_documentos, None)


def _upload(client: TestClient, tamanho: int, **kwargs):
    return client.post(
        "/multimodal/extrair",
        files={"arquivo": ("grande.pdf", b"%PDF-1.4\n" + b"0" * tamanho, "application/pdf")},
        headers={**HEADERS, **kwargs.pop("headers", {})},
        **kwargs,
    )


def test_content_length_acima_do_limite_responde_413(client, monkeypatch):
    monkeypatch.setattr(settings, "arquivo_max_bytes", 1024)
    resposta = _upload(client, 200 * 1024)
    assert resposta.status_code == 413
    assert "limite máximo" in resposta.json()["detail"]


def test_413_sai_com_cors_para_o_navegador_ler(client, monkeypatch):
    monkeypatch.setattr(settings, "arquivo_max_bytes", 1024)
    origem = settings.cors_origins[0]
    resposta = _upload(client, 200 * 1024, headers={"Origin": origem})
    assert resposta.status_code == 413
    assert resposta.headers.get("access-control-allow-origin") == origem
    assert "x-request-id" in resposta.headers


def test_rota_recusa_arquivo_que_passa_da_folga_do_multipart(client, monkeypatch):
    # 10 KiB cabem na folga do middleware (limite + 64 KiB), mas não no limite do arquivo: a rota corta
    monkeypatch.setattr(settings, "arquivo_max_bytes", 1024)
    resposta = _upload(client, 10 * 1024)
    assert resposta.status_code == 413


def test_arquivo_dentro_do_limite_segue_para_os_guardrails(client):
    resposta = client.post(
        "/multimodal/extrair",
        files={"arquivo": ("texto.pdf", b"isto nao e um pdf", "application/pdf")},
        headers=HEADERS,
    )
    assert resposta.status_code == 400  # recusado pelo tipo, não pelo tamanho


def _rodar_middleware(partes: list[bytes], content_length: int | None, limite: int,
                      caminho: str = "/multimodal/extrair"):
    """Roda o middleware sobre um app que lê o corpo inteiro; devolve (status, bytes lidos pelo app)."""
    lidos = 0

    async def app_interno(scope, receive, send):
        nonlocal lidos
        while True:
            msg = await receive()
            lidos += len(msg.get("body", b""))
            if not msg.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    mensagens = [{"type": "http.request", "body": p, "more_body": i < len(partes) - 1} for i, p in enumerate(partes)]
    enviados: list[dict] = []

    async def receive():
        return mensagens.pop(0)

    async def send(msg):
        enviados.append(msg)

    headers = [] if content_length is None else [(b"content-length", str(content_length).encode())]
    scope = {"type": "http", "method": "POST", "path": caminho, "headers": headers}
    asyncio.run(LimiteUploadMiddleware(app_interno, limite=lambda: limite)(scope, receive, send))
    status = next(m["status"] for m in enviados if m["type"] == "http.response.start")
    return status, lidos


def test_corta_o_corpo_quando_o_content_length_mente():
    partes = [b"x" * 1000] * 50  # 50 KB chegando em blocos, com header dizendo 10 bytes
    status, lidos = _rodar_middleware(partes, content_length=10, limite=5000)
    assert status == 413
    assert lidos <= 5000  # o app nunca viu mais que o limite


def test_corta_o_corpo_sem_content_length():
    status, lidos = _rodar_middleware([b"x" * 1000] * 50, content_length=None, limite=5000)
    assert status == 413
    assert lidos <= 5000


def test_corpo_dentro_do_limite_passa_inteiro():
    status, lidos = _rodar_middleware([b"x" * 1000] * 3, content_length=3000, limite=5000)
    assert status == 200
    assert lidos == 3000


def test_rotas_fora_do_upload_nao_sao_limitadas():
    status, lidos = _rodar_middleware([b"x" * 1000] * 50, content_length=50_000, limite=5000, caminho="/fluxo/perfil")
    assert status == 200
    assert lidos == 50_000
