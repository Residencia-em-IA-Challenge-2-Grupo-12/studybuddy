"""Produção local por túnel: segredos exigidos, limite de tentativas e prefixo /api atrás do proxy."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core import limite_tentativas as limite
from app.core.config import CHAVE_CREDENCIAIS_DEV, Settings, settings
from app.main import app

CHAVE_BOA = "k" * 40
BANCO_BOM = "postgresql://studybuddy_app:senha-forte-de-producao@db:5432/studybuddy"


def _producao(**extra) -> Settings:
    valores = {"ambiente": "producao", "credenciais_chave": CHAVE_BOA, "database_url": BANCO_BOM,
               "cadastro_convites": "ana@exemplo.com"} | extra
    return Settings(_env_file=None, **valores)


def test_producao_com_segredos_proprios_inicia():
    assert _producao().ambiente == "producao"


@pytest.mark.parametrize(("campo", "valor", "trecho"), [
    ("credenciais_chave", CHAVE_CREDENCIAIS_DEV, "CREDENCIAIS_CHAVE"),
    ("credenciais_chave", "curta", "CREDENCIAIS_CHAVE"),
    ("database_url", "postgresql://studybuddy_app:studybuddy_app@db:5432/studybuddy", "DATABASE_URL"),
    ("database_url", "postgresql://studybuddy:studybuddy@db:5432/studybuddy", "DATABASE_URL"),
    ("database_url", "", "DATABASE_URL"),
    ("auth_obrigatoria", False, "AUTH_OBRIGATORIA"),
    ("debug", True, "DEBUG"),
    ("google_calendar_access_token", "token-dev", "GOOGLE_CALENDAR_ACCESS_TOKEN"),
    ("llm_permitir_remoto_dev", True, "LLM_PERMITIR_REMOTO_DEV"),
    ("cadastro_convites", " ", "CADASTRO_CONVITES"),
    ("llm_limite_por_hora", 0, "LLM_LIMITE_POR_HORA"),
])
def test_producao_recusa_atalhos_de_desenvolvimento(campo, valor, trecho):
    with pytest.raises(ValidationError, match=trecho):
        _producao(**{campo: valor})


def test_dev_aceita_os_padroes():
    assert Settings(_env_file=None, credenciais_chave=CHAVE_CREDENCIAIS_DEV).ambiente == "dev"


def test_api_raiz_normaliza_e_exige_barra():
    assert Settings(_env_file=None, api_raiz="/api/").caminho_publico("/conta/x") == "/api/conta/x"
    assert Settings(_env_file=None).caminho_publico("/conta/x") == "/conta/x"
    with pytest.raises(ValidationError, match="API_RAIZ"):
        Settings(_env_file=None, api_raiz="api")


def test_limite_libera_depois_da_janela():
    agora = [0.0]
    lim = limite.LimiteTentativas(maximo=2, janela_s=60, relogio=lambda: agora[0])
    lim.registrar("a")
    lim.registrar("a")
    assert lim.espera("a") == 60
    assert lim.espera("b") == 0
    agora[0] = 61
    assert lim.espera("a") == 0


@pytest.fixture
def cliente():
    return TestClient(app)


def _cadastrar(cliente, email):
    termo = cliente.get("/conta/termo").json()["versao"]
    r = cliente.post("/conta/cadastro", json={
        "email": email, "senha": "senha-segura-123", "nome": "Ana", "consentimento": True, "termo_versao": termo,
    })
    assert r.status_code == 201, r.text


def test_login_trava_a_conta_depois_de_cinco_falhas(cliente):
    _cadastrar(cliente, "ana@exemplo.com")
    for _ in range(5):
        assert cliente.post("/conta/login", json={"email": "ana@exemplo.com", "senha": "errada"}).status_code == 401
    r = cliente.post("/conta/login", json={"email": "ANA@exemplo.com", "senha": "senha-segura-123"})
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0


def test_login_certo_zera_as_falhas_da_conta(cliente):
    _cadastrar(cliente, "bia@exemplo.com")
    for _ in range(4):
        cliente.post("/conta/login", json={"email": "bia@exemplo.com", "senha": "errada"})
    assert cliente.post("/conta/login", json={"email": "bia@exemplo.com", "senha": "senha-segura-123"}).status_code == 200
    assert limite.LOGIN_POR_CONTA.espera("bia@exemplo.com") == 0


def test_login_trava_o_ip_depois_de_dez_tentativas(cliente):
    for i in range(10):
        cliente.post("/conta/login", json={"email": f"x{i}@exemplo.com", "senha": "errada"})
    assert cliente.post("/conta/login", json={"email": "y@exemplo.com", "senha": "errada"}).status_code == 429


def test_cadastro_trava_o_ip_depois_de_cinco(cliente):
    for i in range(5):
        _cadastrar(cliente, f"c{i}@exemplo.com")
    r = cliente.post("/conta/cadastro", json={
        "email": "c9@exemplo.com", "senha": "senha-segura-123", "nome": "Ana", "consentimento": True, "termo_versao": "x",
    })
    assert r.status_code == 429


def test_login_da_jornada_tambem_tem_limite(cliente):
    for _ in range(5):
        cliente.post("/api/v1/auth/login", json={"email": "z@exemplo.com", "senha": "errada"})
    assert cliente.post("/api/v1/auth/login", json={"email": "z@exemplo.com", "senha": "errada"}).status_code == 429


def test_cookie_do_oauth_usa_o_prefixo_publico(monkeypatch):
    from app.modules.jornada.oauth_http import _guardar_estado, _limpar_estado
    from fastapi import Response
    from starlette.requests import Request

    class Repo:
        def assinar_estado_navegador(self, estado, finalidade):
            return "assinado"

    class Servico:
        repositorio = Repo()

    monkeypatch.setattr(settings, "api_raiz", "/api")
    req = Request({"type": "http", "scheme": "https", "server": ("x", 443), "path": "/", "headers": [], "query_string": b""})
    resposta = Response()
    _guardar_estado(req, resposta, Servico(), "c", "/conta/google/callback", "https://g/?state=s1")
    assert "Path=/api/conta/google/callback" in resposta.headers["set-cookie"]
    assert "Path=/api/conta/google/callback" in _limpar_estado(Response(), req, "c", "/conta/google/callback").headers["set-cookie"]
