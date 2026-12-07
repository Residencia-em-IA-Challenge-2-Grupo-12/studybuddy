"""Dependências da exclusão usadas pelas rotas de conta, jornada e recuperação."""

from fastapi import FastAPI, Request

from app.modules.fluxo.router import get_repositorio
from app.modules.multimodal.router import get_cache_paginas, get_repositorio_vetorial

from .service import RecursosExclusao


def resolver_recursos_exclusao(app: FastAPI) -> RecursosExclusao:
    deps = app.dependency_overrides
    cache = deps.get(get_cache_paginas, get_cache_paginas)()
    repo_estudante = deps[get_repositorio]() if get_repositorio in deps else None
    vetorial = deps[get_repositorio_vetorial]() if get_repositorio_vetorial in deps else None
    return RecursosExclusao(cache.remover_estudante, repo_estudante, vetorial)


def recursos_exclusao(request: Request) -> RecursosExclusao:
    return resolver_recursos_exclusao(request.app)
