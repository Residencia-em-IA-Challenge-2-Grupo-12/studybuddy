"""Contratos HTTP do módulo de fluxo do estudante (perfil, onboarding, check-in e materiais)."""

from __future__ import annotations

from datetime import date, time
from typing import Literal

from pydantic import StrictBool, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.agentes.contratos import (
    CargaCognitiva,
    Cronotipo,
    DiretivaMaestro,
    Material,
    MensagemFinal,
    PropostaGrade,
    ResultadoValidacao,
    Veredito,
)
from app.modules.estudante.modelos import GOOGLE_CALENDAR_SCOPE_READONLY, validar_escopo_somente_leitura
from app.modules.estudante.modelos import HorarioSono, HorariosRefeicoes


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


def _durante_o_sono(hora: time, sono: HorarioSono) -> bool:
    if sono.inicio < sono.fim:
        return sono.inicio <= hora < sono.fim
    return hora >= sono.inicio or hora < sono.fim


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
        refeicoes = [("almoço", self.refeicoes.almoco), ("jantar", self.refeicoes.jantar)]
        if self.refeicoes.incluir_cafe and self.refeicoes.cafe is not None:
            refeicoes.append(("café", self.refeicoes.cafe))
        for nome, hora in refeicoes:
            if _durante_o_sono(hora, self.sono):
                raise ValueError(f"o horário do {nome} cai dentro do horário de sono")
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


_MAPA_DIAS_SEMANA: dict[str, int] = {
    "0": 0, "seg": 0, "segunda": 0, "segunda-feira": 0,
    "1": 1, "ter": 1, "terca": 1, "terça": 1, "terca-feira": 1, "terça-feira": 1,
    "2": 2, "qua": 2, "quarta": 2, "quarta-feira": 2,
    "3": 3, "qui": 3, "quinta": 3, "quinta-feira": 3,
    "4": 4, "sex": 4, "sexta": 4, "sexta-feira": 4,
    "5": 5, "sab": 5, "sáb": 5, "sabado": 5, "sábado": 5,
    "6": 6, "dom": 6, "domingo": 6,
}


def _normalizar_dias_semana(valor: list[int | str]) -> list[int]:
    if not isinstance(valor, list) or not valor:
        raise ValueError("informe ao menos um dia da semana (0..6 ou seg..dom)")
    convertidos: list[int] = []
    for item in valor:
        if isinstance(item, bool):
            raise ValueError(f"dia da semana inválido: {item!r}")
        if isinstance(item, int):
            if not 0 <= item <= 6:
                raise ValueError(f"dia da semana fora de 0..6: {item}")
            convertidos.append(item)
        elif isinstance(item, str):
            chave = item.strip().lower()
            if chave not in _MAPA_DIAS_SEMANA:
                raise ValueError(f"dia da semana inválido: {item!r}")
            convertidos.append(_MAPA_DIAS_SEMANA[chave])
        else:
            raise ValueError(f"dia da semana inválido: {item!r}")
    return sorted(set(convertidos))


class CompromissoCreateIn(BaseModel):
    """Criação de compromisso fixo recorrente (`POST /fluxo/compromissos`)."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, min_length=1, max_length=120)
    titulo: str = Field(min_length=1, max_length=160)
    dias_semana: list[int] = Field(min_length=1)
    inicio: time
    fim: time

    @field_validator("dias_semana", mode="before")
    @classmethod
    def _parse_dias(cls, valor):
        return _normalizar_dias_semana(valor)

    @model_validator(mode="after")
    def _ordem(self):
        if self.inicio >= self.fim:
            raise ValueError("inicio deve ser anterior a fim")
        return self


class CompromissoUpdateIn(BaseModel):
    """Atualização de compromisso fixo recorrente (`PUT /fluxo/compromissos/{compromisso_id}`)."""

    model_config = ConfigDict(extra="forbid")

    titulo: str = Field(min_length=1, max_length=160)
    dias_semana: list[int] = Field(min_length=1)
    inicio: time
    fim: time

    @field_validator("dias_semana", mode="before")
    @classmethod
    def _parse_dias(cls, valor):
        return _normalizar_dias_semana(valor)

    @model_validator(mode="after")
    def _ordem(self):
        if self.inicio >= self.fim:
            raise ValueError("inicio deve ser anterior a fim")
        return self


class PrazoItemOut(BaseModel):
    """Item de prazo próximo (material com prazo ou meta de estudo ativa)."""

    id: str
    origem: Literal["material", "meta"]
    titulo: str
    disciplina: str | None = None
    prazo: date
    dias_restantes: int = Field(ge=0)
    dificuldade: int | None = None
    carga: CargaCognitiva | None = None
    horas_estimadas: float | None = None


class AgendaOAuthUrlOut(BaseModel):
    """URL de consentimento OAuth 2.0 restrita ao escopo `calendar.readonly` (ADR-0007)."""

    url: str | None = None
    escopo: str = GOOGLE_CALENDAR_SCOPE_READONLY
    configurado: bool


class AgendaStatusOut(BaseModel):
    """Status público da conexão com o Google Calendar — nunca expõe tokens (RNF09)."""

    conectada: bool
    modo: Literal["somente_leitura"] = "somente_leitura"
    escopo: str = GOOGLE_CALENDAR_SCOPE_READONLY
    calendar_id: str = "primary"
    origem: Literal["banco", "env", "nenhuma"] = "nenhuma"


class AgendaEscritaStatusOut(BaseModel):
    """Status público da conexão de escrita com agenda externa (Google Calendar ou CalendarPit)."""

    escrita_conectada: bool = False
    provedor_escrita: Literal["nenhum", "google_calendar", "calendarpit"] = "nenhum"
    calendarpit_disponivel: bool = False
    calendar_id: str = ""


class AgendaConectarIn(BaseModel):
    """Armazena credencial OAuth somente leitura no banco local do estudante (`POST /fluxo/agenda/conectar`)."""

    model_config = ConfigDict(extra="forbid")

    access_token: str = Field(min_length=1)
    refresh_token: str | None = None
    escopo: str = GOOGLE_CALENDAR_SCOPE_READONLY
    calendar_id: str = Field(default="primary", min_length=1, max_length=200)
    expira_em: str | None = None

    @field_validator("escopo")
    @classmethod
    def _somente_leitura(cls, valor: str) -> str:
        return validar_escopo_somente_leitura(valor)


class ConfirmarPlanoIn(BaseModel):
    """Confirmação de plano semanal (`POST /fluxo/confirmar`) com sincronização opcional da agenda."""

    model_config = ConfigDict(extra="forbid")

    proposta: PropostaGrade | None = None
    semana_inicio: date | None = None
    sincronizar_agenda: StrictBool = False
    aprovacao_humana_explicita: StrictBool = False
    client_request_id: str | None = Field(default=None, min_length=1, max_length=128)
    previa_agenda_id: str | None = Field(default=None, min_length=1, max_length=128)
    digest_agenda: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def exigir_chave_sincronizacao(self) -> "ConfirmarPlanoIn":
        if self.sincronizar_agenda and self.client_request_id is None:
            raise ValueError("client_request_id é obrigatório para sincronizar a agenda.")
        return self


class ConfirmarPlanoOut(BaseModel):
    """Retorno da confirmação do plano com escrita opcional via WriteGate (ADR-0008)."""

    confirmado: bool = True
    destino: Literal["produto", "produto_e_agenda"] = "produto"
    escrito_no_google_calendar: bool = False
    semana_inicio: date
    blocos_salvos: int = Field(ge=0)
    confirmado_em: str
    sincronizacao_status: Literal["nao_solicitada", "sincronizado", "conflito_versao", "falha_parcial", "erro"] = "nao_solicitada"
    sincronizacao_provedor: Literal["nenhum", "google_calendar", "calendarpit"] = "nenhum"
    sincronizacao_claim_id: str | None = None
    sincronizacao_etag_verificado: bool = False
    sincronizacao_mensagem: str | None = None
    acoes_aprovadas: int = 0


# ---------------------------------------------------------------- Plano pelo Maestro ([8.6]) e recálculo ([8.7])
class EventoRastroOut(BaseModel):
    agente: str
    acao: str
    detalhe: str = ""
    segundos: float = 0.0


class PlanoIn(BaseModel):
    """Pedido de plano (`POST /fluxo/plano`). O texto livre, se houver, passa pelos guardrails."""

    model_config = ConfigDict(extra="forbid")

    pedido: str = Field(default="", max_length=2000)
    semana_inicio: date | None = None


class PlanoOut(BaseModel):
    """Plano montado pelo Maestro. Bloqueado pelos guardrails: só `veredito` e `resposta_bloqueio`."""

    veredito: Veredito
    resposta_bloqueio: str | None = None
    aprovado: bool = False
    diretiva: DiretivaMaestro | None = None
    proposta: PropostaGrade | None = None
    validacao: ResultadoValidacao | None = None
    mensagem: MensagemFinal | None = None
    iteracoes: int = 0
    rastro: list[EventoRastroOut] = []
    previa_agenda_id: str | None = None
    digest_agenda: str | None = None


class RecalcularIn(BaseModel):
    """Recálculo (`POST /fluxo/plano/recalcular`) a partir do último check-in ou de sessões não cumpridas."""

    model_config = ConfigDict(extra="forbid")

    motivo: Literal["checkin", "sessoes_nao_cumpridas"] = "checkin"
    sessoes_nao_cumpridas: list[str] = Field(default_factory=list, max_length=200)
    semana_inicio: date | None = None


class RecalculoOut(BaseModel):
    """Proposta de novo plano. Nada é gravado: aceitar é `POST /fluxo/confirmar` com a proposta; recusar
    é não fazer nada, e o plano confirmado continua o mesmo."""

    plano: PlanoOut
    mudancas: list[str]
    plano_atual: PropostaGrade | None = None
    mudou: bool = True  # False: a proposta tem os mesmos blocos do plano confirmado
    gravado: Literal[False] = False


# ---------------------------------------------------------------- Histórico de sessões, metas e bem-estar ([19.1])
class SessaoConcluirIn(BaseModel):
    """Registro de conclusão de sessão de estudo (`POST /fluxo/sessoes/concluir`)."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, min_length=1, max_length=120)
    material_id: str = Field(min_length=1, max_length=120)
    dia: date | None = None
    minutos_estudados: int = Field(ge=0, le=1440)
    planejado_min: int | None = Field(default=None, gt=0, le=1440)
    bloco_ocorrencia_id: str | None = Field(default=None, min_length=1, max_length=160)
    tecnica: str = Field(default="", max_length=120)
    concluido: bool = True


class MetaCreateIn(BaseModel):
    """Criação de meta semanal (`POST /fluxo/metas`)."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, min_length=1, max_length=120)
    titulo: str = Field(min_length=1, max_length=200)
    horas_semanais_meta: float = Field(gt=0, le=80)
    prazo_final: date | None = None
    prioridade: int = Field(default=3, ge=1, le=5)
    concluida: bool = False


class MetaUpdateIn(BaseModel):
    """Atualização de meta semanal (`PUT /fluxo/metas/{meta_id}`)."""

    model_config = ConfigDict(extra="forbid")

    titulo: str = Field(min_length=1, max_length=200)
    horas_semanais_meta: float = Field(gt=0, le=80)
    prazo_final: date | None = None
    prioridade: int = Field(default=3, ge=1, le=5)
    concluida: bool = False


class DiaBemEstarOut(BaseModel):
    """Ponto diário da série semanal de bem-estar (`seg` a `dom`). Valores nulos em dias sem check-in."""

    dia: date
    dia_semana: Literal["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
    horas_sono: float | None = None
    energia: int | None = None
    estresse: int | None = None
    humor: int | None = None
    qualidade_sono: int | None = None
    fadiga: int | None = None
    indice_capacidade: float | None = None
    sessoes_concluidas: int = Field(default=0, ge=0)
    minutos_estudados: int = Field(default=0, ge=0)


class LeituraBemEstarOut(BaseModel):
    """Leitura semanal determinística — nunca inventa dados quando não há histórico."""

    resumo: str
    funcionou: list[str] = Field(default_factory=list)
    pesou: list[str] = Field(default_factory=list)
    ajustar: list[str] = Field(default_factory=list)


class ResumoBemEstarOut(BaseModel):
    """Resumo semanal de bem-estar (`GET /fluxo/bem-estar/resumo`)."""

    semana_inicio: date
    semana_fim: date
    sono_medio_h: float | None = None
    delta_sono_medio_h: float | None = None
    noites_abaixo_meta: int = Field(default=0, ge=0)
    delta_noites_abaixo_meta: int | None = None
    meta_sono_h: float = Field(gt=0, le=24)
    energia_media: float | None = None
    delta_energia_media: float | None = None
    estresse_medio: float | None = None
    delta_estresse_medio: float | None = None
    sessoes_concluidas: int = Field(default=0, ge=0)
    delta_sessoes_concluidas: int | None = None
    sessoes_planejadas: int = Field(default=0, ge=0)
    total_checkins: int = Field(default=0, ge=0, le=7)
    dias: list[DiaBemEstarOut]
    leitura: LeituraBemEstarOut
