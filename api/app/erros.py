"""Tratamento de erros da API em um formato único ([11.2]). Camada de apresentação: só `app.main` importa.

Todo erro sai como JSON:

    {"codigo": "...", "mensagem": "texto para o usuário", "detail": ..., "request_id": "..."}

`detail` continua no formato que a web já lê (texto; lista de `{loc, msg, type}` no 422). Nenhum stack trace
chega ao usuário: o erro inesperado vira 500 genérico e o trace vai só para o log do servidor.
"""

from __future__ import annotations

import logging

import httpx
import ollama
import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core import rastreio

logger = logging.getLogger("studybuddy.erros")

_CODIGO_POR_STATUS = {
    400: "requisicao_invalida", 401: "nao_autenticado", 403: "proibido", 404: "nao_encontrado",
    405: "metodo_nao_permitido", 409: "conflito", 413: "arquivo_grande_demais", 422: "entrada_invalida",
    429: "muitas_requisicoes", 500: "erro_interno", 502: "servico_externo_falhou", 503: "servico_indisponivel",
    504: "tempo_esgotado",
}
_MENSAGEM_POR_STATUS = {
    401: "Entre na sua conta para continuar.",
    404: "Não encontrado.",
    422: "Alguns dados enviados não são válidos. Confira os campos destacados.",
    500: "Algo deu errado do nosso lado. Tente de novo em instantes.",
    503: "Um serviço necessário está fora do ar agora. Tente de novo em instantes.",
    504: "O modelo local demorou demais para responder. Tente de novo em instantes.",
}


def corpo_erro(status: int, *, codigo: str | None = None, mensagem: str | None = None, detail=None) -> dict:
    codigo = codigo or _CODIGO_POR_STATUS.get(status, "erro")
    if mensagem is None:
        mensagem = detail if isinstance(detail, str) else _MENSAGEM_POR_STATUS.get(status, "Não foi possível concluir.")
    return {"codigo": codigo, "mensagem": mensagem, "detail": mensagem if detail is None else detail,
            "request_id": rastreio.request_id.get()}


def _resposta(status: int, headers: dict | None = None, **kw) -> JSONResponse:
    return JSONResponse(corpo_erro(status, **kw), status_code=status, headers=headers)


async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    return _resposta(exc.status_code, detail=exc.detail, headers=getattr(exc, "headers", None))


async def _validacao(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Só local, mensagem e tipo: `input` e `ctx` podem trazer a senha ou o e-mail que o usuário digitou
    erros = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")} for e in exc.errors()]
    return _resposta(422, mensagem=_MENSAGEM_POR_STATUS[422], detail=erros)


async def _tempo_esgotado(_: Request, exc: Exception) -> JSONResponse:
    logger.warning("tempo esgotado num serviço externo", extra={"erro": type(exc).__name__})
    return _resposta(504, codigo="tempo_esgotado", mensagem=_MENSAGEM_POR_STATUS[504])


async def _modelo_fora(_: Request, exc: Exception) -> JSONResponse:
    logger.warning("modelo local indisponível", extra={"erro": type(exc).__name__})
    return _resposta(503, codigo="modelo_indisponivel",
                     mensagem="O modelo local (Ollama) está fora do ar ou sem o modelo baixado. Tente de novo em instantes.")


async def _banco_fora(_: Request, exc: Exception) -> JSONResponse:
    logger.error("banco de dados indisponível", extra={"erro": type(exc).__name__})
    return _resposta(503, codigo="banco_indisponivel",
                     mensagem="O banco de dados está fora do ar agora. Tente de novo em instantes.")


def erro_inesperado(exc: Exception) -> JSONResponse:
    """500 genérico para qualquer exceção não tratada. Chamado pelo middleware do `request_id`, que ainda tem o
    contexto da requisição (o handler de `Exception` do Starlette roda fora dele)."""
    logger.error("erro inesperado", exc_info=exc)
    return _resposta(500, codigo="erro_interno", mensagem=_MENSAGEM_POR_STATUS[500])


async def erro_no_middleware(request: Request, exc: Exception) -> JSONResponse:
    """A resolução de sessão no middleware roda antes dos handlers das rotas."""
    if isinstance(exc, psycopg.OperationalError):
        return await _banco_fora(request, exc)
    return erro_inesperado(exc)


def registrar(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(RequestValidationError, _validacao)
    app.add_exception_handler(httpx.TimeoutException, _tempo_esgotado)
    for tipo in (httpx.ConnectError, ConnectionError, ollama.ResponseError, ollama.RequestError):
        app.add_exception_handler(tipo, _modelo_fora)
    app.add_exception_handler(psycopg.OperationalError, _banco_fora)
