"""Identidade HTTP compartilhada. O Bearer tem precedência sobre o modo de desenvolvimento."""

from __future__ import annotations

from fastapi import Header, HTTPException, Query, Request, status

from app.core.config import settings
from app.modules.jornada.dependencias import get_repositorio_contas as get_repositorio_contas
from app.modules.jornada.dependencias import servico_da_requisicao

from .repositorio import RepositorioContas

ESTUDANTE_PADRAO = "estudante_padrao"


def contas_da_requisicao(request: Request) -> RepositorioContas:
    if settings.database_url.strip():
        contas = getattr(request.state, "contas_pg", None)
        if contas is not None:
            return contas
        provedor = request.app.dependency_overrides.get(get_repositorio_contas, get_repositorio_contas)
        return provedor()
    return RepositorioContas(repositorio=servico_da_requisicao(request).repositorio)


def token_do_header(authorization: str | None) -> str | None:
    if not authorization:
        return None
    tipo, _, token = authorization.partition(" ")
    return token.strip() or None if tipo.lower() == "bearer" else None


def estudante_sem_sessao(estudante_id: str | None, x_estudante_id: str | None) -> str | None:
    if settings.auth_obrigatoria:
        return None
    return (estudante_id or x_estudante_id or ESTUDANTE_PADRAO).strip() or ESTUDANTE_PADRAO


def get_estudante_id(
    request: Request,
    estudante_id: str | None = Query(default=None, min_length=1, max_length=120),
    x_estudante_id: str | None = Header(default=None, alias="X-Estudante-Id"),
    authorization: str | None = Header(default=None),
) -> str:
    if token_do_header(authorization):
        if titular := request.state.estudante_autenticado:
            return titular
        mensagem = "Sessão expirada ou inválida. Entre de novo."
    else:
        if titular := estudante_sem_sessao(estudante_id, x_estudante_id):
            return titular
        mensagem = "Entre na sua conta para continuar."
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=mensagem, headers={"WWW-Authenticate": "Bearer"})
