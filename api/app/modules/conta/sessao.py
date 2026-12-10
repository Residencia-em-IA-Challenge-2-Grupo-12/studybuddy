"""Leitura do token de sessão. A dependência `get_estudante_id` fica em `app.dependencias`."""

from __future__ import annotations

ESTUDANTE_PADRAO = "estudante_padrao"


def token_do_header(authorization: str | None) -> str | None:
    if not authorization:
        return None
    tipo, _, token = authorization.partition(" ")
    return token.strip() or None if tipo.lower() == "bearer" else None
