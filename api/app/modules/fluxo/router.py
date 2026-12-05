"""Camada de apresentação: rotas HTTP de perfil/onboarding, check-in e CRUD de materiais."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.core.config import settings
from app.modules.agentes.contratos import ContextoEstudante, Material
from app.modules.agentes.research.banco import (
    CompromissoFixo,
    PerfilEstudante,
    RegistroCheckIn,
    RepositorioEstudante,
)

from . import service
from .schemas import (
    CheckInIn,
    CheckInOut,
    CompromissoCreateIn,
    CompromissoUpdateIn,
    EntradaOnboardingIn,
    MateriaisLoteIn,
    MaterialCreateIn,
    MaterialUpdateIn,
    PerfilIn,
    PrazoItemOut,
)

ESTUDANTE_PADRAO = "estudante_padrao"

router = APIRouter(prefix="/fluxo", tags=["fluxo"])


def get_repositorio() -> RepositorioEstudante:
    """Dependência injetável do repositório SQLite do Research (sobrescrevível nos testes)."""
    return RepositorioEstudante(settings.estudantes_db_path)


def get_estudante_id(
    estudante_id: str | None = Query(default=None, min_length=1, max_length=120),
    x_estudante_id: str | None = Header(default=None, alias="X-Estudante-Id"),
) -> str:
    """Resolve o estudante alvo via query param, header `X-Estudante-Id` ou padrão único local."""
    valor = (estudante_id or x_estudante_id or ESTUDANTE_PADRAO).strip()
    return valor or ESTUDANTE_PADRAO


# ---------------------------------------------------------------- Perfil e Onboarding
@router.post("/contexto", response_model=ContextoEstudante)
def criar_contexto_onboarding(
    dados: EntradaOnboardingIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Salva o perfil circadiano do onboarding e devolve o `ContextoEstudante` completo."""
    return service.salvar_onboarding(repo, estudante_id, dados)


@router.get("/perfil", response_model=PerfilEstudante)
def obter_perfil(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Consulta o perfil circadiano salvo (cronotipo, janela de sono e refeições)."""
    perfil = service.obter_perfil(repo, estudante_id)
    if perfil is None:
        raise HTTPException(status_code=404, detail=f"Perfil não encontrado para {estudante_id!r}.")
    return perfil


@router.put("/perfil", response_model=PerfilEstudante)
def salvar_perfil(
    dados: PerfilIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Cria ou atualiza o perfil circadiano do estudante (cronotipo, sono e refeições)."""
    return service.atualizar_perfil(repo, estudante_id, dados)


# ---------------------------------------------------------------- Check-in diário
@router.post("/checkin", response_model=CheckInOut)
def registrar_checkin(
    dados: CheckInIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Registra o check-in diário (energia/fadiga, sono, estresse e humor) e devolve o índice de capacidade."""
    return service.registrar_checkin(repo, estudante_id, dados)


@router.get("/checkin/ultimo", response_model=RegistroCheckIn)
def obter_ultimo_checkin(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Devolve o check-in mais recente do estudante."""
    ultimo = service.obter_ultimo_checkin(repo, estudante_id)
    if ultimo is None:
        raise HTTPException(status_code=404, detail=f"Nenhum check-in registrado para {estudante_id!r}.")
    return ultimo


@router.get("/checkins", response_model=list[RegistroCheckIn])
def listar_checkins(
    limite: int = Query(default=30, ge=1, le=365),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Lista o histórico de check-ins do estudante, do mais recente para o mais antigo."""
    return service.listar_checkins(repo, estudante_id, limite=limite)


# ---------------------------------------------------------------- CRUD de Materiais
@router.get("/materiais", response_model=list[Material])
def listar_materiais(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Lista os materiais cadastrados do estudante."""
    return service.listar_materiais(repo, estudante_id)


@router.post("/materiais", response_model=list[Material])
def salvar_materiais_lote(
    dados: MateriaisLoteIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Sincroniza a lista completa de materiais enviada pela tela `/materiais`."""
    return service.substituir_materiais(repo, estudante_id, dados.materiais)


@router.post("/materiais/itens", response_model=Material, status_code=status.HTTP_201_CREATED)
def criar_material(
    dados: MaterialCreateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Cria um novo material no acervo do estudante."""
    try:
        return service.criar_material(repo, estudante_id, dados)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/materiais/{material_id}", response_model=Material)
def atualizar_material(
    material_id: str,
    dados: MaterialUpdateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Atualiza disciplina, título, carga, horas estimadas, dificuldade e prazo de um material."""
    atualizado = service.atualizar_material(repo, estudante_id, material_id, dados)
    if atualizado is None:
        raise HTTPException(status_code=404, detail=f"Material {material_id!r} não encontrado.")
    return atualizado


@router.delete("/materiais/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_material(
    material_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Remove um material do acervo do estudante."""
    if not service.remover_material(repo, estudante_id, material_id):
        raise HTTPException(status_code=404, detail=f"Material {material_id!r} não encontrado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- CRUD de Compromissos Fixos Recorrentes
@router.get("/compromissos", response_model=list[CompromissoFixo])
def listar_compromissos(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Lista os compromissos fixos recorrentes cadastrados do estudante."""
    return service.listar_compromissos(repo, estudante_id)


@router.post("/compromissos", response_model=CompromissoFixo, status_code=status.HTTP_201_CREATED)
def criar_compromisso(
    dados: CompromissoCreateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Cadastra um compromisso fixo recorrente (dias da semana, hora de início e término)."""
    try:
        return service.criar_compromisso(repo, estudante_id, dados)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/compromissos/{compromisso_id}", response_model=CompromissoFixo)
def atualizar_compromisso(
    compromisso_id: str,
    dados: CompromissoUpdateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Atualiza um compromisso fixo recorrente existente."""
    atualizado = service.atualizar_compromisso(repo, estudante_id, compromisso_id, dados)
    if atualizado is None:
        raise HTTPException(status_code=404, detail=f"Compromisso {compromisso_id!r} não encontrado.")
    return atualizado


@router.delete("/compromissos/{compromisso_id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_compromisso(
    compromisso_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Remove um compromisso fixo recorrente."""
    if not service.remover_compromisso(repo, estudante_id, compromisso_id):
        raise HTTPException(status_code=404, detail=f"Compromisso {compromisso_id!r} não encontrado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Prazos (do dia e próximos 7 dias)
@router.get("/prazos/hoje", response_model=list[PrazoItemOut])
def prazos_do_dia(
    data_referencia: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Lista provas, entregas e metas com prazo exatamente no dia de referência."""
    return service.listar_prazos(repo, estudante_id, dias=0, data_referencia=data_referencia)


@router.get("/prazos/proximos", response_model=list[PrazoItemOut])
def prazos_proximos(
    dias: int = Query(default=7, ge=0, le=90),
    data_referencia: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio),
):
    """Lista prazos dos próximos N dias (padrão: 7), ordenados da data mais próxima para a mais distante."""
    return service.listar_prazos(repo, estudante_id, dias=dias, data_referencia=data_referencia)
