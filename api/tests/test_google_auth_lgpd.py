from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from google.auth import crypt, jwt

from app.core.config import Settings
from app.modules.jornada.google_auth import ErroGoogleOAuth, GoogleAuth
from pydantic import SecretStr

from app.modules.jornada.repositorio import CredencialEscrita, EstadoOAuth, RepositorioJornadaSQLite, VinculoGoogleError

WRITE_SCOPE = "https://www.googleapis.com/auth/calendar.events"


@pytest.fixture(scope="module")
def chaves():
    def gerar():
        chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        privada = chave.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
        )
        publica = chave.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return crypt.RSASigner.from_string(privada, key_id="kid-teste"), publica.decode()

    return gerar(), gerar()


class ProvedorGoogle:
    def __init__(self, chaves):
        (self.signer, self.publica), (self.outro_signer, _) = chaves
        self.requisicoes = []
        self.params = {}
        self.claims = {}
        self.resposta_token = None
        self.ao_trocar = lambda: None
        self.revogados = []
        self.resposta_revogacao = None

    def __call__(self, request):
        self.requisicoes.append(request)
        if request.url.path == "/oauth2/v1/certs":
            assert request.method == "GET" and request.url.host == "www.googleapis.com"
            return httpx.Response(200, json={"kid-teste": self.publica})
        if str(request.url) == "https://oauth2.googleapis.com/revoke":
            assert request.method == "POST"
            form = parse_qs(request.content.decode())
            self.revogados.append(form["token"][0])
            if callable(self.resposta_revogacao):
                return self.resposta_revogacao(request)
            return self.resposta_revogacao if self.resposta_revogacao is not None else httpx.Response(200)

        assert request.method == "POST" and str(request.url) == "https://oauth2.googleapis.com/token"
        assert request.extensions["timeout"]["read"] == 15
        form = parse_qs(request.content.decode())
        assert form["client_id"] == ["aplicacao"] and form["client_secret"] == ["segredo-do-cliente"]
        if form.get("grant_type") == ["refresh_token"]:
            assert form["refresh_token"] == ["refresh-secreto"]
            self.ao_trocar()
            assert self.resposta_token is not None
            return self.resposta_token
        assert form["redirect_uri"] == [self.params["redirect_uri"]]
        verifier = form["code_verifier"][0]
        digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        assert self.params["code_challenge"] == digest
        assert len(verifier) >= 43
        self.ao_trocar()
        if self.resposta_token is not None:
            return self.resposta_token
        if self.params["scope"] != "openid email profile":
            return httpx.Response(200, json={
                "access_token": "access-secreto", "refresh_token": "refresh-secreto", "token_type": "Bearer",
                "scope": f"{self.params['scope']} openid", "expires_in": 3600,
            })

        agora = int(datetime.now(UTC).timestamp())
        identidade = {
            "iss": "https://accounts.google.com", "aud": "aplicacao", "sub": "sub-ana", "email": "ANA@teste.org",
            "name": "Ana", "email_verified": True, "nonce": self.params["nonce"], "iat": agora - 1, "exp": agora + 600,
        }
        identidade.update(self.claims)
        token = jwt.encode(self.signer, identidade).decode()
        return httpx.Response(200, json={"id_token": token, "access_token": "login-secreto"})

    def iniciar(self, url):
        partes = urlsplit(url)
        assert (partes.scheme, partes.netloc, partes.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
        self.params = {key: value[0] for key, value in parse_qs(partes.query).items()}
        assert self.params["code_challenge_method"] == "S256"
        assert "segredo-do-cliente" not in url and "code_verifier" not in url
        return self.params["state"]


@pytest.fixture
def ambiente(chaves):
    relogio = [datetime.now(UTC)]
    repo = RepositorioJornadaSQLite(":memory:", agora=lambda: relogio[0])
    provedor = ProvedorGoogle(chaves)
    config = Settings(
        _env_file=None, google_oauth_client_id="aplicacao", google_oauth_client_secret="segredo-do-cliente",
        google_oauth_redirect_uri="http://localhost:8000/login/callback",
        google_calendar_rw_redirect_uri="http://localhost:8000/agenda/callback",
    )
    auth = GoogleAuth(repo, config=config, transport=httpx.MockTransport(provedor))
    return auth, repo, provedor, relogio, config


def _conta_local(repo, estudante_id):
    return repo.criar_conta(
        estudante_id, estudante_id.title(), f"{estudante_id}@teste.org",
        senha_sal=b"sal", senha_hash=b"hash", lgpd_versao="1",
    )


def _callback(auth, provedor):
    return auth.callback_login(state=provedor.iniciar(auth.iniciar_login()), code="codigo-google")


def test_login_oidc_exige_pkce_e_nonce_e_entrega_somente_codigo_no_callback(ambiente):
    auth, repo, google, _, config = ambiente
    state = google.iniciar(auth.iniciar_login())
    assert google.params["scope"] == "openid email profile"
    assert google.params["include_granted_scopes"] == "false"
    assert "segredo-do-cliente" not in str(config)
    with repo._conexao() as conn:
        row = conn.execute("SELECT * FROM jornada_oauth_estados").fetchone()
        assert row["state_hash"] == hashlib.sha256(state.encode()).hexdigest()
        assert row["estudante_id"] is None and row["finalidade"] == "login_google"
        assert row["escopos"] == "openid email profile"

    codigo = auth.callback_login(state=state, code="codigo-google")
    bruto = codigo.get_secret_value()
    verifier = parse_qs(google.requisicoes[0].content.decode())["code_verifier"][0]
    assert verifier.encode() not in row["code_verifier_enc"]
    assert bruto not in str(codigo) and bruto not in repr(codigo)
    with repo._conexao() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jornada_sessoes").fetchone()[0] == 0
        troca = conn.execute("SELECT * FROM jornada_oauth_trocas").fetchone()
        assert troca["codigo_hash"] == hashlib.sha256(bruto.encode()).hexdigest()
        assert troca["lgpd_pendente"] == 1

    sessao = auth.trocar_codigo(bruto)
    assert sessao.consentimento_lgpd_pendente and sessao.tipo == "Bearer"
    token = sessao.token.get_secret_value()
    assert token != bruto and token not in repr(sessao)
    conta = repo.autenticar_sessao(token)
    assert conta.google_sub == "sub-ana" and conta.email == "ana@teste.org"
    assert conta.lgpd_pendente and conta.senha_hash is None
    assert repo.autenticar_sessao(token, exigir_lgpd=True) is None
    assert repo.obter_credencial_escrita(conta.estudante_id) is None
    for erro, operacao in [
        ("já consumido", lambda: auth.trocar_codigo(bruto)),
        ("já consumido", lambda: auth.callback_login(state=state, code="codigo-google")),
        ("consentimento LGPD", lambda: auth.iniciar_agenda_rw(token)),
    ]:
        with pytest.raises(ErroGoogleOAuth, match=erro):
            operacao()
    assert len(google.requisicoes) == 2
    repo.aceitar_lgpd(sessao.estudante_id, "versao-2")
    assert repo.autenticar_sessao(token, exigir_lgpd=True).lgpd_versao == "versao-2"


def test_estado_expira_em_dez_minutos_e_codigo_em_sessenta_segundos(ambiente):
    auth, _, google, relogio, _ = ambiente
    state = google.iniciar(auth.iniciar_login())
    relogio[0] += timedelta(minutes=10)
    with pytest.raises(ErroGoogleOAuth, match="expirado"):
        auth.callback_login(state=state, code="codigo-google")
    assert not google.requisicoes
    codigo = _callback(auth, google)
    relogio[0] += timedelta(seconds=60)
    with pytest.raises(ErroGoogleOAuth, match="expirado"):
        auth.trocar_codigo(codigo.get_secret_value())


@pytest.mark.parametrize(("campo", "valor"), [
    ("aud", "outro-cliente"), ("aud", ["aplicacao"]), ("iss", "https://nao-google.test"),
    ("nonce", "outro-nonce"), ("email_verified", "true"), ("email_verified", None), ("email_verified", False),
    ("sub", ""), ("sub", 987), ("email", "email-invalido"), ("name", 42), ("exp", 1), ("iat", True),
])
def test_rejeita_claims_oidc_invalidas(ambiente, campo, valor):
    auth, repo, google, _, _ = ambiente
    google.claims[campo] = valor
    with pytest.raises(ErroGoogleOAuth, match="Identidade"):
        _callback(auth, google)
    assert repo.obter_conta_por_email("ana@teste.org") is None
    with repo._conexao() as conn:
        assert conn.execute("SELECT count(*) FROM jornada_contas").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM jornada_oauth_trocas").fetchone()[0] == 0


@pytest.mark.parametrize("nome", [None, "   "])
def test_google_nome_opcional(ambiente, nome):
    auth, repo, google, _, _ = ambiente
    google.claims["name"] = nome
    _callback(auth, google)
    assert repo.obter_conta_por_email("ana@teste.org").nome == "ANA"


def test_rejeita_assinatura_oidc_falsa_e_resposta_de_token_com_redirect(ambiente):
    auth, _, google, _, _ = ambiente
    google.signer = google.outro_signer
    with pytest.raises(ErroGoogleOAuth, match="Identidade"):
        _callback(auth, google)
    google.requisicoes.clear()
    google.resposta_token = httpx.Response(302, headers={"Location": "https://externo.test/roubo"})
    with pytest.raises(ErroGoogleOAuth, match="Resposta inválida"):
        _callback(auth, google)
    assert [request.url.host for request in google.requisicoes] == ["oauth2.googleapis.com"]


def test_vinculo_exige_email_verificado_e_sub_e_imutavel(ambiente):
    auth, repo, google, _, _ = ambiente
    _conta_local(repo, "ana")
    _conta_local(repo, "bia")
    sessao_anterior = repo.criar_sessao("ana").token.get_secret_value()
    repo.salvar_credencial_escrita(CredencialEscrita("ana", "google_calendar", "primary", SecretStr("antes"), WRITE_SCOPE))
    repo.salvar_estado_oauth("estado-antigo", EstadoOAuth("agenda_google_rw", "ana", SecretStr("pkce"), "http://localhost", WRITE_SCOPE))
    local = repo.obter_conta("ana")
    google.claims["email_verified"] = False
    with pytest.raises(ErroGoogleOAuth, match="Identidade"):
        _callback(auth, google)
    assert repo.obter_conta("ana") == local

    google.claims["email_verified"] = True
    codigo = _callback(auth, google)
    sessao = auth.trocar_codigo(codigo.get_secret_value())
    assert sessao.estudante_id == "ana" and sessao.consentimento_lgpd_pendente
    vinculada = repo.obter_conta("ana")
    assert vinculada.google_sub == "sub-ana" and vinculada.email_verificado and vinculada.lgpd_pendente
    assert vinculada.senha_sal is None and vinculada.senha_hash is None
    assert repo.autenticar_sessao(sessao_anterior) is None
    with repo._conexao() as conn:
        assert conn.execute("SELECT count(*) FROM jornada_credenciais_escrita").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM jornada_oauth_estados WHERE estudante_id = 'ana'").fetchone()[0] == 0

    google.claims.update(email="bia@teste.org", email_verified=False)
    with pytest.raises(ErroGoogleOAuth, match="Identidade"):
        _callback(auth, google)
    with pytest.raises(VinculoGoogleError):
        repo.emitir_troca_google(sub="sub-ana", email="bia@teste.org", nome="Ana", email_verificado=False)
    google.claims["email_verified"] = True
    codigo = _callback(auth, google)
    assert auth.trocar_codigo(codigo.get_secret_value()).estudante_id == "ana"
    assert repo.obter_conta("bia").google_sub is None

    google.claims.update(sub="sub-intruso", email="ana@teste.org", email_verified=True)
    with pytest.raises(ErroGoogleOAuth, match="identidade Google"):
        _callback(auth, google)
    assert repo.obter_conta("ana").google_sub == "sub-ana"


def test_oauth_escrita_exige_sessao_titular_e_escopo_e_isola_leitura(ambiente):
    auth, repo, google, relogio, _ = ambiente
    for estudante in ("ana", "bia"):
        _conta_local(repo, estudante)
    token = repo.criar_sessao("ana").token.get_secret_value()
    outra_sessao = repo.criar_sessao("bia").token.get_secret_value()
    state = google.iniciar(auth.iniciar_agenda_rw(token))
    assert google.params["scope"] == WRITE_SCOPE
    assert google.params["include_granted_scopes"] == "true"
    assert google.params["access_type"] == "offline"
    assert google.params["prompt"] == "consent"
    assert "nonce" not in google.params
    with pytest.raises(ErroGoogleOAuth, match="Estado OAuth"):
        auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=outra_sessao)
    with pytest.raises(ErroGoogleOAuth, match="Estado OAuth"):
        auth.callback_login(state=state, code="codigo-google")
    assert not google.requisicoes

    auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    credencial = repo.obter_credencial_escrita("ana")
    assert credencial.expira_em == relogio[0] + timedelta(hours=1)
    assert credencial.provedor == "google_calendar" and credencial.escopo == f"{WRITE_SCOPE} openid"
    assert credencial.access_token.get_secret_value() == "access-secreto"
    assert credencial.refresh_token.get_secret_value() == "refresh-secreto"
    assert "access-secreto" not in repr(credencial) and "refresh-secreto" not in str(credencial)
    assert repo.obter_credencial_escrita("bia") is None
    with repo._conexao() as conn:
        assert conn.execute("SELECT COUNT(*) FROM credenciais_agenda").fetchone()[0] == 0
    with pytest.raises(ErroGoogleOAuth, match="já consumido"):
        auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)


def test_oauth_escrita_barra_escopo_insuficiente_e_sessao_revogada_durante_callback(ambiente):
    auth, repo, google, _, config = ambiente
    _conta_local(repo, "ana")
    token = repo.criar_sessao("ana").token.get_secret_value()
    config.google_calendar_rw_escopo = WRITE_SCOPE + ".owned"
    state = google.iniciar(auth.iniciar_agenda_rw(token))
    assert google.params["scope"] == WRITE_SCOPE + ".owned"
    google.resposta_token = httpx.Response(200, json={
        "scope": "https://www.googleapis.com/auth/calendar.readonly", "access_token": "access", "expires_in": 3600,
    })
    with pytest.raises(ErroGoogleOAuth, match="Credencial de escrita"):
        auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    google.resposta_token = None

    state = google.iniciar(auth.iniciar_agenda_rw(token))
    google.ao_trocar = lambda: repo.revogar_sessao(token)
    with pytest.raises(ErroGoogleOAuth, match="Sessão ativa"):
        auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    assert repo.obter_credencial_escrita("ana") is None


def test_oauth_escrita_aceita_escopo_readonly_incremental_e_barra_amplo(ambiente):
    auth, repo, google, _, config = ambiente
    _conta_local(repo, "ana")
    token = repo.criar_sessao("ana").token.get_secret_value()

    state = google.iniciar(auth.iniciar_agenda_rw(token))
    google.resposta_token = httpx.Response(200, json={
        "scope": f"openid https://www.googleapis.com/auth/calendar.readonly {WRITE_SCOPE}",
        "access_token": "access-rw",
        "refresh_token": "refresh-rw",
        "expires_in": 3600,
    })
    auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    credencial = repo.obter_credencial_escrita("ana")
    assert credencial is not None and credencial.access_token.get_secret_value() == "access-rw"

    auth_renovacao = GoogleAuth(
        repo,
        config=config,
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={
            "scope": f"https://www.googleapis.com/auth/calendar.readonly {WRITE_SCOPE}",
            "access_token": "access-renovado",
            "expires_in": 3600,
        })),
    )
    renovada = auth_renovacao.renovar_agenda_rw(credencial)
    assert renovada.access_token.get_secret_value() == "access-renovado"

    state = google.iniciar(auth.iniciar_agenda_rw(token))
    google.resposta_token = httpx.Response(200, json={
        "scope": f"https://www.googleapis.com/auth/calendar {WRITE_SCOPE}",
        "access_token": "access-amplo",
        "expires_in": 3600,
    })
    with pytest.raises(ErroGoogleOAuth, match="Credencial de escrita"):
        auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    assert repo.obter_credencial_escrita("ana").access_token.get_secret_value() == "access-renovado"


def test_rotas_google_exigem_cookie_e_aplicam_lgpd_antes_do_corpo(ambiente, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.main import app
    from app.modules.jornada.armazenamento import ArmazenamentoArquivos
    from app.modules.jornada.router import obter_servico
    from app.modules.jornada.service import ServicoJornada
    from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma

    auth, repo, google, _, _ = ambiente
    servico = ServicoJornada(
        repositorio=repo, google_auth=auth, armazenamento=ArmazenamentoArquivos(tmp_path / "uploads"),
        chroma_repo=RepositorioMateriaisChroma(persist_directory=tmp_path / "chroma"),
    )
    monkeypatch.setattr(settings, "calendarpit_origin", "")
    monkeypatch.setattr(settings, "google_oauth_frontend_url", "http://localhost:3000/")
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)
    with TestClient(app) as cliente, TestClient(app) as outro_navegador:
        credenciais = {"email": "ana@teste.org", "senha": "senha-anterior"}
        assert cliente.post("/api/v1/auth/cadastro", json={
            **credenciais, "nome": "Ana local", "consentimento_lgpd": {"versao_termo": "v1", "aceito": True},
        }).status_code == 201
        local = cliente.post("/api/v1/auth/login", json=credenciais)
        assert local.status_code == 200
        antiga = local.json()["token"]
        login_conta = cliente.post("/conta/login", json=credenciais)
        assert login_conta.status_code == 200
        token_conta = login_conta.json()["token"]
        inicio = cliente.get("/api/v1/auth/google/iniciar")
        assert inicio.status_code == 200
        state = google.iniciar(inicio.json()["url_autorizacao"])
        cookie = inicio.headers["Set-Cookie"]
        assert "sb_oauth_login_state=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
        assert repo.assinar_estado_navegador(state, finalidade="sb_oauth_login_state") in cookie
        assert hashlib.sha256(state.encode()).hexdigest() not in cookie and state not in cookie
        callback = "/api/v1/auth/google/callback"
        params = {"state": state, "code": "codigo-google"}
        assert outro_navegador.get(callback, params=params).status_code == 403
        assert cliente.get(callback, params=params | {"state": "outro"}).status_code == 403
        assert google.requisicoes == []
        resposta = cliente.get(callback, params=params, follow_redirects=False)
        assert resposta.status_code == 303
        destino = urlsplit(resposta.headers["Location"])
        assert not destino.query
        codigo = parse_qs(destino.fragment)["codigo"][0]
        assert "Max-Age=0" in resposta.headers["Set-Cookie"]
        troca = cliente.post("/api/v1/auth/google/trocar", json={"codigo": codigo})
        assert troca.status_code == 200
        sessao = troca.json()
        assert sessao["consentimento_lgpd_pendente"] is True
        assert sessao["token"] not in resposta.headers["Location"]
        assert cliente.post("/api/v1/auth/google/trocar", json={"codigo": codigo}).status_code == 400
        assert cliente.get("/api/v1/eu", headers={"Authorization": f"Bearer {antiga}"}).status_code == 401
        assert cliente.get("/conta/eu", headers={"Authorization": f"Bearer {token_conta}"}).status_code == 401
        assert cliente.post("/api/v1/auth/login", json=credenciais).status_code == 401
        cliente.headers["Authorization"] = f"Bearer {sessao['token']}"
        assert cliente.get("/api/v1/eu").json()["consentimento_lgpd_pendente"] is True
        for metodo, caminho in [
            ("GET", "/api/v1/eu/exportacao"), ("GET", "/api/v1/agenda/google/iniciar"),
            ("POST", "/api/v1/planos/previas"),
            ("POST", "/api/v1/agenda/calendarpit/conectar"), ("GET", "/api/v1/materiais"),
            ("GET", "/fluxo/materiais"), ("POST", "/multimodal/extrair"), ("POST", "/assistente/perguntar"),
        ]:
            barrada = cliente.request(metodo, caminho)
            assert barrada.status_code == 403
            assert barrada.json()["erro"]["codigo"] == "CONSENTIMENTO_LGPD_PENDENTE"
        aceite = "/api/v1/auth/lgpd/consentir"
        assert cliente.post(aceite, json={"aceito": False, "versao_termo": "v2"}).status_code == 422
        perfil = cliente.post(aceite, json={"aceito": True, "versao_termo": "v2"}).json()
        assert perfil["consentimento_lgpd_pendente"] is False
        assert cliente.get("/api/v1/materiais").json() == []
        assert cliente.post("/api/v1/agenda/calendarpit/conectar").status_code == 404

        inicio = cliente.get("/api/v1/agenda/google/iniciar")
        state = google.iniciar(inicio.json()["url_autorizacao"])
        assert "sb_oauth_agenda_state=" in inicio.headers["Set-Cookie"]
        conn = cliente.get("/api/v1/agenda/google/callback", params={"state": state, "code": "escrita"})
        assert conn.status_code == 200 and conn.json() == {"provedor_agenda": "google_calendar"}
        assert "Max-Age=0" in conn.headers["Set-Cookie"]
        exportacao = cliente.get("/api/v1/eu/exportacao")
        assert exportacao.status_code == 200 and exportacao.json()["consentimento_lgpd"]["versao_termo"] == "v2"
        for segredo in ("access-secreto", "refresh-secreto", sessao["token"], antiga):
            assert segredo not in exportacao.text and segredo not in conn.text
        assert cliente.delete("/api/v1/agenda/conexao").status_code == 204
        assert google.revogados == ["refresh-secreto"]
        assert cliente.get("/api/v1/eu").json()["provedor_agenda"] == "nenhum"
        assert cliente.delete("/api/v1/auth/sessao").status_code == 204


def test_oauth_escrita_exige_refresh_token_na_conexao_inicial(ambiente):
    auth, repo, google, _, config = ambiente
    _conta_local(repo, "ana")
    token = repo.criar_sessao("ana").token.get_secret_value()
    state = google.iniciar(auth.iniciar_agenda_rw(token))
    google.resposta_token = httpx.Response(200, json={
        "scope": WRITE_SCOPE, "access_token": "access-sem-refresh", "expires_in": 3600,
    })
    with pytest.raises(ErroGoogleOAuth, match="Credencial de escrita"):
        auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    assert repo.obter_credencial_escrita("ana") is None

    google.resposta_token = None
    state = google.iniciar(auth.iniciar_agenda_rw(token))
    auth.callback_agenda_rw(state=state, code="codigo-google", token_sessao=token)
    credencial = repo.obter_credencial_escrita("ana")
    assert credencial is not None and credencial.refresh_token is not None
    renovacao = GoogleAuth(
        repo, config=config,
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={
            "access_token": "access-renovado", "expires_in": 3600,
        })),
    )
    assert renovacao.renovar_agenda_rw(credencial).access_token.get_secret_value() == "access-renovado"


def test_limite_estado_publico_por_origem_eviccao_global_e_migracao(ambiente, tmp_path):
    import sqlite3

    from app.modules.jornada.repositorio import LimiteEstadoOAuthError

    auth, repo, _, relogio, _ = ambiente
    for _ in range(16):
        assert auth.iniciar_login(cliente="203.0.113.1").startswith("https://accounts.google.com/")
    with pytest.raises(LimiteEstadoOAuthError):
        auth.iniciar_login(cliente="203.0.113.1")
    assert auth.iniciar_login(cliente="203.0.113.2").startswith("https://accounts.google.com/")

    relogio[0] += timedelta(minutes=10)
    assert auth.iniciar_login(cliente="203.0.113.1").startswith("https://accounts.google.com/")

    with repo._transacao() as conn:
        conn.execute("DELETE FROM jornada_oauth_estados")
        conn.executemany(
            "INSERT INTO jornada_oauth_estados VALUES (?, 'login_google', NULL, ?, '', '', ?, NULL, ?)",
            [
                (f"state-{n}", b"estado", (relogio[0] + timedelta(seconds=n + 1)).isoformat(), f"origem-{n}")
                for n in range(4096)
            ],
        )
    assert auth.iniciar_login(cliente="203.0.113.99").startswith("https://accounts.google.com/")
    with repo._conexao() as conn:
        assert conn.execute("SELECT count(*) FROM jornada_oauth_estados").fetchone()[0] == 4096
        assert conn.execute("SELECT 1 FROM jornada_oauth_estados WHERE state_hash = 'state-0'").fetchone() is None

    legado = tmp_path / "legado.db"
    with sqlite3.connect(legado) as conn:
        conn.executescript("""
            CREATE TABLE jornada_contas (
                estudante_id TEXT PRIMARY KEY NOT NULL, nome TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                senha_sal BLOB, senha_hash BLOB, google_sub TEXT UNIQUE,
                email_verificado INTEGER NOT NULL DEFAULT 0, lgpd_versao TEXT, lgpd_aceito_em TEXT,
                lgpd_pendente INTEGER NOT NULL DEFAULT 0, revisao INTEGER NOT NULL DEFAULT 0,
                provedor_agenda TEXT NOT NULL DEFAULT 'nenhum', criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL
            );
            CREATE TABLE jornada_oauth_estados (
                state_hash TEXT PRIMARY KEY NOT NULL, finalidade TEXT NOT NULL, estudante_id TEXT,
                code_verifier_enc BLOB NOT NULL, redirect_uri TEXT NOT NULL, escopos TEXT NOT NULL,
                expira_em TEXT NOT NULL, consumido_em TEXT
            );
        """)
    migrado = RepositorioJornadaSQLite(legado, chave=b"k" * 32, agora=lambda: relogio[0])
    with migrado._conexao() as conn:
        colunas = {row[1] for row in conn.execute("PRAGMA table_info(jornada_oauth_estados)")}
        indices = {row[1] for row in conn.execute("PRAGMA index_list(jornada_oauth_estados)")}
        assert "origem_hash" in colunas
        assert "jornada_oauth_estados_origem" in indices


def test_desconexao_e_exclusao_revogam_token_google_e_renovacao_usa_margem_60s(ambiente, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.main import app
    from app.modules.jornada.armazenamento import ArmazenamentoArquivos
    from app.modules.jornada.router import obter_servico
    from app.modules.jornada.service import ServicoJornada
    from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma

    auth, repo, google, relogio, _ = ambiente
    servico = ServicoJornada(
        agora=lambda: relogio[0], repositorio=repo, google_auth=auth,
        armazenamento=ArmazenamentoArquivos(tmp_path / "uploads"),
        chroma_repo=RepositorioMateriaisChroma(persist_directory=tmp_path / "chroma"),
    )
    monkeypatch.setattr(settings, "calendarpit_origin", "")
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)

    with TestClient(app) as cliente:
        assert cliente.post("/api/v1/auth/cadastro", json={
            "nome": "Ana", "email": "ana@teste.org", "senha": "senha-local-123",
            "consentimento_lgpd": {"versao_termo": "v1", "aceito": True},
        }).status_code == 201
        token = cliente.post("/api/v1/auth/login", json={
            "email": "ana@teste.org", "senha": "senha-local-123",
        }).json()["token"]
        cliente.headers["Authorization"] = f"Bearer {token}"

        def conectar_google():
            inicio = cliente.get("/api/v1/agenda/google/iniciar")
            state = google.iniciar(inicio.json()["url_autorizacao"])
            assert cliente.get("/api/v1/agenda/google/callback", params={"state": state, "code": "c"}).status_code == 200

        conectar_google()
        conta = repo.obter_conta_por_email("ana@teste.org")
        estudante = servico.carregar(conta.estudante_id)

        # Não renova quando falta mais de 60s (expira em 3600s -> avança 3480s = 120s restantes)
        relogio[0] += timedelta(seconds=3480)
        reqs_antes = len(google.requisicoes)
        assert servico.cliente_agenda(estudante) is not None
        assert len(google.requisicoes) == reqs_antes

        # Com falha transitória de renovação e token ainda não expirado (59s restantes), reaproveita a credencial válida
        relogio[0] += timedelta(seconds=61)
        google.resposta_token = httpx.Response(503)
        assert servico.cliente_agenda(estudante) is not None

        # Renova proativamente quando faltam <= 60s e o provedor responde
        google.resposta_token = httpx.Response(200, json={
            "access_token": "access-proativo", "expires_in": 3600,
        })
        reqs_antes = len(google.requisicoes)
        renovado = servico.cliente_agenda(estudante)
        assert renovado is not None and len(google.requisicoes) == reqs_antes + 1
        assert repo.obter_credencial_escrita(conta.estudante_id).access_token.get_secret_value() == "access-proativo"

        # Após expiração real da credencial renovada, falha de renovação bloqueia o acesso
        relogio[0] += timedelta(seconds=3601)
        google.resposta_token = httpx.Response(503)
        from app.modules.agenda_escrita.claimed_calendar import ErroAgendaEscrita

        with pytest.raises(ErroAgendaEscrita, match="renovar"):
            servico.cliente_agenda(estudante)
        google.resposta_token = None

        # Desconectar com falha de rede na revogação ainda remove localmente e responde 204
        def falha_rede(_req):
            raise httpx.ConnectError("rede indisponível")

        google.resposta_revogacao = falha_rede
        assert cliente.delete("/api/v1/agenda/conexao").status_code == 204
        assert google.revogados == ["refresh-secreto"]
        assert repo.obter_credencial_escrita(conta.estudante_id) is None

        # A sessão envelheceu durante o teste de renovação. Reautentica antes da exclusão.
        negada = cliente.delete("/api/v1/eu")
        assert negada.status_code == 403 and negada.json()["erro"]["codigo"] == "REAUTENTICACAO_NECESSARIA"
        reautenticacao = cliente.post("/api/v1/auth/login", json={
            "email": "ana@teste.org", "senha": "senha-local-123",
        })
        assert reautenticacao.status_code == 200
        cliente.headers["Authorization"] = f"Bearer {reautenticacao.json()['token']}"

        # Exclusão LGPD tenta revogar e conclui mesmo se Google retornar 503
        google.revogados.clear()
        google.resposta_revogacao = httpx.Response(503)
        conectar_google()
        assert cliente.delete("/api/v1/eu").status_code == 204
        assert google.revogados == ["refresh-secreto"]
        assert repo.obter_conta_por_email("ana@teste.org") is None
        cliente.headers.pop("Authorization", None)

        # Rate limit via rota HTTP retorna 429 LIMITE_OAUTH mesmo variando X-Forwarded-For
        for indice in range(16):
            assert cliente.get(
                "/api/v1/auth/google/iniciar", headers={"X-Forwarded-For": f"198.51.100.{indice}"},
            ).status_code == 200
        limitado = cliente.get("/api/v1/auth/google/iniciar", headers={"X-Forwarded-For": "198.51.100.99"})
        assert limitado.status_code == 429
        assert limitado.json()["erro"]["codigo"] == "LIMITE_OAUTH"


def test_desconexao_e_exclusao_funcionam_com_cifra_corrompida_e_proxy_headers_desabilitados(ambiente, tmp_path, monkeypatch):
    import json
    from pathlib import Path

    import uvicorn
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.main import app
    from app.modules.jornada.armazenamento import ArmazenamentoArquivos
    from app.modules.jornada.router import obter_servico
    from app.modules.jornada.service import ServicoJornada
    from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma

    raiz = Path(__file__).resolve().parents[2]
    dockerfile_cmds = [
        json.loads(linha.strip().removeprefix("CMD").strip())
        for linha in (raiz / "api" / "Dockerfile").read_text(encoding="utf-8").splitlines()
        if linha.strip().startswith("CMD [")
    ]
    assert len(dockerfile_cmds) == 1
    assert dockerfile_cmds[0][:2] == ["uvicorn", "app.main:app"]
    assert "--no-proxy-headers" in dockerfile_cmds[0]

    for relativo in ("docker-compose.yml", "README.md", "api/README.md", "conhecimento.md", "web/src/app/page.tsx"):
        linhas = [
            linha for linha in (raiz / relativo).read_text(encoding="utf-8").splitlines()
            if "uvicorn app.main:app" in linha
        ]
        assert linhas, relativo
        assert all("--no-proxy-headers" in linha for linha in linhas), (relativo, linhas)

    cfg = uvicorn.Config(app, proxy_headers=False)
    cfg.load()
    assert cfg.proxy_headers is False and cfg.loaded_app is app

    auth, repo, google, relogio, _ = ambiente
    servico = ServicoJornada(
        agora=lambda: relogio[0], repositorio=repo, google_auth=auth,
        armazenamento=ArmazenamentoArquivos(tmp_path / "uploads"),
        chroma_repo=RepositorioMateriaisChroma(persist_directory=tmp_path / "chroma"),
    )
    monkeypatch.setattr(settings, "calendarpit_origin", "")
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)

    with TestClient(app) as cliente:
        assert cliente.post("/api/v1/auth/cadastro", json={
            "nome": "Ana", "email": "ana@teste.org", "senha": "senha-local-123",
            "consentimento_lgpd": {"versao_termo": "v1", "aceito": True},
        }).status_code == 201
        token = cliente.post("/api/v1/auth/login", json={
            "email": "ana@teste.org", "senha": "senha-local-123",
        }).json()["token"]
        cliente.headers["Authorization"] = f"Bearer {token}"

        def conectar_e_corromper():
            inicio = cliente.get("/api/v1/agenda/google/iniciar")
            state = google.iniciar(inicio.json()["url_autorizacao"])
            assert cliente.get("/api/v1/agenda/google/callback", params={"state": state, "code": "c"}).status_code == 200
            with repo._transacao() as conn:
                conn.execute(
                    "UPDATE jornada_credenciais_escrita SET access_token_enc = ?, refresh_token_enc = ?",
                    (b"cifra-invalida-1234", b"refresh-invalido-1234"),
                )

        conectar_e_corromper()
        assert cliente.delete("/api/v1/agenda/conexao").status_code == 204
        assert cliente.get("/api/v1/eu").json()["provedor_agenda"] == "nenhum"

        conectar_e_corromper()
        assert cliente.delete("/api/v1/eu").status_code == 204
        assert repo.obter_conta_por_email("ana@teste.org") is None


def test_renovacao_de_credencial_preserva_refresh_e_nao_restaura_conexao_apagada(ambiente):
    auth, repo, _, relogio, config = ambiente
    _conta_local(repo, "ana")
    original = CredencialEscrita(
        "ana", "google_calendar", "primary", SecretStr("acesso-original"), WRITE_SCOPE,
        SecretStr("refresh-estavel"), relogio[0],
    )
    repo.salvar_credencial_escrita(original)
    revogar = False

    def servidor(request):
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["refresh_token"] and form["refresh_token"] == ["refresh-estavel"]
        if revogar:
            repo.apagar_credencial_escrita("ana")
        return httpx.Response(200, json={"access_token": "access-renovado", "expires_in": 3600})

    auth = GoogleAuth(repo, config=config, transport=httpx.MockTransport(servidor))
    revisao = repo.obter_conta("ana").revisao
    auth.renovar_agenda_rw(original)
    renovada = repo.obter_credencial_escrita("ana")
    assert renovada.access_token.get_secret_value() == "access-renovado"
    assert renovada.refresh_token == original.refresh_token and renovada.escopo == original.escopo
    assert repo.obter_conta("ana").revisao == revisao
    revogar = True
    with pytest.raises(ErroGoogleOAuth, match="mudou durante"):
        auth.renovar_agenda_rw(renovada)
    assert repo.obter_credencial_escrita("ana") is None


def test_google_reautentica_e_exclui_com_lgpd_pendente(ambiente, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.main import app
    from app.modules.jornada.armazenamento import ArmazenamentoArquivos
    from app.modules.jornada.router import obter_servico
    from app.modules.jornada.service import ServicoJornada
    from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma

    auth, repo, google, relogio, _ = ambiente
    servico = ServicoJornada(
        repositorio=repo, google_auth=auth, armazenamento=ArmazenamentoArquivos(tmp_path / "uploads"),
        chroma_repo=RepositorioMateriaisChroma(persist_directory=tmp_path / "chroma"),
    )
    monkeypatch.setattr(settings, "google_oauth_frontend_url", "")
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)

    with TestClient(app) as cliente:
        def autenticar_google():
            inicio = cliente.get("/api/v1/auth/google/iniciar")
            assert inicio.status_code == 200
            state = google.iniciar(inicio.json()["url_autorizacao"])
            callback = cliente.get("/api/v1/auth/google/callback", params={"state": state, "code": "google"})
            assert callback.status_code == 200
            troca = cliente.post("/api/v1/auth/google/trocar", json=callback.json())
            assert troca.status_code == 200
            sessao = troca.json()
            assert sessao["consentimento_lgpd_pendente"]
            cliente.headers["Authorization"] = f"Bearer {sessao['token']}"
            return sessao

        primeira = autenticar_google()
        assert cliente.get("/conta/termo").status_code == 200
        assert cliente.get("/conta/eu").status_code == 200
        sem_senha = cliente.post("/conta/login", json={"email": "ana@teste.org", "senha": "senha-incorreta"})
        assert sem_senha.status_code == 401 and sem_senha.headers["WWW-Authenticate"] == "Bearer"
        recusada = cliente.request("DELETE", "/conta", json={"senha": "senha-incorreta"})
        assert recusada.status_code == 403 and "não tem senha local" in recusada.json()["detail"]

        relogio[0] += timedelta(minutes=15, microseconds=1)
        antiga = cliente.delete("/api/v1/eu")
        assert antiga.status_code == 403 and antiga.json()["erro"]["codigo"] == "REAUTENTICACAO_NECESSARIA"
        nova = autenticar_google()
        assert nova["estudante_id"] == primeira["estudante_id"] and nova["token"] != primeira["token"]
        assert cliente.delete("/api/v1/eu").status_code == 204
        assert repo.autenticar_sessao(primeira["token"]) is None
        assert repo.autenticar_sessao(nova["token"]) is None
