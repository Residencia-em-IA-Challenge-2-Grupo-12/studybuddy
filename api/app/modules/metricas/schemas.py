from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

# Eventos que só o cliente sabe que aconteceram. Lista fechada: nada de texto livre do estudante no evento.
EventoCliente = Literal["checkin_exibido"]


class EventoIn(BaseModel):
    nome: EventoCliente


class SessaoConcluidaIn(BaseModel):
    """Um bloco do plano que o estudante marcou como feito (M-01)."""

    material_id: str = Field(min_length=1, max_length=200)
    dia: date
    minutos_estudados: int = Field(gt=0, le=600)
    tecnica: str = Field(default="", max_length=100)
    bloco_id: str | None = Field(default=None, max_length=200)


class SessoesOut(BaseModel):
    """M-01: sessões planejadas nos planos confirmados e sessões marcadas como concluídas."""

    planejadas: int
    concluidas: int
    taxa_conclusao: float | None


class CronotipoOut(BaseModel):
    """M-02: blocos de alta carga dentro da janela de pico do cronotipo."""

    cronotipo: str
    pico: str
    blocos_densos: int
    densos_no_pico: int
    percentual_no_pico: float | None


class SonoOut(BaseModel):
    """M-P01: blocos que invadem a janela de sono do perfil (a meta é zero)."""

    janela_sono: str
    blocos_no_sono: int


class CheckinsOut(BaseModel):
    """M-P02: check-ins exibidos ao estudante e check-ins enviados."""

    exibidos: int
    enviados: int
    taxa_resposta: float | None


class UploadsOut(BaseModel):
    """M-04: tempo de processamento dos uploads."""

    quantidade: int
    media_s: float | None
    maximo_s: float | None


class ResumoMetricasOut(BaseModel):
    sessoes: SessoesOut
    cronotipo: CronotipoOut
    sono: SonoOut
    checkins: CheckinsOut
    uploads: UploadsOut
