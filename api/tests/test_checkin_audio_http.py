import io
import threading
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.dependencias import get_repositorio_contas
from app.main import app
from app.modules.conta.repositorio_memoria import RepositorioContasMemoria
from app.modules.multimodal import checkin_audio_http as audio
from app.modules.multimodal.guardrails_arquivo import ArquivoBloqueadoError

ROTA = "/multimodal/checkin-audio/extrair"


def wav(quadros=8, taxa=8000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as arquivo:
        arquivo.setparams((1, 2, taxa, 0, "NONE", "not compressed"))
        arquivo.writeframes(bytes(quadros * 2))
    return buffer.getvalue()


@pytest.fixture
def acesso(monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    contas = RepositorioContasMemoria()
    contas.criar(estudante_id="est_teste", email="teste@example.test", senha="senha-de-teste", nome="Teste", termo_versao="1")
    token, _ = contas.abrir_sessao("est_teste", 1)
    monkeypatch.setitem(app.dependency_overrides, get_repositorio_contas, lambda: contas)
    with TestClient(app) as cliente:
        yield cliente, {"Authorization": f"Bearer {token}"}


def enviar(cliente, headers, conteudo):
    return cliente.post(ROTA, headers=headers, files={"arquivo": ("arquivo.wav", conteudo, "audio/wav")})


def test_exige_bearer_mesmo_em_dev(acesso):
    cliente, _ = acesso
    assert enviar(cliente, {}, wav()).status_code == 401
    assert enviar(cliente, {"Authorization": "Bearer invalido"}, wav()).status_code == 401


@pytest.mark.parametrize(("conteudo", "status"), [(b"", 400), (b"invalido", 415), (wav()[:-2], 400), (wav(601, 1), 400)])
def test_valida_conteudo_e_duracao(acesso, conteudo, status):
    assert enviar(*acesso, conteudo).status_code == status


def test_limite_do_arquivo(acesso, monkeypatch):
    monkeypatch.setattr(audio, "LIMITE_BYTES", 48)
    assert enviar(*acesso, wav()).status_code == 413


def test_retorno_para_revisao_sem_persistir(acesso, monkeypatch):
    cliente, headers = acesso
    fixture = Path(__file__).parent / "fixtures" / "checkin_audio"
    from app.modules.agentes.contratos import CheckInExtraido

    resultado = CheckInExtraido.model_validate_json(next(fixture.glob("*.json")).read_text(encoding="utf-8"))

    def extrair(conteudo, *, estudante_id, nome_arquivo):
        assert estudante_id == "est_teste"
        assert conteudo == wav()
        return resultado

    monkeypatch.setitem(app.dependency_overrides, audio._extrator, lambda: SimpleNamespace(extrair_audio=extrair))
    resp = enviar(cliente, headers, wav())
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.json()["requer_confirmacao"] is True
    assert cliente.get("/fluxo/checkin/ultimo", headers=headers).status_code == 404


@pytest.mark.parametrize(("falha", "status"), [(RuntimeError("texto privado"), 503), (ArquivoBloqueadoError("texto privado"), 422)])
def test_falhas_sem_expor_texto(acesso, monkeypatch, falha, status):
    def extrair(*args, **kwargs):
        raise falha

    monkeypatch.setitem(app.dependency_overrides, audio._extrator, lambda: SimpleNamespace(extrair_audio=extrair))
    resposta = enviar(*acesso, wav())
    assert resposta.status_code == status
    corpo = resposta.json()
    assert corpo["request_id"] == resposta.headers["X-Request-ID"]
    assert corpo["codigo"] == ("servico_indisponivel" if status == 503 else "entrada_invalida")
    assert corpo["mensagem"] == corpo["detail"]
    assert "texto privado" not in resposta.text


def test_timeout_mantem_vaga_ate_terminar(acesso, monkeypatch):
    vagas = threading.BoundedSemaphore(1)
    liberar = threading.Event()
    iniciou = threading.Event()

    def extrair(*args, **kwargs):
        iniciou.set()
        liberar.wait(5)

    monkeypatch.setattr(audio, "_vagas", vagas)
    monkeypatch.setattr(audio, "PRAZO_S", 0.1)
    monkeypatch.setitem(app.dependency_overrides, audio._extrator, lambda: SimpleNamespace(extrair_audio=extrair))
    try:
        assert enviar(*acesso, wav()).status_code == 504
        assert iniciou.is_set()
        assert enviar(*acesso, wav()).status_code == 429
    finally:
        liberar.set()
        assert vagas.acquire(timeout=5)
        vagas.release()
