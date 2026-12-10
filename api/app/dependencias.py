"""Providers de dependência da API (`Depends`): o único lugar que escolhe as implementações concretas.

Os routers importam daqui e nunca uns dos outros. Os testes trocam qualquer provider com
`app.dependency_overrides[provider] = ...`. Ver a seção "Arquitetura do backend" do `AGENTS.md`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, Header, HTTPException, Query, status

from app.core.config import settings
from app.infra import llm as _llm  # noqa: F401  registra o Ollama na porta app.core.modelos_llm
from app.modules.rag import repository as _busca  # noqa: F401  registra o pgvector na porta app.core.busca_cientifica
from app.modules.agentes.contratos import ExtratorDocumentos, ProvedorAgenda
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg
from app.modules.conta.repositorio import RepositorioContas, RepositorioContasPg
from app.modules.conta.repositorio_memoria import RepositorioContasMemoria
from app.modules.conta.sessao import ESTUDANTE_PADRAO, token_do_header
from app.modules.multimodal.service import CachePaginasPendentes

# ---------------------------------------------------------------- Repositórios


_REPOSITORIO_MEMORIA = RepositorioEstudanteMemoria()


def get_repositorio_estudante() -> RepositorioEstudante:
    """Repositório do estudante (perfil, check-ins, materiais, compromissos, agenda e planos).

    Postgres pela `DATABASE_URL`. Sem ela (só em desenvolvimento sem banco), um repositório em memória do processo.
    """
    url = settings.database_url.strip()
    return RepositorioEstudantePg(url) if url else _REPOSITORIO_MEMORIA


def get_repositorio_vetorial():
    """Repositório vetorial dos materiais do estudante no pgvector.

    A fábrica é buscada no módulo a cada chamada para o `conftest.py` conseguir trocá-la nos testes.
    """
    from app.modules.multimodal import repositorio_materiais

    return repositorio_materiais.criar_repositorio_materiais()


_CONTAS_MEMORIA = RepositorioContasMemoria()


def criar_repositorio_contas() -> RepositorioContas:
    """Contas no Postgres pela `DATABASE_URL`; sem ela (só em desenvolvimento sem banco), em memória do processo."""
    url = settings.database_url.strip()
    return RepositorioContasPg(url) if url else _CONTAS_MEMORIA


def get_repositorio_contas() -> RepositorioContas:
    """Repositório de contas e sessões."""
    return criar_repositorio_contas()


# ---------------------------------------------------------------- Sessão


def _nao_autenticado(mensagem: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=mensagem, headers={"WWW-Authenticate": "Bearer"})


def get_estudante_id(
    estudante_id: str | None = Query(default=None, min_length=1, max_length=120),
    x_estudante_id: str | None = Header(default=None, alias="X-Estudante-Id"),
    authorization: str | None = Header(default=None),
    contas: RepositorioContas = Depends(get_repositorio_contas),
) -> str:
    """Quem é o estudante desta requisição ([8.2]): sempre pela sessão, nunca pelo corpo.

    Com `AUTH_OBRIGATORIA=true` (padrão), sem `Authorization: Bearer <token>` válido responde 401.
    Com `false` (só desenvolvimento e os testes antigos), sem token vale o `X-Estudante-Id` ou o estudante
    padrão; com token, o token manda e o header é ignorado.
    """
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
            return criar_repositorio_contas().estudante_da_sessao(token)
        except Exception:
            return None
    return None if settings.auth_obrigatoria else x_estudante_id


# ---------------------------------------------------------------- Agentes e integrações


def get_maestro():
    """Maestro com os agentes reais. O Research é montado por requisição."""
    from app.modules.agentes.maestro import maestro_padrao

    return maestro_padrao(research=None)


def get_provedor_agenda() -> ProvedorAgenda | None:
    """`ProvedorAgenda` somente leitura. `None` deixa o service montar o do Google com a credencial do estudante."""
    return None


def get_oauth_token_client() -> Callable[[str, dict[str, str]], dict[str, Any]] | None:
    """Cliente de troca do código OAuth. `None` usa o cliente HTTP real do Google."""
    return None


# ---------------------------------------------------------------- Multimodal e assistente

_CACHE_PAGINAS = CachePaginasPendentes()


def get_extrator_documentos() -> ExtratorDocumentos | None:
    """Extrator de documentos. `None` usa `ExtratorPDF`/`ExtratorImagem`."""
    return None


def get_cache_paginas() -> CachePaginasPendentes:
    """Cache temporário de páginas de PDF entre `/multimodal/extrair` e `/multimodal/confirmar`."""
    return _CACHE_PAGINAS


def get_gerador_material() -> Callable[[str, str], str] | None:
    """Gerador de respostas sobre os materiais. `None` usa o LLM configurado."""
    return None


def get_corte_tau_material() -> float | None:
    """Corte do porteiro de materiais. `None` usa o valor da configuração."""
    return None
