"""Serviço compartilhado pelas duas superfícies HTTP."""

from threading import Lock

from fastapi import FastAPI, Request

from app.core.config import settings
from app.modules.conta.repositorio import RepositorioContas, criar_repositorio_contas

from .service import ServicoJornada

_trava = Lock()
_servico_padrao: ServicoJornada | None = None


def obter_servico() -> ServicoJornada:
    global _servico_padrao
    if settings.database_url.strip():
        raise RuntimeError("Jornada em Postgres em implantação (PR-R2).")
    with _trava:
        if _servico_padrao is None or _servico_padrao.repositorio.db_path != str(settings.estudantes_db_path):
            _servico_padrao = ServicoJornada()
        return _servico_padrao


def get_repositorio_contas() -> RepositorioContas:
    if settings.database_url.strip():
        return criar_repositorio_contas()
    return RepositorioContas(repositorio=obter_servico().repositorio)


def resolver_servico(app: FastAPI) -> ServicoJornada:
    if provedor := app.dependency_overrides.get(obter_servico):
        return provedor()
    if provedor := app.dependency_overrides.get(get_repositorio_contas):
        contas = provedor()
        with _trava:
            return contas.servico
    return obter_servico()


def servico_da_requisicao(request: Request) -> ServicoJornada:
    servico = getattr(request.state, "servico_jornada", None)
    return servico if servico is not None else resolver_servico(request.app)
