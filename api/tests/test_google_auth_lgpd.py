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

    def __call__(self, request):
        self.requisicoes.append(request)
        if request.url.path == "/oauth2/v1/certs":
            assert request.method == "GET" and request.url.host == "www.googleapis.com"
            return httpx.Response(200, json={"kid-teste": self.publica})

        assert request.method == "POST" and str(request.url) == "https://oauth2.googleapis.com/token"
        assert request.extensions["timeout"]["read"] == 15
        form = parse_qs(request.content.decode())
        assert form["client_id"] == ["aplicacao"] and form["client_secret"] == ["segredo-do-cliente"]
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
    assert google.params["access_type"] == "offline" and "nonce" not in google.params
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
