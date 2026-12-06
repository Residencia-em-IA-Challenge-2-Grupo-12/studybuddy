"""Contratos persistidos de autorização de escrita na agenda."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue, field_validator, model_validator

ProvedorEscrita = Literal["calendarpit", "google_calendar"]
StatusClaim = Literal["pendente", "enviado", "sincronizado", "conflito_versao", "falha_parcial", "erro"]
_BEARER = re.compile(r"[a-zA-Z0-9._~+/\-]+=*")


def token_bearer_valido(token: object) -> bool:
    return isinstance(token, str) and 0 < len(token) <= 4096 and bool(_BEARER.fullmatch(token))


class AcaoAgenda(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    acao_id: str
    tipo: Literal["create", "patch", "delete"]
    calendar_id: str
    event_id: str
    payload: dict[str, JsonValue] | None = None
    etag: str | None = None

    @model_validator(mode="after")
    def coerencia(self):
        if not all((self.acao_id, self.calendar_id, self.event_id)):
            raise ValueError("A ação exige identificadores de ação, calendário e evento.")
        if (self.payload is None) != (self.tipo == "delete") or (self.etag is None) != (self.tipo == "create"):
            raise ValueError("O payload ou ETag não corresponde ao tipo de ação.")
        return self


class PassoEscrita(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    acao_id: str
    status: StatusClaim


class ApprovalClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claim_id: str
    estudante_id: str
    plano_id: str
    secao: Literal["semana_atual", "proxima_semana"]
    provedor: ProvedorEscrita
    status: StatusClaim = "pendente"
    aprovacao_humana_explicita: Literal[True]
    revisao_entrada: int
    digest_agenda: str
    acoes: tuple[AcaoAgenda, ...]
    passos: tuple[PassoEscrita, ...] = ()
    etag_verificado: bool = False

    @field_validator("aprovacao_humana_explicita", mode="before")
    @classmethod
    def aprovacao_explicita(cls, valor):
        if valor is not True:
            raise ValueError("A aprovação humana precisa ser explicitamente verdadeira.")
        return valor


def id_evento_studybuddy(bloco_ocorrencia_id: str) -> str:
    """Mesmo identificador usado pela jornada para os blocos de ocorrência."""
    serializado = json.dumps([bloco_ocorrencia_id], ensure_ascii=False, separators=(",", ":"))
    return "sb" + hashlib.sha256(serializado.encode()).hexdigest()[:32]
