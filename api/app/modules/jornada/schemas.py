"""Contratos HTTP da jornada, separados dos contratos internos das skills."""

import re
from datetime import date, datetime, time
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import UploadFile
from pydantic import (
    AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, JsonValue,
    StrictBool, StringConstraints, model_validator,
)

from app.modules.agentes.contratos import (
    BlocoEstudo, Cronotipo, DocumentoEnviado, JanelaExtraida, MaterialExtraido,
    MensagemFinal, ResultadoValidacao, Veredito,
)

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Identificador = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")]
Senha = Annotated[str, StringConstraints(min_length=8, max_length=128)]
Escala = Annotated[int, Field(strict=True, ge=1, le=5)]
HorasSono = Annotated[float, Field(strict=True, ge=0, le=24)]
Minutos = Annotated[int, Field(strict=True, ge=0)]
Nota = Annotated[str, Field(max_length=4000)]
ProvedorAgenda = Literal["nenhum", "calendarpit", "google_calendar"]
DuracaoBloco = Literal[15, 30, 45, 60, 75, 90, 105, 120]
AcaoMentor = Literal["mensagem", "responder_entrada", "pedir_tatica", "recalcular"]


def _data_iso(valor: object) -> object:
    if type(valor) is date or isinstance(valor, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
        return valor
    raise ValueError("Use uma data no formato AAAA-MM-DD.")


def _hora_local(valor: object) -> object:
    if isinstance(valor, time) and valor.tzinfo is None and not (valor.second or valor.microsecond):
        return valor
    if isinstance(valor, str) and re.fullmatch(r"\d{2}:\d{2}(?::00)?", valor):
        return valor
    raise ValueError("Use um horário local no formato HH:MM.")


def _inteiro(valor: object) -> object:
    if type(valor) is not int:
        raise ValueError("Informe um número inteiro.")
    return valor


def _booleano(valor: object) -> object:
    if type(valor) is not bool:
        raise ValueError("Informe true ou false.")
    return valor


def _inicio_semana(valor: date) -> date:
    if valor == date.min or valor.toordinal() > date.max.toordinal() - 6:
        raise ValueError("A semana precisa conter sete datas válidas.")
    return valor


DataISO = Annotated[date, BeforeValidator(_data_iso)]
InicioSemana = Annotated[DataISO, AfterValidator(_inicio_semana)]
HoraLocal = Annotated[time, BeforeValidator(_hora_local)]
Aprovacao = Annotated[Literal[True], BeforeValidator(_booleano)]


class DTO(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, json_schema_serialization_defaults_required=True)


class ErroDetalhe(DTO):
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    codigo: str
    mensagem: str
    request_id: str
    campo: str | None = None
    detalhes: JsonValue = None


class ErroAPI(DTO):
    erro: ErroDetalhe


class ConsentimentoLGPDIn(DTO):
    versao_termo: Texto
    aceito: Aprovacao


class CadastroIn(DTO):
    nome: Texto
    email: Email
    senha: Senha
    consentimento_lgpd: ConsentimentoLGPDIn


class LoginIn(DTO):
    email: Email
    senha: Annotated[str, Field(min_length=1, max_length=128)]


class SessaoOut(DTO):
    token: str = Field(repr=False)
    tipo: Literal["Bearer"] = "Bearer"
    estudante_id: str
    consentimento_lgpd_pendente: bool = False


class GoogleIniciarOut(DTO):
    url_autorizacao: str


class GoogleCodigoOut(DTO):
    codigo: Annotated[str, Field(min_length=1, max_length=128, repr=False)]


class ConectarCalendarPitIn(DTO):
    estudante_sintetico: Identificador | None = None
    client_id: Identificador | None = None
    client_secret: Annotated[str, Field(min_length=1, max_length=512)] | None = Field(default=None, repr=False)
    redirect_uri: Annotated[str, Field(min_length=1, max_length=512)] | None = None


class ConexaoAgendaOut(DTO):
    provedor_agenda: ProvedorAgenda


class CadastroOut(DTO):
    estudante_id: str


class HorarioSono(DTO):
    inicio: HoraLocal
    fim: HoraLocal

    @model_validator(mode="after")
    def horarios_distintos(self):
        if self.inicio == self.fim:
            raise ValueError("Informe horários distintos para dormir e acordar.")
        return self


class HorariosRefeicoes(DTO):
    cafe: HoraLocal
    almoco: HoraLocal
    jantar: HoraLocal


def _fuso_valido(valor: str) -> str:
    try:
        ZoneInfo(valor)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Informe um fuso horário IANA válido.") from exc
    return valor


class PerfilIn(DTO):
    cronotipo: Cronotipo
    sono: HorarioSono
    refeicoes: HorariosRefeicoes
    fuso_horario: Annotated[Texto, AfterValidator(_fuso_valido)] = "America/Sao_Paulo"


class PendenciaProntidao(DTO):
    codigo: str
    mensagem: str
    escopo: Literal["conta", "semana", "dia"]
    destino: Literal["rota", "cartao"]


class PerfilProntidaoOut(DTO):
    estudante_id: str
    nome: str
    email: str
    perfil: PerfilIn | None
    cronotipo: Cronotipo | None
    sono: HorarioSono | None
    refeicoes: HorariosRefeicoes | None
    pendencias: list[PendenciaProntidao]
    consentimento_llm: bool
    agenda_conectada: bool
    provedor_agenda: ProvedorAgenda
    consentimento_lgpd_pendente: bool = False


class ConsentimentoLLMIn(DTO):
    consentido: StrictBool
    versao_termo: Texto


class ConsentimentoLLMOut(ConsentimentoLLMIn):
    registrado_em: datetime


class JanelaHTTP(DTO):
    dia: DataISO
    inicio: HoraLocal
    fim: HoraLocal

    @model_validator(mode="after")
    def ordem(self):
        if self.inicio >= self.fim:
            raise ValueError("O início da janela deve ser anterior ao fim.")
        return self


class CompromissosIn(DTO):
    compromissos: Annotated[list[JanelaHTTP], Field(max_length=1000)]
    sem_compromissos_fixos: StrictBool

    @model_validator(mode="after")
    def coerencia(self):
        if bool(self.compromissos) == self.sem_compromissos_fixos:
            raise ValueError("Informe os compromissos ou declare que não há compromissos fixos.")
        return self


class CompromissosOut(DTO):
    compromissos: list[JanelaHTTP]
    sem_compromissos_fixos: bool


class MaterialIn(DTO):
    disciplina: Texto
    titulo: Texto
    carga: Literal["alta", "baixa"]
    horas_estimadas: Annotated[float, Field(strict=True, gt=0, le=10000)]
    dificuldade: Escala
    prazo: DataISO | None = None


class MaterialOut(MaterialIn):
    id: Identificador


class MaterialCriacaoIn(MaterialIn):
    id: Identificador | None = None


class ExtracaoFormulario(DTO):
    arquivo: UploadFile
    pedido: Nota | None = None


class ExtracaoOut(DTO):
    extracao_id: Identificador
    documento: DocumentoEnviado
    materiais: list[MaterialExtraido]
    janelas: list[JanelaExtraida]
    avisos: list[str]
    requer_confirmacao: Aprovacao = True


class JanelaRevisadaIn(DTO):
    indice: Minutos
    janela: JanelaHTTP
    tipo: Literal["ocupado", "prazo"]
    descricao: Annotated[str, Field(max_length=300)] = ""


class ConfirmarExtracaoIn(DTO):
    extracao_id: Identificador
    materiais: Annotated[list[MaterialOut], Field(max_length=200)]
    janelas: Annotated[list[JanelaRevisadaIn], Field(max_length=200)]
    aprovado: Aprovacao


class ExtracaoConfirmadaOut(DTO):
    materiais: list[MaterialOut]
    janelas: list[JanelaExtraida]


class CheckinDiarioIn(DTO):
    humor: Escala | None = None
    estresse: Escala | None = None
    qualidade_sono: Escala | None = None
    fadiga: Escala | None = None
    horas_sono: HorasSono | None = None
    energia: Escala | None = None
    nota_opcional: Nota | None = None
    pulado: StrictBool = False

    @model_validator(mode="after")
    def escalas_completas(self):
        if not self.pulado and None in (self.humor, self.estresse, self.qualidade_sono, self.fadiga):
            raise ValueError("Informe as quatro escalas ou marque o check-in como pulado.")
        return self


class SinaisCheckin(DTO):
    energia_baixa: bool
    estresse_alto: bool
    sono_insuficiente: bool
    humor_baixo: bool
    qualidade_sono_baixa: bool
    fadiga_alta: bool


class CheckinDiarioOut(CheckinDiarioIn):
    checkin_id: Identificador
    data: date
    sinais: SinaisCheckin
    chamadas_llm: Literal[0] = 0


class CheckinSessaoIn(DTO):
    status: Literal["concluido", "parcial", "pulado"]
    minutos_reais: Minutos | None = None
    concentracao: Escala | None = None
    qualidade_sessao: Escala | None = None
    nota_opcional: Nota | None = None


class CheckinSessaoOut(CheckinSessaoIn):
    bloco_ocorrencia_id: Identificador
    data: date
    planejado_min: int
    chamadas_llm: Literal[0] = 0


class CheckinsOut(DTO):
    diarios: list[CheckinDiarioOut]
    sessoes: list[CheckinSessaoOut]


class CriarPreviaIn(DTO):
    semana_inicio: InicioSemana
    meta_horas_semana: Annotated[float, Field(strict=True, gt=0, le=168)] | None = None
    excecoes_semana: Annotated[list[JanelaHTTP], Field(max_length=200)] = Field(default_factory=list)
    duracao_bloco_min: Annotated[DuracaoBloco, BeforeValidator(_inteiro)] = 60
    motivo_duracao: Texto | None = None
    plano_base_id: Identificador | None = None
    revisao_base: Annotated[int, Field(strict=True, ge=1)] | None = None
    checkin_id: Identificador | None = None

    @model_validator(mode="after")
    def referencias(self):
        if (self.plano_base_id is None) != (self.revisao_base is None):
            raise ValueError("Informe o plano-base e a revisão juntos.")
        if any(not 0 <= (j.dia - self.semana_inicio).days < 7 for j in self.excecoes_semana):
            raise ValueError("As exceções devem estar dentro da semana da prévia.")
        return self


class BlocoPlano(BlocoEstudo):
    bloco_ocorrencia_id: Identificador
    alinhamento: Literal["preferido", "aceitavel", "fallback_vale"]
    motivo_escolha: str


class PropostaPlano(DTO):
    estudante_id: str
    semana_inicio: date
    modo: Literal["normal", "reducao_danos"]
    blocos: list[BlocoPlano]
    fora_da_grade: list[str]
    iteracao: int
    deficit_min: dict[str, int]


class AvisoValidacao(DTO):
    codigo: str
    mensagem: str


class ValidacaoPlano(ResultadoValidacao):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    avisos: list[AvisoValidacao]


class PreviaPlanoOut(DTO):
    previa_id: Identificador
    revisao_entrada: int
    digest_agenda: str
    proposta: PropostaPlano
    validacao: ValidacaoPlano
    mensagem: MensagemFinal
    requer_aprovacao_humana: Aprovacao = True


class ConfirmarPlanoIn(DTO):
    client_request_id: Identificador
    revisao_entrada: Minutos
    digest_agenda: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    aprovacao_humana_explicita: Aprovacao
    sincronizar_agenda: StrictBool = False
    secao: Literal["semana_atual", "proxima_semana"] = "semana_atual"


class AcaoEscrita(DTO):
    event_id: str
    bloco_ocorrencia_id: Identificador
    etag_observado: str | None


class ReivindicacaoEscrita(DTO):
    claim_id: str
    provedor: Literal["somente_app", "calendarpit", "google_calendar"]
    status: Literal["nao_solicitada", "sincronizado", "conflito_versao", "falha_parcial", "erro"]
    acoes_aprovadas: list[AcaoEscrita]
    etag_verificado: bool


class ConfirmarPlanoOut(DTO):
    confirmado: Aprovacao = True
    plano_id: Identificador
    versao_plano: int
    idempotente: bool
    reivindicacao_escrita: ReivindicacaoEscrita


class PlanoConfirmadoOut(DTO):
    plano_id: Identificador
    versao_plano: int
    secao: Literal["semana_atual", "proxima_semana"]
    proposta: PropostaPlano
    validacao: ValidacaoPlano
    mensagem: MensagemFinal
    reivindicacao_escrita: ReivindicacaoEscrita


class PrazoCalendario(DTO):
    data: date
    titulo: str
    material_id: Identificador | None = None


class CalendarioIntervaloOut(DTO):
    fuso_horario: str
    ocupados: list[JanelaHTTP]
    prazos: list[PrazoCalendario]
    blocos_confirmados: list[BlocoPlano]


class ReferenciaFonte(DTO):
    fonte_id: Identificador
    tipo: Literal["artigo", "card", "material_pagina"]
    titulo: str
    pagina: Annotated[int, Field(ge=1)] | None = None


class FonteDetalheOut(ReferenciaFonte):
    trecho: str
    limites: list[str]
    evitar_uso_indevido: str | None = None
    fronteira_nao_medica: str | None = None


class TurnoIn(DTO):
    conversa_id: Identificador | None = None
    client_turn_id: Identificador
    acao: AcaoMentor
    texto: Nota | None = None
    respostas_entrada: dict[str, JsonValue] | None = None
    tier_autorizado: Annotated[Literal[0, 1, 2], BeforeValidator(_inteiro)] = 0
    bloco_ocorrencia_id: Identificador | None = None
    semana_inicio: InicioSemana | None = None


class RastroTurno(DTO):
    acao: AcaoMentor
    tier_autorizado: Literal[0, 1, 2]
    tier_executado: Literal[0] = 0
    chamadas_llm: Literal[0] = 0


class TurnoBase(DTO):
    turno_id: Identificador
    conversa_id: Identificador
    rastro: RastroTurno
    fontes: list[ReferenciaFonte]
    veredito: Veredito | None = None


class TurnoRespostaOut(TurnoBase):
    tipo: Literal["resposta"] = "resposta"
    mensagem: MensagemFinal


class TurnoPrecisaEntradaOut(TurnoBase):
    tipo: Literal["precisa_entrada"] = "precisa_entrada"
    pendencias: list[PendenciaProntidao]


class TurnoPropostaOut(TurnoBase):
    tipo: Literal["proposta"] = "proposta"
    previa: PreviaPlanoOut


class TurnoRecusaOut(TurnoBase):
    tipo: Literal["recusa"] = "recusa"
    veredito: Veredito


TurnoOut = Annotated[
    TurnoRespostaOut | TurnoPrecisaEntradaOut | TurnoPropostaOut | TurnoRecusaOut,
    Field(discriminator="tipo"),
]


class ExportacaoDadosOut(DTO):
    perfil: PerfilProntidaoOut
    consentimento_lgpd: ConsentimentoLGPDIn
    consentimentos_llm: list[ConsentimentoLLMOut]
    compromissos: CompromissosOut
    materiais: list[MaterialOut]
    extracoes: list[ExtracaoOut]
    janelas_extraidas: list[JanelaExtraida]
    fontes_materiais: list[FonteDetalheOut]
    checkins: CheckinsOut
    entradas_previas: list[CriarPreviaIn]
    previas: list[PreviaPlanoOut]
    planos: list[PlanoConfirmadoOut]
    entradas_turnos: list[TurnoIn]
    turnos: list[TurnoOut]
