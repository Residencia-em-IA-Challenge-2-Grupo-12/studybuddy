"""Leitura do token de sessão e pseudônimo da auditoria. A dependência `get_estudante_id` fica em `app.dependencias`."""

from __future__ import annotations

from app.core.config import settings

from .repositorio import criar_repositorio_contas

ESTUDANTE_PADRAO = "estudante_padrao"


def token_do_header(authorization: str | None) -> str | None:
    if not authorization:
        return None
    tipo, _, token = authorization.partition(" ")
    return token.strip() or None if tipo.lower() == "bearer" else None


def estudante_para_auditoria(authorization: str | None, x_estudante_id: str | None) -> str | None:
    """Melhor esforço para o pseudônimo da auditoria ([0.6]), no middleware, antes das dependências."""
    token = token_do_header(authorization)
    if token:
        try:
            return criar_repositorio_contas().estudante_da_sessao(token)
        except Exception:
            return None
    return None if settings.auth_obrigatoria else x_estudante_id
