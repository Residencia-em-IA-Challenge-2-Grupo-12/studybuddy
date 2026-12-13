"""Respostas HTTP do limite de tentativas (app/core/limite_tentativas.py): 429 com Retry-After."""

import math

from fastapi import HTTPException, Request

from app.core.limite_tentativas import (  # noqa: F401 (reexporta para os routers)
    CADASTRO_POR_IP, LOGIN_POR_CONTA, LOGIN_POR_IP, LimiteTentativas, chave_conta,
)


def ip_do_cliente(request: Request) -> str:
    return request.client.host if request.client and request.client.host else "desconhecido"


def exigir_folga(limite: LimiteTentativas, chave: str) -> None:
    espera = limite.espera(chave)
    if espera:
        raise HTTPException(
            429, detail="Muitas tentativas. Aguarde alguns minutos e tente de novo.",
            headers={"Retry-After": str(math.ceil(espera))},
        )


def contar_tentativa(limite: LimiteTentativas, chave: str) -> None:
    """Confere a folga e já conta esta tentativa."""
    exigir_folga(limite, chave)
    limite.registrar(chave)
