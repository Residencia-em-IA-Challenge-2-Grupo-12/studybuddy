"""Dependências da exclusão usadas pelas rotas de conta, jornada e recuperação."""

from fastapi import FastAPI

from app.dependencias import get_cache_paginas, get_repositorio_estudante, get_repositorio_vetorial

from .service import RecursosExclusao


def resolver_recursos_exclusao(app: FastAPI) -> RecursosExclusao:
    deps = app.dependency_overrides
    cache = deps.get(get_cache_paginas, get_cache_paginas)()
    repo_estudante = deps.get(get_repositorio_estudante, get_repositorio_estudante)()
    vetorial = deps[get_repositorio_vetorial]() if get_repositorio_vetorial in deps else None
    return RecursosExclusao(cache.remover_estudante, repo_estudante, vetorial)
