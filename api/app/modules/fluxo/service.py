"""Regras de negócio das rotas de perfil, check-in e materiais.

Nenhuma consulta SQL direta: toda persistência passa exclusivamente por `RepositorioEstudante`
(`app.modules.agentes.research.banco`) e a montagem do contexto usa `AgenteResearch`.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

from app.modules.agentes.contratos import CheckIn, ContextoEstudante, Material
from app.modules.agentes.research.agente import AgenteResearch
from app.modules.agentes.research.banco import PerfilEstudante, RegistroCheckIn, RepositorioEstudante
from app.modules.agentes.research.circadiano import (
    EscalasCheckIn,
    calcular_indice_capacidade,
    mapear_escalas_para_checkin,
)

from .schemas import (
    CheckInIn,
    CheckInOut,
    EntradaOnboardingIn,
    MaterialCreateIn,
    MaterialUpdateIn,
    PerfilIn,
)


def _segunda_da_semana(referencia: date | None = None) -> date:
    hoje = referencia or date.today()
    return hoje - timedelta(days=hoje.weekday())


def salvar_onboarding(
    repo: RepositorioEstudante,
    estudante_id: str,
    entrada: EntradaOnboardingIn,
) -> ContextoEstudante:
    """Persiste o perfil do onboarding no banco do Research e monta o `ContextoEstudante`."""
    existente = repo.obter_perfil(estudante_id)
    nome = entrada.nome or (existente.nome if existente else "Estudante")
    perfil = PerfilEstudante(
        estudante_id=estudante_id,
        nome=nome,
        cronotipo=entrada.cronotipo,
        sono=entrada.sono,
        refeicoes=entrada.refeicoes.para_banco(),
        expediente_inicio=entrada.expediente_inicio,
        expediente_fim=entrada.expediente_fim,
        agenda_conectada=entrada.agenda_conectada,
    )
    repo.salvar_perfil(perfil)

    semana = entrada.semana_inicio or _segunda_da_semana()
    research = AgenteResearch(repositorio=repo)
    return research.montar_contexto(
        estudante_id=estudante_id,
        semana_inicio=semana,
        persistir=True,
    )


def obter_perfil(repo: RepositorioEstudante, estudante_id: str) -> PerfilEstudante | None:
    return repo.obter_perfil(estudante_id)


def atualizar_perfil(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: PerfilIn,
) -> PerfilEstudante:
    perfil = PerfilEstudante(
        estudante_id=estudante_id,
        nome=dados.nome,
        cronotipo=dados.cronotipo,
        sono=dados.sono,
        refeicoes=dados.refeicoes.para_banco(),
        expediente_inicio=dados.expediente_inicio,
        expediente_fim=dados.expediente_fim,
        agenda_conectada=dados.agenda_conectada,
    )
    return repo.salvar_perfil(perfil)


def registrar_checkin(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: CheckInIn,
) -> CheckInOut:
    """Registra o check-in diário no banco do Research e devolve o contrato + índice de capacidade."""
    qualidade_sono = dados.qualidade_sono if dados.qualidade_sono is not None else dados.sono

    if dados.energia is None:
        assert dados.fadiga is not None
        checkin = mapear_escalas_para_checkin(
            EscalasCheckIn(
                humor=dados.humor or 3,
                estresse=dados.estresse,
                sono=qualidade_sono or 3,
                fadiga=dados.fadiga,
                horas_sono=dados.horas_sono,
            )
        )
    else:
        checkin = CheckIn(
            energia=dados.energia,
            horas_sono=dados.horas_sono,
            estresse=dados.estresse,
        )

    indice = calcular_indice_capacidade(checkin)
    data_ref = dados.data_referencia or date.today()
    registro = RegistroCheckIn(
        estudante_id=estudante_id,
        data_referencia=data_ref,
        checkin=checkin,
        indice_capacidade=indice,
        humor=dados.humor,
        qualidade_sono=qualidade_sono,
        fadiga=dados.fadiga,
    )
    repo.registrar_checkin(registro)

    return CheckInOut(
        energia=checkin.energia,
        horas_sono=checkin.horas_sono,
        estresse=checkin.estresse,
        indice_capacidade=indice,
        humor=dados.humor,
        qualidade_sono=qualidade_sono,
        fadiga=dados.fadiga,
        data_referencia=data_ref,
    )


def obter_ultimo_checkin(repo: RepositorioEstudante, estudante_id: str) -> RegistroCheckIn | None:
    return repo.obter_ultimo_checkin(estudante_id)


def listar_checkins(repo: RepositorioEstudante, estudante_id: str, limite: int = 30) -> list[RegistroCheckIn]:
    return repo.listar_checkins(estudante_id, limite=limite)


def listar_materiais(repo: RepositorioEstudante, estudante_id: str) -> list[Material]:
    return repo.listar_materiais(estudante_id)


def substituir_materiais(
    repo: RepositorioEstudante,
    estudante_id: str,
    materiais: list[Material],
) -> list[Material]:
    return repo.salvar_materiais(estudante_id, materiais, substituir=True)


def criar_material(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: MaterialCreateIn,
) -> Material:
    atuais = repo.listar_materiais(estudante_id)
    novo_id = (dados.id or f"mat-{uuid4().hex[:8]}").strip()
    if any(m.id == novo_id for m in atuais):
        raise ValueError(f"já existe um material com id {novo_id!r}")

    material = Material(
        id=novo_id,
        disciplina=dados.disciplina.strip(),
        titulo=dados.titulo.strip(),
        carga=dados.carga,
        horas_estimadas=dados.horas_estimadas,
        dificuldade=dados.dificuldade,
        prazo=dados.prazo,
    )
    repo.salvar_materiais(estudante_id, [*atuais, material], substituir=True)
    return material


def atualizar_material(
    repo: RepositorioEstudante,
    estudante_id: str,
    material_id: str,
    dados: MaterialUpdateIn,
) -> Material | None:
    atuais = repo.listar_materiais(estudante_id)
    if not any(m.id == material_id for m in atuais):
        return None

    atualizado = Material(
        id=material_id,
        disciplina=dados.disciplina.strip(),
        titulo=dados.titulo.strip(),
        carga=dados.carga,
        horas_estimadas=dados.horas_estimadas,
        dificuldade=dados.dificuldade,
        prazo=dados.prazo,
    )
    nova_lista = [atualizado if m.id == material_id else m for m in atuais]
    repo.salvar_materiais(estudante_id, nova_lista, substituir=True)
    return atualizado


def remover_material(repo: RepositorioEstudante, estudante_id: str, material_id: str) -> bool:
    return repo.remover_material(estudante_id, material_id)
