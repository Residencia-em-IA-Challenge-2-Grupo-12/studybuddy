"""OAuth do simulador CalendarPit 0.9.7 em loopback ou no serviço Compose."""

from __future__ import annotations

import hmac
import re
import secrets
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit

import httpx
from pydantic import SecretStr

from .contratos import token_bearer_valido

TransporteCalendarPit = Literal["loopback", "compose-eval"]
ORIGEM_COMPOSE = "http://calendarpit:4173"
ESCOPO_CALENDARPIT = "https://www.googleapis.com/auth/calendar"
_LOOPBACK = re.compile(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([0-9]{1,5})")
_CONSENT = re.compile(r'name="consent" value="([^"]{1,512})"')


class ErroCalendarPitOAuth(Exception):
    pass


def validar_origem_calendarpit(
    origem: str, *, modo: TransporteCalendarPit = "loopback",
) -> str:
    if modo not in ("loopback", "compose-eval"):
        raise ValueError("Modo CalendarPit inválido.")
    limpa = origem.removesuffix("/")
    match = _LOOPBACK.fullmatch(limpa)
    if match and 0 < int(match[1]) <= 65535 and int(match[1]) != 80:
        return limpa
    if modo == "compose-eval" and limpa == ORIGEM_COMPOSE:
        return limpa
    raise ValueError("CalendarPit requer uma origem HTTP de loopback ou o serviço Compose explícito.")


@dataclass(frozen=True)
class ClienteOAuthCalendarPit:
    client_id: str
    client_secret: SecretStr
    redirect_uris: tuple[str, ...] = field(repr=False)


def autorizar_calendarpit(
    *, origem: str, estudante_id: str, redirect_uri: str, cliente: ClienteOAuthCalendarPit,
    modo: TransporteCalendarPit = "loopback", transport: httpx.BaseTransport | None = None,
) -> SecretStr:
    origem = validar_origem_calendarpit(origem, modo=modo)
    callback_origem, separador, caminho = redirect_uri.rpartition("/")
    if (
        not estudante_id or not cliente.client_id or not cliente.client_secret.get_secret_value()
        or not separador or caminho != "callback" or redirect_uri not in cliente.redirect_uris
        or validar_origem_calendarpit(callback_origem) != callback_origem
        or modo == "compose-eval" and urlsplit(callback_origem).hostname != "127.0.0.1"
    ):
        raise ErroCalendarPitOAuth("Configuração OAuth do CalendarPit inválida.")

    state = secrets.token_hex(16)
    with httpx.Client(transport=transport, follow_redirects=False, timeout=5, trust_env=False) as client:
        def requisitar(metodo: str, rota: str, status: int, **kwargs: Any) -> httpx.Response:
            try:
                resposta = client.request(metodo, f"{origem}{rota}", **kwargs)
            except httpx.HTTPError:
                raise ErroCalendarPitOAuth("Falha de comunicação OAuth com o CalendarPit.") from None
            if resposta.status_code != status:
                raise ErroCalendarPitOAuth(f"Resposta OAuth inesperada do CalendarPit (HTTP {resposta.status_code}).")
            return resposta

        pagina = requisitar("GET", "/oauth/authorize", 200, params={
            "client_id": cliente.client_id, "redirect_uri": redirect_uri, "response_type": "code",
            "scope": ESCOPO_CALENDARPIT, "state": state,
        })
        consent = _CONSENT.search(pagina.text) if len(pagina.content) <= 1_000_000 else None
        if consent is None:
            raise ErroCalendarPitOAuth("Nonce de consentimento CalendarPit ausente.")
        decisao = requisitar("POST", "/oauth/authorize", 302, headers={"Origin": origem}, data={
            "consent": consent[1], "user_id": estudante_id, "decision": "approve",
        })
        destino = decisao.headers.get("Location", "")
        try:
            callback = urlsplit(destino)
            esperado = urlsplit(redirect_uri)
            parametros = parse_qs(callback.query, keep_blank_values=True, max_num_fields=16)
            if (
                not destino.startswith(f"{redirect_uri}?") or "#" in destino
                or callback._replace(query="") != esperado or "error" in parametros
            ):
                raise ValueError
        except ValueError:
            raise ErroCalendarPitOAuth("Callback CalendarPit difere do registrado.") from None
        states = parametros.get("state", [])
        codes = parametros.get("code", [])
        if len(states) != 1 or not states[0].isascii() or not hmac.compare_digest(state, states[0]):
            raise ErroCalendarPitOAuth("Estado OAuth do CalendarPit inválido.")
        if len(codes) != 1 or not 0 < len(codes[0]) <= 4096:
            raise ErroCalendarPitOAuth("Código OAuth do CalendarPit ausente ou inválido.")
        resposta = requisitar("POST", "/oauth/token", 200, data={
            "grant_type": "authorization_code", "code": codes[0], "redirect_uri": redirect_uri,
            "client_id": cliente.client_id, "client_secret": cliente.client_secret.get_secret_value(),
        })
        try:
            dados = resposta.json()
        except ValueError:
            raise ErroCalendarPitOAuth("Resposta de token do CalendarPit inválida.") from None
        token = dados.get("access_token") if isinstance(dados, dict) else None
        if not token_bearer_valido(token):
            raise ErroCalendarPitOAuth("Token do CalendarPit ausente ou inválido.")
        return SecretStr(token)
