"""Modelos de domínio do estudante: perfil circadiano, metas, check-ins, histórico, compromissos, agenda e planos.

Contratos Pydantic com `extra="forbid"`. Não conhecem banco nem HTTP; os repositórios convertem de e para linhas.
"""

from __future__ import annotations

from datetime import date, time

from pydantic import Field, model_validator

from app.modules.agentes.contratos import CheckIn, Contrato, Cronotipo, Janela, PropostaGrade

# Escopo OAuth da agenda: somente leitura (ADR-0007 / RNF09)
GOOGLE_CALENDAR_SCOPE_READONLY = "https://www.googleapis.com/auth/calendar.readonly"


def validar_escopo_somente_leitura(escopo: str) -> str:
    """Garante que o escopo OAuth seja estritamente `calendar.readonly` (ADR-0007 / RNF09)."""
    normalizado = escopo.strip()
    partes = [p for p in normalizado.split() if p]
    if partes != [GOOGLE_CALENDAR_SCOPE_READONLY]:
        raise ValueError(
            f"Escopo inválido ({escopo!r}): apenas {GOOGLE_CALENDAR_SCOPE_READONLY!r} é permitido (ADR-0007)."
        )
    return GOOGLE_CALENDAR_SCOPE_READONLY


class HorarioSono(Contrato):
    """Horário habitual de sono diário informado no onboarding (pode cruzar a meia-noite)."""

    inicio: time = time(22, 0)
    fim: time = time(6, 0)


class HorariosRefeicoes(Contrato):
    """Horários habituais de início das refeições (cada refeição padrão dura 60 min)."""

    cafe: time | None = time(7, 0)
    almoco: time = time(12, 0)
    jantar: time = time(19, 0)
    duracao_min: int = Field(default=60, ge=15, le=180)
    incluir_cafe: bool = False


class PerfilEstudante(Contrato):
    """Dados cadastrais e perfil circadiano base do estudante."""

    estudante_id: str = Field(min_length=1)
    nome: str = "Estudante"
    cronotipo: Cronotipo = "matutino"
    sono: HorarioSono = Field(default_factory=HorarioSono)
    refeicoes: HorariosRefeicoes = Field(default_factory=HorariosRefeicoes)
    expediente_inicio: time = time(7, 0)
    expediente_fim: time = time(18, 0)
    agenda_conectada: bool = False


class MetaEstudo(Contrato):
    """Meta acadêmica ou edital vinculado ao estudante."""

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    titulo: str = Field(min_length=1)
    horas_semanais_meta: float = Field(gt=0, le=80)
    prazo_final: date | None = None
    prioridade: int = Field(default=3, ge=1, le=5)
    concluida: bool = False


class RegistroCheckIn(Contrato):
    """Registro histórico de um check-in diário do estudante."""

    estudante_id: str = Field(min_length=1)
    data_referencia: date
    checkin: CheckIn
    indice_capacidade: float = Field(ge=0.0, le=1.0)
    humor: int | None = Field(default=None, ge=1, le=5)
    qualidade_sono: int | None = Field(default=None, ge=1, le=5)
    fadiga: int | None = Field(default=None, ge=1, le=5)


class RegistroHistoricoEstudo(Contrato):
    """Registro de sessão/bloco de estudo concluído pelo estudante."""

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    dia: date
    minutos_estudados: int = Field(ge=0)
    planejado_min: int | None = Field(default=None, gt=0, frozen=True)
    bloco_ocorrencia_id: str | None = None
    tecnica: str = ""
    concluido: bool = True


class CompromissoFixo(Contrato):
    """Compromisso fixo recorrente semanal (ex.: trabalho, aulas, estágio).

    `dias_semana` segue a convenção Python `date.weekday()`: 0 = segunda, ..., 6 = domingo.
    """

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    titulo: str = Field(min_length=1)
    dias_semana: list[int] = Field(min_length=1)
    inicio: time
    fim: time

    @model_validator(mode="after")
    def _validar(self):
        if any(d < 0 or d > 6 for d in self.dias_semana):
            raise ValueError("dias_semana aceita apenas inteiros de 0 (segunda) a 6 (domingo)")
        if self.inicio >= self.fim:
            raise ValueError(f"compromisso {self.id}: inicio ({self.inicio}) precisa ser antes do fim ({self.fim})")
        object.__setattr__(self, "dias_semana", sorted(set(self.dias_semana)))
        return self


def expandir_compromissos_em_janelas(
    compromissos: list[CompromissoFixo],
    dias: list[date],
) -> list[Janela]:
    """Expande compromissos fixos recorrentes em `Janela` ocupadas para os dias informados."""
    janelas: list[Janela] = []
    for dia in dias:
        wd = dia.weekday()
        for comp in compromissos:
            if wd in comp.dias_semana:
                janelas.append(Janela(dia=dia, inicio=comp.inicio, fim=comp.fim))
    return sorted(janelas, key=lambda j: (j.dia, j.inicio, j.fim))


class CredencialAgenda(Contrato):
    """Credencial OAuth somente leitura (`calendar.readonly`) persistida localmente no banco (RNF09)."""

    estudante_id: str = Field(min_length=1)
    access_token: str = Field(min_length=1)
    refresh_token: str | None = None
    escopo: str = GOOGLE_CALENDAR_SCOPE_READONLY
    calendar_id: str = Field(default="primary", min_length=1)
    expira_em: str | None = None

    @model_validator(mode="after")
    def _validar_escopo(self):
        object.__setattr__(self, "escopo", validar_escopo_somente_leitura(self.escopo))
        return self

    def __repr__(self) -> str:
        return (
            f"CredencialAgenda(estudante_id={self.estudante_id!r}, "
            f"calendar_id={self.calendar_id!r}, escopo={self.escopo!r}, access_token='***')"
        )

    def __str__(self) -> str:
        return self.__repr__()


class PlanoConfirmado(Contrato):
    """Plano semanal confirmado pelo estudante e salvo exclusivamente no produto (ADR-0007)."""

    estudante_id: str = Field(min_length=1)
    semana_inicio: date
    proposta: PropostaGrade
    confirmado_em: str
