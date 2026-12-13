"""Operações HTTP compartilhadas pelas rotas OAuth."""

import hmac
from urllib.parse import parse_qs, urlsplit

from fastapi import Request, Response

from app.core.config import settings

from . import schemas as s
from .service import FalhaJornada, ServicoJornada


def _guardar_estado(
    request: Request, response: Response, servico: ServicoJornada, cookie: str, caminho: str, url: str,
) -> s.GoogleIniciarOut:
    estado = parse_qs(urlsplit(url).query)["state"][0]
    response.set_cookie(
        cookie, servico.repositorio.assinar_estado_navegador(estado, finalidade=cookie), max_age=600, path=settings.caminho_publico(caminho),
        httponly=True, samesite="lax", secure=request.url.scheme == "https",
    )
    response.headers["Cache-Control"] = "no-store"
    return s.GoogleIniciarOut(url_autorizacao=url)


def _verificar_estado(request: Request, servico: ServicoJornada, cookie: str, state: str) -> None:
    esperado = request.cookies.get(cookie, "")
    digest = servico.repositorio.assinar_estado_navegador(state, finalidade=cookie)
    if not esperado.isascii() or not hmac.compare_digest(esperado, digest):
        raise FalhaJornada(403, "OAUTH_ESTADO_INVALIDO", "Inicie a autorização neste navegador.")


def _limpar_estado(resposta: Response, request: Request, cookie: str, caminho_callback: str) -> Response:
    resposta.delete_cookie(cookie, path=settings.caminho_publico(caminho_callback), httponly=True, samesite="lax", secure=request.url.scheme == "https")
    resposta.headers["Cache-Control"] = "no-store"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    return resposta


def _origem_cliente(request: Request) -> str:
    return request.client.host if request.client and request.client.host else "desconhecido"
