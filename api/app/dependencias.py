"""Providers de dependência da API (`Depends`): o único lugar que escolhe as implementações concretas.

Os routers importam daqui e nunca uns dos outros. Os testes trocam qualquer provider com
`app.dependency_overrides[provider] = ...`. Ver a seção "Arquitetura do backend" do `AGENTS.md`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from threading import Lock
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.infra import llm as _llm  # noqa: F401  registra o Ollama na porta app.core.modelos_llm
from app.modules.rag import repository as _busca  # noqa: F401  registra o pgvector na porta app.core.busca_cientifica
from app.modules.agentes.contratos import ExtratorDocumentos, ProvedorAgenda
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg
from app.modules.conta.repositorio import RepositorioContas, RepositorioContasJornada
from app.modules.conta.sessao import ESTUDANTE_PADRAO, token_do_header
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres
from app.modules.jornada.service import Estudante, FalhaJornada, RecursosExclusao, ServicoJornada
from app.modules.maestro.notificacoes import RepositorioNotificacoes, criar_repositorio_notificacoes
from app.modules.maestro.sessao import RepositorioSessao, criar_repositorio_sessao
from app.modules.multimodal.service import CachePaginasPendentes

# ---------------------------------------------------------------- Repositórios


_REPOSITORIO_MEMORIA = RepositorioEstudanteMemoria()


def get_repositorio_estudante() -> RepositorioEstudante:
    """Repositório do estudante (perfil, check-ins, materiais, compromissos, agenda e planos).

    Postgres pela `DATABASE_URL`. Sem ela (só em desenvolvimento sem banco), um repositório em memória do processo.
    """
    url = settings.database_url.strip()
    return RepositorioEstudantePg(url) if url else _REPOSITORIO_MEMORIA


_MEMORIA_MAESTRO: dict[int, tuple] = {}


def _maestro_em_memoria(repo: RepositorioEstudante) -> tuple:
    """Sessão e notificações em memória, uma dupla por repositório do estudante (os testes trocam o repositório)."""
    if id(repo) not in _MEMORIA_MAESTRO or _MEMORIA_MAESTRO[id(repo)][0] is not repo:
        _MEMORIA_MAESTRO[id(repo)] = (repo, criar_repositorio_sessao(repo), criar_repositorio_notificacoes(repo))
    return _MEMORIA_MAESTRO[id(repo)]


def get_repositorio_sessao(repo: RepositorioEstudante = Depends(get_repositorio_estudante)) -> RepositorioSessao:
    """Conversa do Maestro ([1.1])."""
    return criar_repositorio_sessao(repo) if repo.usa_postgres else _maestro_em_memoria(repo)[1]


def get_repositorio_notificacoes(
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
) -> RepositorioNotificacoes:
    """Notificações pendentes ([1.4])."""
    return criar_repositorio_notificacoes(repo) if repo.usa_postgres else _maestro_em_memoria(repo)[2]


def get_repositorio_vetorial():
    """Repositório vetorial dos materiais do estudante no pgvector.

    A fábrica é buscada no módulo a cada chamada para o `conftest.py` conseguir trocá-la nos testes.
    """
    from app.modules.multimodal import repositorio_materiais

    return repositorio_materiais.criar_repositorio_materiais()


_trava = Lock()
_servico_padrao: ServicoJornada | None = None


def obter_servico() -> ServicoJornada:
    global _servico_padrao
    url = settings.database_url.strip()
    destino = url or str(settings.estudantes_db_path)
    with _trava:
        if _servico_padrao is None or _servico_padrao.repositorio.db_path != destino:
            repositorio = RepositorioJornadaPostgres(url) if url else RepositorioJornadaSQLite(destino)
            _servico_padrao = ServicoJornada(repositorio=repositorio)
        return _servico_padrao


def resolver_servico(app: FastAPI) -> ServicoJornada:
    return app.dependency_overrides.get(obter_servico, obter_servico)()


def servico_da_requisicao(request: Request) -> ServicoJornada:
    servico = getattr(request.state, "servico_jornada", None)
    return servico if servico is not None else resolver_servico(request.app)


def get_repositorio_contas(servico: ServicoJornada = Depends(servico_da_requisicao)) -> RepositorioContas:
    """As duas superfícies HTTP usam as mesmas contas e sessões."""
    return RepositorioContasJornada(servico.repositorio)


def recursos_exclusao(request: Request) -> RecursosExclusao:
    from app.modules.jornada.exclusao import resolver_recursos_exclusao

    return resolver_recursos_exclusao(request.app)


def obter_token(credenciais: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))) -> str:
    token = credenciais.credentials.strip() if credenciais else ""
    if not token:
        raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")
    return token


def obter_estudante(
    request: Request, token: str = Depends(obter_token), servico: ServicoJornada = Depends(servico_da_requisicao),
) -> Iterator[Estudante]:
    sessao = request.state.sessao
    if sessao is None:
        raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")
    estudante = servico.carregar_titular(sessao.conta.estudante_id, token)
    yield estudante
    servico.persistir(estudante)


# ---------------------------------------------------------------- Sessão


def _nao_autenticado(mensagem: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=mensagem, headers={"WWW-Authenticate": "Bearer"})


def get_estudante_id(
    request: Request,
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
        if isinstance(contas, RepositorioContasJornada):
            sessao = request.state.sessao
            dono = sessao.conta.estudante_id if sessao is not None else None
        else:
            dono = contas.estudante_da_sessao(token)
        if dono is None:
            raise _nao_autenticado("Sessão expirada ou inválida. Entre de novo.")
        return dono
    if settings.auth_obrigatoria:
        raise _nao_autenticado("Entre na sua conta para continuar.")
    valor = (estudante_id or x_estudante_id or ESTUDANTE_PADRAO).strip()
    return valor or ESTUDANTE_PADRAO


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


def get_extrator_checkin_audio():
    """Extrator de check-in por áudio (`ExtratorCheckInAudio`)."""
    from app.modules.multimodal.checkin_audio import ExtratorCheckInAudio

    return ExtratorCheckInAudio()


def get_transcritor_mensagem():
    """Transcrição das mensagens faladas do chat: mesmos guardrails do check-in, com prompt próprio."""
    from app.modules.multimodal.checkin_audio import (
        PROMPT_TRANSCRICAO_MENSAGEM,
        ExtratorCheckInAudio,
        TranscritorGemma4Ollama,
    )

    transcritor = None if settings.audio_transcritor == "whisper" else TranscritorGemma4Ollama(
        prompt=PROMPT_TRANSCRICAO_MENSAGEM)
    return ExtratorCheckInAudio(transcritor=transcritor)


def get_cache_paginas() -> CachePaginasPendentes:
    """Cache temporário de páginas de PDF entre `/multimodal/extrair` e `/multimodal/confirmar`."""
    return _CACHE_PAGINAS


def get_gerador_material() -> Callable[[str, str], str] | None:
    """Gerador de respostas sobre os materiais. `None` usa o LLM configurado."""
    return None


def get_corte_tau_material() -> float | None:
    """Corte do porteiro de materiais. `None` usa o valor da configuração."""
    return None
