"""Limite de tamanho do corpo nas rotas de upload ([17.1]).

O Starlette lê e guarda o multipart inteiro (memória ou disco temporário) antes de a rota rodar,
então conferir o tamanho só dentro da rota chega tarde: um envio de 2 GB já ocupou 2 GB.
Este middleware ASGI recusa com 413 pelo `Content-Length` e, se o header mentir ou faltar,
conta os bytes enquanto o corpo chega e corta assim que passa do limite.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.caminhos import caminho_da_rota
from app.core.config import settings

# Folga para o envelope do multipart (boundaries, headers das partes e campos de texto do formulário)
MARGEM_MULTIPART_BYTES = 64 * 1024

# Prefixos das rotas que recebem arquivo
ROTAS_UPLOAD: tuple[str, ...] = ("/multimodal/",)


def limite_corpo_bytes() -> int:
    """Maior corpo aceito numa rota de upload: o limite do arquivo mais a folga do multipart."""
    return settings.arquivo_max_bytes + MARGEM_MULTIPART_BYTES


def mensagem_limite() -> str:
    limite_mib = settings.arquivo_max_bytes / (1024 * 1024)
    return f"Arquivo grande demais: o limite máximo é {limite_mib:.1f} MiB."


class _CorpoGrandeDemais(Exception):
    pass


class LimiteUploadMiddleware:
    """Recusa com 413 corpos maiores que `limite_corpo_bytes()` nas rotas de `ROTAS_UPLOAD`."""

    def __init__(self, app: ASGIApp, limite: Callable[[], int] = limite_corpo_bytes,
                 prefixos: tuple[str, ...] = ROTAS_UPLOAD) -> None:
        self.app = app
        self.limite = limite
        self.prefixos = prefixos

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not caminho_da_rota(scope).startswith(self.prefixos):
            await self.app(scope, receive, send)
            return

        limite = self.limite()
        declarado = _content_length(scope)
        if declarado is not None and declarado > limite:
            await _responder_413(send)
            return

        recebido = 0
        estourou = False

        async def receive_limitado() -> Message:
            nonlocal recebido, estourou
            mensagem = await receive()
            if mensagem["type"] == "http.request":
                recebido += len(mensagem.get("body", b""))
                if recebido > limite:
                    estourou = True
                    raise _CorpoGrandeDemais
            return mensagem

        async def send_filtrado(mensagem: Message) -> None:
            # Depois do corte, o app ainda pode tentar responder (ex.: 400 de parse); quem responde é o 413
            if not estourou:
                await send(mensagem)

        try:
            await self.app(scope, receive_limitado, send_filtrado)
        except _CorpoGrandeDemais:
            pass
        if estourou:
            await _responder_413(send)


def _content_length(scope: Scope) -> int | None:
    for nome, valor in scope.get("headers", []):
        if nome == b"content-length":
            try:
                return int(valor)
            except ValueError:
                return None
    return None


async def _responder_413(send: Send) -> None:
    corpo = json.dumps({"detail": mensagem_limite()}, ensure_ascii=False).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(corpo)).encode()),
            (b"connection", b"close"),
        ],
    })
    await send({"type": "http.response.body", "body": corpo})
