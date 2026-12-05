"""Contratos HTTP do módulo de fluxo do estudante (perfil, onboarding, check-in e materiais)."""

from __future__ import annotations

from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.agentes.contratos import CargaCognitiva, Cronotipo, Material
from app.modules.agentes.research.banco import HorarioSono, HorariosRefeicoes


class RefeicoesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cafe: time | None = time(7, 0)
    almoco: time = time(12, 0)
    jantar: time = time(19, 0)
    duracao_min: int = Field(default=60, ge=15, le=180)
    incluir_cafe: bool = False

    def para_banco(self) -> HorariosRefeicoes:
        return HorariosRefeicoes(
            cafe=self.cafe,
            almoco=self.almoco,
            jantar=self.jantar,
            duracao_min=self.duracao_min,
            incluir_cafe=self.incluir_cafe,
        )


class EntradaOnboardingIn(BaseModel):
    """Entrada da tela de onboarding (`POST /fluxo/contexto`)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    cronotipo: Cronotipo
    sono: HorarioSono
    refeicoes: RefeicoesIn = Field(default_factory=RefeicoesIn)
    agenda_conectada: bool = Field(default=False, alias="agendaConectada")
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    semana_inicio: date | None = None
    expediente_inicio: time = time(7, 0)
    expediente_fim: time = time(18, 0)

    @model_validator(mode="after")
    def _validar_horarios(self):
        if self.sono.inicio == self.sono.fim:
            raise ValueError("sono.inicio e sono.fim não podem ser iguais")
        if self.expediente_inicio >= self.expediente_fim:
            raise ValueError("expediente_inicio deve ser anterior a expediente_fim")
        return self


class PerfilIn(BaseModel):
    """Entrada para criação/atualização direta de perfil (`PUT /fluxo/perfil`)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    nome: str = Field(default="Estudante", min_length=1, max_length=120)
    cronotipo: Cronotipo = "matutino"
    sono: HorarioSono = Field(default_factory=HorarioSono)
    refeicoes: RefeicoesIn = Field(default_factory=RefeicoesIn)
    expediente_inicio: time = time(7, 0)
    expediente_fim: time = time(18, 0)
    agenda_conectada: bool = Field(default=False, alias="agendaConectada")

    @model_validator(mode="after")
    def _validar_horarios(self):
        if self.sono.inicio == self.sono.fim:
            raise ValueError("sono.inicio e sono.fim não podem ser iguais")
        if self.expediente_inicio >= self.expediente_fim:
            raise ValueError("expediente_inicio deve ser anterior a expediente_fim")
        return self


class CheckInIn(BaseModel):
    """Entrada do check-in diário (`POST /fluxo/checkin`).

    Aceita o contrato base (`energia`, `horas_sono`, `estresse`) com escalas opcionais (`humor`,
    `qualidade_sono`, `fadiga`) ou apenas as 4 escalas da UI (`humor`, `estresse`, `sono`/`qualidade_sono`,
    `fadiga` + `horas_sono`), derivando `energia = 6 - fadiga` pelo módulo circadiano.
    """

    model_config = ConfigDict(extra="forbid")

    energia: int | None = Field(default=None, ge=1, le=5)
    horas_sono: float = Field(ge=0.0, le=24.0)
    estresse: int = Field(ge=1, le=5)
    humor: int | None = Field(default=None, ge=1, le=5)
    qualidade_sono: int | None = Field(default=None, ge=1, le=5)
    sono: int | None = Field(default=None, ge=1, le=5)
    fadiga: int | None = Field(default=None, ge=1, le=5)
    data_referencia: date | None = None

    @model_validator(mode="after")
    def _validar_energia_ou_fadiga(self):
        if self.energia is None and self.fadiga is None:
            raise ValueError("informe 'energia' (1..5) ou 'fadiga' (1..5)")
        return self


class CheckInOut(BaseModel):
    """Resposta do check-in (compatível com o contrato `CheckIn` esperado pelo frontend)."""

    energia: int = Field(ge=1, le=5)
    horas_sono: float = Field(ge=0.0, le=24.0)
    estresse: int = Field(ge=1, le=5)
    indice_capacidade: float = Field(ge=0.0, le=1.0)
    humor: int | None = Field(default=None, ge=1, le=5)
    qualidade_sono: int | None = Field(default=None, ge=1, le=5)
    fadiga: int | None = Field(default=None, ge=1, le=5)
    data_referencia: date


class MateriaisLoteIn(BaseModel):
    """Sincronização da lista de materiais enviada pela tela `/materiais` (`POST /fluxo/materiais`)."""

    model_config = ConfigDict(extra="forbid")

    materiais: list[Material]

    @model_validator(mode="after")
    def _ids_unicos(self):
        ids = [m.id for m in self.materiais]
        if len(ids) != len(set(ids)):
            raise ValueError("há materiais com 'id' duplicado na lista")
        return self


class MaterialCreateIn(BaseModel):
    """Criação individual de material (`POST /fluxo/materiais/itens`)."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, min_length=1, max_length=120)
    disciplina: str = Field(min_length=1, max_length=120)
    titulo: str = Field(min_length=1, max_length=200)
    carga: CargaCognitiva
    horas_estimadas: float = Field(gt=0, le=200)
    dificuldade: int = Field(ge=1, le=5)
    prazo: date | None = None


class MaterialUpdateIn(BaseModel):
    """Atualização individual de material (`PUT /fluxo/materiais/{material_id}`)."""

    model_config = ConfigDict(extra="forbid")

    disciplina: str = Field(min_length=1, max_length=120)
    titulo: str = Field(min_length=1, max_length=200)
    carga: CargaCognitiva
    horas_estimadas: float = Field(gt=0, le=200)
    dificuldade: int = Field(ge=1, le=5)
    prazo: date | None = None
