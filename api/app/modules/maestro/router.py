"""Rotas da sessão da conversa ([1.1]) e das notificações do check-in matinal ([1.4])."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.dependencias import get_estudante_id, get_repositorio_notificacoes, get_repositorio_sessao

from . import service
from .notificacoes import Notificacao, RepositorioNotificacoes
from .sessao import RepositorioSessao, Sessao

router = APIRouter(tags=["maestro"])


@router.get("/maestro/sessoes/atual", response_model=Sessao)
def sessao_atual(estudante_id: str = Depends(get_estudante_id),
                 sessoes: RepositorioSessao = Depends(get_repositorio_sessao)):
    """A conversa mais recente do estudante; abre uma se ainda não houver."""
    return sessoes.mais_recente(estudante_id) or sessoes.criar(estudante_id)


@router.post("/maestro/sessoes", response_model=Sessao, status_code=status.HTTP_201_CREATED)
def nova_sessao(estudante_id: str = Depends(get_estudante_id),
                sessoes: RepositorioSessao = Depends(get_repositorio_sessao)):
    return sessoes.criar(estudante_id)


def _titular(id: str, estudante_id: str = Depends(get_estudante_id)) -> str:
    if id != estudante_id:  # 404, e não 403: não confirma que o outro estudante existe
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Estudante não encontrado.")
    return estudante_id


@router.get("/estudantes/{id}/notificacoes", response_model=list[Notificacao])
def listar_notificacoes(estudante_id: str = Depends(_titular),
                        repo: RepositorioNotificacoes = Depends(get_repositorio_notificacoes)):
    """Pendentes de hoje. Saem da lista quando o estudante dispensa ou faz o check-in."""
    return service.notificacoes_pendentes(repo, estudante_id)


@router.post("/estudantes/{id}/notificacoes/{notificacao_id}/lida", status_code=status.HTTP_204_NO_CONTENT)
def dispensar_notificacao(notificacao_id: str, estudante_id: str = Depends(_titular),
                          repo: RepositorioNotificacoes = Depends(get_repositorio_notificacoes)):
    if not repo.marcar_lida(estudante_id, notificacao_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Notificação não encontrada.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
