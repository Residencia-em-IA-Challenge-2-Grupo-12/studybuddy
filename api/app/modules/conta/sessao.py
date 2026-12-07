"""Identidade HTTP compartilhada. O Bearer tem precedência sobre o modo de desenvolvimento."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Query, Request, status

from app.core.config import settings
from app.modules.jornada.dependencias import get_repositorio_contas as get_repositorio_contas
from app.modules.jornada.dependencias import servico_da_requisicao
from app.modules.jornada.service import ServicoJornada

from .repositorio import RepositorioContas

ESTUDANTE_PADRAO = "estudante_padrao"


def contas_da_requisicao(servico: ServicoJornada = Depends(servico_da_requisicao)) -> RepositorioContas:
    return RepositorioContas(repositorio=servico.repositorio)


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
        if sessao := request.state.sessao:
            return sessao.conta.estudante_id
        mensagem = "Sessão expirada ou inválida. Entre de novo."
    else:
        if titular := estudante_sem_sessao(estudante_id, x_estudante_id):
            return titular
        mensagem = "Entre na sua conta para continuar."
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=mensagem, headers={"WWW-Authenticate": "Bearer"})
