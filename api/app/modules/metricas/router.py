"""Camada de apresentação: métricas de produto ([11.4])."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.dependencias import get_estudante_id, get_repositorio_estudante
from app.modules.estudante.modelos import RegistroHistoricoEstudo
from app.modules.estudante.repositorio import RepositorioEstudante

from . import service
from .schemas import EventoIn, ResumoMetricasOut, SessaoConcluidaIn

router = APIRouter(prefix="/metricas", tags=["metricas"])


@router.get("/resumo", response_model=ResumoMetricasOut)
def resumo(estudante_id: str = Depends(get_estudante_id),
           repo: RepositorioEstudante = Depends(get_repositorio_estudante)):
    """Os números de M-01, M-02, M-P01, M-P02 e M-04 do estudante da sessão, para a demo."""
    return service.resumo(repo, estudante_id)


@router.post("/eventos", status_code=status.HTTP_204_NO_CONTENT)
def registrar_evento(dados: EventoIn, estudante_id: str = Depends(get_estudante_id),
                     repo: RepositorioEstudante = Depends(get_repositorio_estudante)):
    """Evento que só a web vê acontecer (ex.: a tela de check-in foi exibida)."""
    service.registrar_evento(repo, estudante_id, dados.nome)


@router.post("/sessoes", response_model=RegistroHistoricoEstudo, status_code=status.HTTP_201_CREATED)
def registrar_sessao(dados: SessaoConcluidaIn, estudante_id: str = Depends(get_estudante_id),
                     repo: RepositorioEstudante = Depends(get_repositorio_estudante)):
    """Marca um bloco do plano como concluído (M-01)."""
    return service.registrar_sessao_concluida(repo, estudante_id, dados)
