"""Quem é o estudante desta requisição ([8.2]): sempre pela sessão, nunca pelo corpo.

Com `AUTH_OBRIGATORIA=true` (padrão), rota da jornada sem `Authorization: Bearer <token>` válido responde 401.
Com `false` (só desenvolvimento e os testes antigos), sem token vale o `X-Estudante-Id` ou o estudante padrão;
com token, o token manda e o header é ignorado.
"""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, Query, status

from app.core.config import settings

from .repositorio import RepositorioContas

ESTUDANTE_PADRAO = "estudante_padrao"


def get_repositorio_contas() -> RepositorioContas:
    """Dependência injetável (sobrescrevível nos testes)."""
    return RepositorioContas(settings.estudantes_db_path)


def token_do_header(authorization: str | None) -> str | None:
    if not authorization:
        return None
    tipo, _, token = authorization.partition(" ")
    return token.strip() or None if tipo.lower() == "bearer" else None


def _nao_autenticado(mensagem: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=mensagem, headers={"WWW-Authenticate": "Bearer"})


def get_estudante_id(
    estudante_id: str | None = Query(default=None, min_length=1, max_length=120),
    x_estudante_id: str | None = Header(default=None, alias="X-Estudante-Id"),
    authorization: str | None = Header(default=None),
    contas: RepositorioContas = Depends(get_repositorio_contas),
) -> str:
    token = token_do_header(authorization)
    if token:
        dono = contas.estudante_da_sessao(token)
        if dono is None:
            raise _nao_autenticado("Sessão expirada ou inválida. Entre de novo.")
        return dono
    if settings.auth_obrigatoria:
        raise _nao_autenticado("Entre na sua conta para continuar.")
    valor = (estudante_id or x_estudante_id or ESTUDANTE_PADRAO).strip()
    return valor or ESTUDANTE_PADRAO


def estudante_para_auditoria(authorization: str | None, x_estudante_id: str | None) -> str | None:
    """Melhor esforço para o pseudônimo da auditoria ([0.6]), no middleware, antes das dependências."""
    token = token_do_header(authorization)
    if token:
        try:
            return RepositorioContas(settings.estudantes_db_path).estudante_da_sessao(token)
        except Exception:
            return None
    return None if settings.auth_obrigatoria else x_estudante_id
