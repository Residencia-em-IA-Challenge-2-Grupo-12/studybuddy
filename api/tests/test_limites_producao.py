"""Convites, cota de LLM por estudante, fila da GPU e caminhos atrás do proxy (/api)."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core import convites, limite_llm, limite_upload
from app.core.caminhos import caminho_da_rota
from app.core.config import settings
from app.main import app
from app.modules.jornada.google_auth import ErroGoogleOAuth


# ------------------------------------------------------------------ convites

@pytest.mark.parametrize(("email", "esperado"), [
    ("ana@exemplo.com", True),
    ("ANA@Exemplo.com ", True),
    ("bia@escola.edu.br", True),
    ("eva@outro.com", False),
    ("", False),
    ("sem-arroba", False),
    ("ana@exemplo.com.evil.com", False),
])
def test_email_convidado(email, esperado):
    assert convites.email_convidado(email, "ana@exemplo.com, @escola.edu.br") is esperado


def test_sem_lista_o_cadastro_fica_aberto():
    assert convites.cadastro_aberto("")
    assert convites.email_convidado("qualquer@coisa.com", "")


def _cadastrar(cliente, email):
    termo = cliente.get("/conta/termo").json()["versao"]
    return cliente.post("/conta/cadastro", json={
        "email": email, "senha": "senha-segura-123", "nome": "Ana", "consentimento": True, "termo_versao": termo,
    })


def test_cadastro_recusa_quem_nao_foi_convidado(monkeypatch):
    monkeypatch.setattr(settings, "cadastro_convites", "ana@exemplo.com")
    cliente = TestClient(app)
    r = _cadastrar(cliente, "eva@outro.com")
    assert r.status_code == 403
    assert r.json()["mensagem"] == convites.MENSAGEM
    assert _cadastrar(cliente, "ana@exemplo.com").status_code == 201


def test_cadastro_da_jornada_tambem_exige_convite(monkeypatch):
    monkeypatch.setattr(settings, "cadastro_convites", "ana@exemplo.com")
    r = TestClient(app).post("/api/v1/auth/cadastro", json={
        "nome": "Eva", "email": "eva@outro.com", "senha": "senha-segura-123",
        "consentimento_lgpd": {"aceito": True, "versao_termo": "x"},
    })
    assert r.status_code in (403, 422)
    if r.status_code == 403:
        assert "convid" in r.text


def test_login_google_exige_convite():
    from app.modules.jornada import google_auth as ga

    class Config:
        cadastro_convites = "ana@exemplo.com"

    servico = ga.GoogleAuth.__new__(ga.GoogleAuth)
    servico._config = Config()
    servico._trocar_google = lambda *a, **k: (None, {"id_token": "x"})

    class Identidade:
        sub, email, name, email_verified = "1", "eva@outro.com", "Eva", True

    servico._verificar_oidc = lambda *a: Identidade()
    with pytest.raises(ErroGoogleOAuth, match="convidadas"):
        servico.callback_login(state="s", code="c")


# ------------------------------------------------------------------ cota e fila do LLM

@pytest.mark.parametrize(("metodo", "caminho", "esperado"), [
    ("POST", "/assistente/perguntar", True),
    ("POST", "/fluxo/plano", True),
    ("POST", "/fluxo/plano/recalcular/", True),
    ("POST", "/multimodal/transcrever", True),
    ("POST", "/api/v1/planos/abc123/recalcular", True),
    ("GET", "/assistente/perguntar", False),
    ("POST", "/fluxo/plano/confirmado", False),
    ("POST", "/conta/login", False),
])
def test_rotas_com_llm(metodo, caminho, esperado):
    assert limite_llm.rota_llm(metodo, caminho) is esperado


def test_cota_por_estudante(monkeypatch):
    monkeypatch.setattr(settings, "llm_limite_por_hora", 2)
    assert limite_llm.espera_da_cota("a") == 0
    assert limite_llm.espera_da_cota("a") == 0
    assert limite_llm.espera_da_cota("a") > 0
    assert limite_llm.espera_da_cota("b") == 0


def test_cota_zero_desliga(monkeypatch):
    monkeypatch.setattr(settings, "llm_limite_por_hora", 0)
    assert all(limite_llm.espera_da_cota("a") == 0 for _ in range(100))


def test_fila_libera_vaga_e_recusa_quando_cheia(monkeypatch):
    monkeypatch.setattr(settings, "llm_concorrencia", 1)
    fila = limite_llm.Fila()

    async def cenario():
        assert await fila.entrar("a", 0)
        assert not await fila.entrar("b", 0.3)  # cheia: espera e desiste

        async def liberar():
            await asyncio.sleep(0.1)
            fila.sair("a")

        tarefa = asyncio.create_task(liberar())
        assert await fila.entrar("b", 2)  # entra quando a vaga abre
        await tarefa
        fila.sair("b")

    asyncio.run(cenario())
    assert fila.em_uso == 0
    assert fila.do_estudante("a") == fila.do_estudante("b") == 0


def test_no_maximo_dois_pedidos_simultaneos_por_estudante(monkeypatch):
    monkeypatch.setattr(settings, "llm_concorrencia", 10)
    monkeypatch.setattr(settings, "llm_concorrencia_por_estudante", 2)
    fila = limite_llm.Fila()

    async def cenario():
        assert await fila.entrar("a", 0)
        assert await fila.entrar("a", 0)
        assert fila.estudante_no_teto("a")
        assert not await fila.entrar("a", 0)  # a reserva também respeita o teto, mesmo sem a checagem antes
        assert not fila.estudante_no_teto("b")
        fila.sair("a")
        assert not fila.estudante_no_teto("a")
        fila.sair("a")

    asyncio.run(cenario())


def test_terceiro_pedido_simultaneo_do_mesmo_estudante_responde_429(monkeypatch):
    cliente = _cliente_com_sessao(monkeypatch)
    monkeypatch.setattr(settings, "llm_concorrencia_por_estudante", 2)
    limite_llm.FILA._por_estudante["est_tres"] = 2  # dois pedidos dele em andamento
    r = cliente.post("/assistente/perguntar", json={}, headers={"X-Estudante-Id": "est_tres"})
    assert r.status_code == 429
    assert r.json()["codigo"] == "llm_simultaneos_estudante"
    assert cliente.post("/assistente/perguntar", json={}, headers={"X-Estudante-Id": "outro"}).status_code != 429


def _cliente_com_sessao(monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    return TestClient(app)


def test_rota_com_llm_responde_429_quando_a_cota_acaba(monkeypatch):
    cliente = _cliente_com_sessao(monkeypatch)
    monkeypatch.setattr(settings, "llm_limite_por_hora", 1)
    cabecalho = {"X-Estudante-Id": "est_cota"}
    primeira = cliente.post("/assistente/perguntar", json={}, headers=cabecalho)
    assert primeira.status_code != 429
    segunda = cliente.post("/assistente/perguntar", json={}, headers=cabecalho)
    assert segunda.status_code == 429
    assert segunda.json()["codigo"] == "limite_llm_estudante"
    assert int(segunda.headers["Retry-After"]) > 0
    # outro estudante não é afetado, e rota sem LLM também não
    assert cliente.post("/assistente/perguntar", json={}, headers={"X-Estudante-Id": "outro"}).status_code != 429


def test_rota_com_llm_responde_ocupado_com_a_fila_cheia(monkeypatch):
    cliente = _cliente_com_sessao(monkeypatch)
    monkeypatch.setattr(settings, "llm_concorrencia", 1)
    monkeypatch.setattr(settings, "llm_fila_espera_s", 0)
    limite_llm.FILA._em_uso = 1  # pergunta de outra pessoa em andamento
    r = cliente.post("/assistente/perguntar", json={}, headers={"X-Estudante-Id": "est_fila"})
    assert r.status_code == 429
    assert r.json()["codigo"] == "llm_ocupado"
    assert limite_llm.FILA.do_estudante("est_fila") == 0


def test_fila_libera_a_vaga_mesmo_com_erro_na_rota(monkeypatch):
    cliente = _cliente_com_sessao(monkeypatch)
    cliente.post("/assistente/perguntar", json={"invalido": True}, headers={"X-Estudante-Id": "est_erro"})
    assert limite_llm.FILA.em_uso == 0
    assert limite_llm.FILA.do_estudante("est_erro") == 0


# ------------------------------------------------------------------ prefixo /api atrás do proxy

def test_caminho_da_rota_tira_o_prefixo():
    assert caminho_da_rota({"path": "/api/fluxo/plano", "root_path": "/api"}) == "/fluxo/plano"
    assert caminho_da_rota({"path": "/api", "root_path": "/api"}) == "/"
    assert caminho_da_rota({"path": "/apix/fluxo", "root_path": "/api"}) == "/apix/fluxo"
    assert caminho_da_rota({"path": "/fluxo/plano", "root_path": ""}) == "/fluxo/plano"
    # o legado da jornada já começa com /api: atrás do proxy vira /api/api/v1
    assert caminho_da_rota({"path": "/api/api/v1/auth/login", "root_path": "/api"}) == "/api/v1/auth/login"


def _via_proxy(metodo, caminho, **kw):
    """Como o Uvicorn com --root-path /api: o path do escopo já vem com o prefixo."""
    async def chamar():
        transporte = httpx.ASGITransport(app=app, root_path="/api")
        async with httpx.AsyncClient(transport=transporte, base_url="http://teste") as cliente:
            return await cliente.request(metodo, caminho, **kw)
    return asyncio.run(chamar())


def test_limite_de_upload_vale_atras_do_proxy(monkeypatch):
    monkeypatch.setattr(settings, "arquivo_max_bytes", 1024)
    r = _via_proxy("POST", "/api/multimodal/extrair", content=b"x" * (limite_upload.MARGEM_MULTIPART_BYTES + 50_000),
                   headers={"content-type": "application/octet-stream"})
    assert r.status_code == 413


def test_cota_do_llm_vale_atras_do_proxy(monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    monkeypatch.setattr(settings, "llm_limite_por_hora", 1)
    cabecalho = {"X-Estudante-Id": "est_proxy"}
    _via_proxy("POST", "/api/assistente/perguntar", json={}, headers=cabecalho)
    assert _via_proxy("POST", "/api/assistente/perguntar", json={}, headers=cabecalho).status_code == 429
