"""Login OIDC e consentimento incremental de escrita no Google Calendar."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx
from google.auth import exceptions as google_errors
from google.auth import jwt
from pydantic import SecretStr

from app.modules.conta.dominio import ContaIndisponivelError
from app.core import convites
from app.core.config import Settings, settings
from app.modules.agenda_escrita.contratos import token_bearer_valido

from .repositorio_pg import RepositorioJornadaPostgres
from .repositorio import (
    CredencialEscrita,
    EstadoOAuth,
    FinalidadeOAuth,
    RepositorioJornadaSQLite,
    SessaoJornada,
    VinculoGoogleError,
)
from .schemas import DTO, Email, Texto

_GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
_GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
_GOOGLE_REVOKE = "https://oauth2.googleapis.com/revoke"
_GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v1/certs"
_GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
_ESCOPO_LOGIN = "openid email profile"
_ESCOPO_CALENDAR = "https://www.googleapis.com/auth/calendar"
_ESCOPOS_ESCRITA = frozenset((f"{_ESCOPO_CALENDAR}.events", f"{_ESCOPO_CALENDAR}.events.owned"))
_ESCOPOS_CALENDAR_PERMITIDOS = _ESCOPOS_ESCRITA | frozenset((
    f"{_ESCOPO_CALENDAR}.readonly",
    f"{_ESCOPO_CALENDAR}.events.readonly",
))


class ErroGoogleOAuth(Exception):
    pass


class GoogleOAuthNaoConfigurado(ErroGoogleOAuth):
    pass


class _IdentidadeGoogle(DTO):
    sub: str
    email: Email
    name: Texto
    email_verified: bool


def _desafio(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


def _nonce(state: str) -> str:
    return _desafio("oidc:" + state)


def _redirect_valido(uri: str) -> bool:
    try:
        url = urlsplit(uri)
        return bool(
            url.hostname and url.username is None and url.password is None and not url.fragment
            and (url.scheme == "https" or url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1"))
        )
    except ValueError:
        return False


class GoogleAuth:
    def __init__(
        self, repositorio: RepositorioJornadaSQLite | RepositorioJornadaPostgres, *,
        config: Settings = settings, transport: httpx.BaseTransport | None = None,
    ):
        self._repo = repositorio
        self._config = config
        self._transport = transport

    def _requisicao(self, metodo: str, url: str, **kwargs: Any) -> dict:
        try:
            with httpx.Client(transport=self._transport, follow_redirects=False, timeout=15, trust_env=False) as client:
                resposta = client.request(metodo, url, **kwargs)
                resposta.raise_for_status()
                dados = resposta.json()
        except (httpx.HTTPError, ValueError):
            raise ErroGoogleOAuth("Resposta inválida do servidor OAuth do Google.") from None
        if not isinstance(dados, dict):
            raise ErroGoogleOAuth("Resposta inválida do servidor OAuth do Google.")
        return dados

    def _configurado(self, redirect_uri: str) -> None:
        if not (self._config.google_oauth_client_id and self._config.google_oauth_client_secret
                and _redirect_valido(redirect_uri)):
            raise GoogleOAuthNaoConfigurado("OAuth do Google não está configurado.")

    def _iniciar(
        self, finalidade: FinalidadeOAuth, redirect_uri: str, escopo: str, *,
        estudante_id: str | None = None, cliente: str | None = None, token_sessao: str | None = None,
    ) -> str:
        self._configurado(redirect_uri)
        state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
        params = {
            "client_id": self._config.google_oauth_client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": escopo,
            "state": state,
            "code_challenge": _desafio(verifier),
            "code_challenge_method": "S256",
            "include_granted_scopes": "false",
        }
        if finalidade == "login_google":
            params["nonce"] = _nonce(state)
        else:
            params.update(include_granted_scopes="true", access_type="offline", prompt="consent")
        estado = EstadoOAuth(finalidade, estudante_id, SecretStr(verifier), redirect_uri, escopo)
        try:
            if isinstance(self._repo, RepositorioJornadaPostgres):
                self._repo.salvar_estado_oauth(state, estado, cliente=cliente, token_sessao=token_sessao)
            else:
                self._repo.salvar_estado_oauth(state, estado, cliente=cliente)
        except ContaIndisponivelError:
            raise ErroGoogleOAuth("Sessão ativa e consentimento LGPD obrigatórios.") from None
        return f"{_GOOGLE_AUTHORIZE}?{urlencode(params)}"

    def _caminho_publico(self, caminho: str) -> str:
        raiz = (getattr(self._config, "api_raiz", "") or "").rstrip("/")
        return f"{raiz}{caminho}"

    def iniciar_login(self, *, cliente: str | None = None, caminho_callback: str | None = None) -> str:
        redirect = self._config.google_oauth_redirect_uri
        if caminho_callback and _redirect_valido(redirect):
            redirect = urlunsplit(urlsplit(redirect)._replace(path=self._caminho_publico(caminho_callback), query=""))
        return self._iniciar("login_google", redirect, _ESCOPO_LOGIN, cliente=cliente)

    def _estudante_consentido(self, token_sessao: str) -> str:
        conta = self._repo.autenticar_sessao(token_sessao, exigir_lgpd=True)
        if conta is None:
            raise ErroGoogleOAuth("Sessão ativa e consentimento LGPD obrigatórios.")
        return conta.estudante_id

    def iniciar_agenda_rw(self, token_sessao: str, *, fluxo: bool = False) -> str:
        estudante_id = self._estudante_consentido(token_sessao)
        escopo = self._config.google_calendar_rw_escopo
        redirect = self._config.google_calendar_rw_redirect_uri
        if fluxo:
            escopo = f"{_ESCOPO_CALENDAR}.events"
            partes = urlsplit(self._config.google_calendar_fluxo_rw_redirect_uri or redirect)
            redirect = urlunsplit(partes._replace(path=self._caminho_publico("/fluxo/agenda/escrita/oauth-callback")))
        if escopo not in _ESCOPOS_ESCRITA:
            raise ErroGoogleOAuth("Escopo Google Calendar de escrita inválido.")
        return self._iniciar(
            "agenda_google_rw", redirect, escopo,
            estudante_id=estudante_id, token_sessao=token_sessao,
        )

    def _trocar_google(
        self, state: str, code: str, finalidade: FinalidadeOAuth, *, estudante_id: str | None = None,
        token_sessao: str | None = None,
    ) -> tuple[EstadoOAuth, dict]:
        if not state or not code:
            raise ErroGoogleOAuth("Estado e código de autorização obrigatórios.")
        try:
            if isinstance(self._repo, RepositorioJornadaPostgres):
                estado = self._repo.consumir_estado_oauth(
                    state, finalidade, estudante_id=estudante_id, token_sessao=token_sessao,
                )
            else:
                estado = self._repo.consumir_estado_oauth(state, finalidade, estudante_id=estudante_id)
        except ContaIndisponivelError:
            raise ErroGoogleOAuth("Sessão ativa e consentimento LGPD obrigatórios.") from None
        if estado is None:
            raise ErroGoogleOAuth("Estado OAuth inválido, expirado ou já consumido.")
        self._configurado(estado.redirect_uri)
        tokens = self._requisicao("POST", _GOOGLE_TOKEN, data={
            "client_id": self._config.google_oauth_client_id,
            "client_secret": self._config.google_oauth_client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": estado.redirect_uri,
            "code": code,
            "code_verifier": estado.code_verifier.get_secret_value(),
        })
        return estado, tokens

    def _verificar_oidc(self, token: object, state: str) -> _IdentidadeGoogle:
        if not isinstance(token, str) or not token or len(token) > 16_384:
            raise ErroGoogleOAuth("Token de identidade do Google ausente ou inválido.")
        certs = self._requisicao("GET", _GOOGLE_CERTS)
        try:
            claims = jwt.decode(token, certs=certs, audience=self._config.google_oauth_client_id)
            nonce = claims.get("nonce")
            sub = claims.get("sub")
            if (
                claims.get("iss") not in _GOOGLE_ISSUERS
                or type(claims.get("iat")) is not int or type(claims.get("exp")) is not int
                or claims["exp"] <= claims["iat"] or not isinstance(nonce, str) or not nonce.isascii()
                or not hmac.compare_digest(nonce, _nonce(state))
                or not isinstance(sub, str) or not sub.strip() or len(sub) > 255
                or claims.get("email_verified") is not True
            ):
                raise ValueError
            email, nome = claims.get("email"), claims.get("name")
            if isinstance(email, str) and (nome is None or isinstance(nome, str) and not nome.strip()):
                nome = email.strip().split("@", 1)[0][:80]
            return _IdentidadeGoogle(
                sub=sub, email=email, name=nome,
                email_verified=claims["email_verified"],
            )
        except (google_errors.GoogleAuthError, ValueError, TypeError, OverflowError):
            raise ErroGoogleOAuth("Identidade do Google inválida.") from None

    def callback_login(self, *, state: str, code: str) -> SecretStr:
        _, tokens = self._trocar_google(state, code, "login_google")
        identidade = self._verificar_oidc(tokens.get("id_token"), state)
        if not convites.email_convidado(identidade.email, getattr(self._config, "cadastro_convites", None)):
            raise ErroGoogleOAuth(convites.MENSAGEM)
        try:
            return self._repo.emitir_troca_google(
                sub=identidade.sub, email=identidade.email, nome=identidade.name, email_verificado=identidade.email_verified,
            )
        except (ContaIndisponivelError, VinculoGoogleError):
            raise ErroGoogleOAuth("Não foi possível entrar com essa identidade Google.") from None

    def trocar_codigo(self, codigo: str) -> SessaoJornada:
        sessao = self._repo.trocar_codigo_por_sessao(codigo)
        if sessao is None:
            raise ErroGoogleOAuth("Código de troca inválido, expirado ou já consumido.")
        return sessao

    def callback_agenda_rw(self, *, state: str, code: str, token_sessao: str, fluxo: bool = False) -> None:
        estudante_id = self._estudante_consentido(token_sessao)
        estado, tokens = self._trocar_google(
            state, code, "agenda_google_rw", estudante_id=estudante_id, token_sessao=token_sessao,
        )
        if fluxo and estado.escopos != f"{_ESCOPO_CALENDAR}.events":
            raise ErroGoogleOAuth("Escopo Google Calendar de escrita inválido.")
        credencial = self._credencial_rw(tokens, estudante_id, estado.escopos, exigir_refresh=True)
        try:
            self._repo.salvar_credencial_escrita(credencial, token_sessao=token_sessao)
        except ContaIndisponivelError:
            raise ErroGoogleOAuth("Sessão ativa e consentimento LGPD obrigatórios.") from None

    def _credencial_rw(
        self, tokens: dict, estudante_id: str, escopo_exigido: str, *, exigir_refresh: bool = False,
    ) -> CredencialEscrita:
        escopo, access = tokens.get("scope"), tokens.get("access_token")
        escopos = escopo.split() if isinstance(escopo, str) else []
        escopos_calendar = {s for s in escopos if s == _ESCOPO_CALENDAR or s.startswith(f"{_ESCOPO_CALENDAR}.")}
        refresh, segundos = tokens.get("refresh_token"), tokens.get("expires_in")
        tipo = tokens.get("token_type", "Bearer")
        if not (
            escopo_exigido in escopos and escopos_calendar <= _ESCOPOS_CALENDAR_PERMITIDOS
            and token_bearer_valido(access)
            and (refresh is not None if exigir_refresh else True)
            and (refresh is None or isinstance(refresh, str) and 0 < len(refresh) <= 4096)
            and type(segundos) is int and 0 < segundos <= 2**31 - 1
            and isinstance(tipo, str) and tipo.casefold() == "bearer"
        ):
            raise ErroGoogleOAuth("Credencial de escrita do Google Calendar inválida.")
        return CredencialEscrita(
            estudante_id, "google_calendar", "primary", SecretStr(access), escopo,
            SecretStr(refresh) if refresh is not None else None,
            self._repo.agora() + timedelta(seconds=segundos),
        )

    def renovar_agenda_rw(
        self, anterior: CredencialEscrita, *, token_sessao: str | None = None,
    ) -> CredencialEscrita:
        if anterior.provedor != "google_calendar" or anterior.refresh_token is None:
            raise ErroGoogleOAuth("Reconecte a agenda Google para continuar.")
        escopo = next((s for s in anterior.escopo.split() if s in _ESCOPOS_ESCRITA), None)
        if escopo is None or not self._config.google_oauth_client_id or not self._config.google_oauth_client_secret:
            raise ErroGoogleOAuth("Reconecte a agenda Google para continuar.")
        tokens = self._requisicao("POST", _GOOGLE_TOKEN, data={
            "client_id": self._config.google_oauth_client_id,
            "client_secret": self._config.google_oauth_client_secret,
            "grant_type": "refresh_token", "refresh_token": anterior.refresh_token.get_secret_value(),
        })
        tokens.setdefault("scope", anterior.escopo)
        tokens.setdefault("refresh_token", anterior.refresh_token.get_secret_value())
        nova = self._credencial_rw(tokens, anterior.estudante_id, escopo)
        if isinstance(self._repo, RepositorioJornadaPostgres):
            renovada = self._repo.renovar_credencial_escrita(anterior, nova, token_sessao=token_sessao)
        else:
            renovada = self._repo.renovar_credencial_escrita(anterior, nova)
        if renovada:
            return nova
        raise ErroGoogleOAuth("A conexão com o Google Calendar mudou durante a renovação.")

    def revogar_credencial_agenda(self, credencial: CredencialEscrita | None) -> bool:
        if credencial is None or credencial.provedor != "google_calendar":
            return False
        return self.revogar_token(credencial.refresh_token or credencial.access_token)

    def revogar_token(self, token: SecretStr) -> bool:
        try:
            with httpx.Client(transport=self._transport, follow_redirects=False, timeout=5, trust_env=False) as client:
                resposta = client.post(_GOOGLE_REVOKE, data={"token": token.get_secret_value()})
            if resposta.status_code == 200:
                return True
            return resposta.status_code == 400 and resposta.json().get("error") == "invalid_token"
        except (httpx.HTTPError, ValueError, AttributeError):
            return False
