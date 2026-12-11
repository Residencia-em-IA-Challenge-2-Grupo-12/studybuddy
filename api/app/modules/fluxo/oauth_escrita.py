"""Autorização incremental de escrita vinculada ao navegador e à sessão original."""

import json
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from app.core import cifra
from app.modules.agenda_escrita.write_gate import WriteGateError
from app.modules.jornada.google_auth import ErroGoogleOAuth
from app.modules.jornada.service import FalhaJornada, ServicoJornada

COOKIE = "studybuddy_fluxo_agenda"
CAMINHO_CALLBACK = "/fluxo/agenda/escrita/oauth-callback"
ESCOPO = "https://www.googleapis.com/auth/calendar.events"
Origem = Literal["conta", "onboarding"]


def iniciar(jornada: ServicoJornada, token: str, origem: Origem) -> tuple[str, str, bool]:
    try:
        url = jornada.google_auth.iniciar_agenda_rw(token, fluxo=True)
        params = parse_qs(urlsplit(url).query)
        state = params["state"][0]
        redirect = urlsplit(params["redirect_uri"][0])
        cookie = cifra.cifrar(json.dumps([token, origem]), contexto=f"{COOKIE}:{state}")
    except (ErroGoogleOAuth, ValueError, cifra.ChaveAusente):
        raise FalhaJornada(503, "GOOGLE_OAUTH", "A conexão de escrita com o Google está indisponível.") from None
    assert cookie is not None
    return url, cookie, redirect.scheme == "https"


def validar_cookie(state: str | None, cookie: str | None) -> tuple[str, Origem]:
    try:
        if not state or not cookie or not cookie.startswith(cifra.PREFIXO):
            raise ValueError
        token, origem = json.loads(cifra.decifrar(cookie, contexto=f"{COOKIE}:{state}"))
        if origem not in ("conta", "onboarding"):
            raise ValueError
        return token, origem
    except (ValueError, UnicodeError, cifra.ChaveAusente):
        raise FalhaJornada(403, "OAUTH_ESTADO_INVALIDO", "Inicie a autorização neste navegador.") from None


def finalizar(jornada: ServicoJornada, token: str, state: str, code: str) -> str:
    conta = jornada.repositorio.autenticar_sessao(token, exigir_lgpd=True)
    if conta is None:
        raise FalhaJornada(401, "SESSAO_INVALIDA", "Sessão válida e consentimento LGPD obrigatórios.")
    try:
        with jornada.mutacao_agenda(conta.estudante_id):
            jornada.google_auth.callback_agenda_rw(state=state, code=code, token_sessao=token, fluxo=True)
    except ErroGoogleOAuth:
        raise FalhaJornada(400, "GOOGLE_OAUTH", "Não foi possível concluir a autorização do Google.") from None
    except WriteGateError:
        raise FalhaJornada(409, "AGENDA_OCUPADA", "Há uma operação em andamento na agenda.") from None
    return conta.estudante_id
