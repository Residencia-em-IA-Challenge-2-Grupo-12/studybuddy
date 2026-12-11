"""Cliente Google Calendar v3 com verificação de claims persistidos."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from threading import local
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from .calendarpit import TransporteCalendarPit, validar_origem_calendarpit
from .contratos import AcaoAgenda, ApprovalClaim, ProvedorEscrita, id_evento_studybuddy, token_bearer_valido
from .write_gate import WriteGate

_GOOGLE_CALENDAR = "https://www.googleapis.com/calendar/v3"
_ID_GOOGLE = re.compile(r"[a-zA-Z0-9@._+#-]{1,1024}")
_ID_CALENDARPIT = re.compile(r"[a-zA-Z0-9@._-]{1,128}")
_ETAG = re.compile(r'(?:"[!#-~]+"|[a-zA-Z0-9._-]+)')
_FILTROS = {
    "timeMin", "timeMax", "singleEvents", "showDeleted", "orderBy", "maxResults", "pageToken", "syncToken", "timeZone",
}
_GATE = WriteGate()


class ErroAgendaEscrita(Exception):
    def __init__(self, mensagem: str, *, status: int | None = None):
        super().__init__(mensagem)
        self.status = status


class ConflitoVersaoAgendaError(ErroAgendaEscrita):
    codigo = "conflito_versao"


class AprovacaoAgendaError(ErroAgendaEscrita):
    pass


def _etag_especifico(etag: str | None) -> bool:
    return isinstance(etag, str) and "*" not in etag and bool(_ETAG.fullmatch(etag))


def _propriedades_privadas(evento: dict) -> dict:
    propriedades = evento.get("extendedProperties")
    privadas = propriedades.get("private") if isinstance(propriedades, dict) else None
    return privadas if isinstance(privadas, dict) else {}


def _bloco_proprio(evento: dict, event_id: str) -> str:
    privadas = _propriedades_privadas(evento)
    bloco = privadas.get("studybuddyBlocoId")
    if (
        evento.get("id") != event_id or privadas.get("studybuddyOwner") != "studybuddy"
        or not isinstance(bloco, str) or not bloco.strip() or id_evento_studybuddy(bloco) != event_id
    ):
        raise AprovacaoAgendaError("O evento não pertence ao StudyBuddy.")
    return bloco


def bloco_evento_studybuddy(evento: dict) -> str | None:
    event_id = evento.get("id")
    if not isinstance(event_id, str):
        return None
    try:
        return _bloco_proprio(evento, event_id)
    except AprovacaoAgendaError:
        return None


class ClaimedCalendar:
    """Cliente vinculado a um estudante, provedor e calendário autorizados."""

    def __init__(
        self, *, estudante_id: str, calendar_id: str, provedor: ProvedorEscrita, access_token: SecretStr,
        obter_claim: Callable[[str, str], ApprovalClaim | None], origem: str = "",
        modo_calendarpit: TransporteCalendarPit = "loopback", transport: httpx.BaseTransport | None = None,
        gate: WriteGate = _GATE,
    ):
        if provedor == "calendarpit":
            self._base = f"{validar_origem_calendarpit(origem, modo=modo_calendarpit)}/calendar/v3"
        elif provedor == "google_calendar" and not origem:
            self._base = _GOOGLE_CALENDAR
        else:
            raise ValueError("Provedor ou origem de agenda inválidos.")
        if not estudante_id or not callable(obter_claim):
            raise ValueError("O cliente exige um estudante e um leitor de claims persistidos.")
        if not token_bearer_valido(access_token.get_secret_value()):
            raise ValueError("Token de agenda inválido.")
        self._estudante_id = estudante_id
        self._calendar_id = calendar_id
        self._provedor = provedor
        self._token = access_token
        self._obter_claim = obter_claim
        self._transport = transport
        self._gate = gate
        self._lote = local()
        self._eventos = f"/calendars/{self._segmento(calendar_id)}/events"

    @property
    def calendar_id(self) -> str:
        return self._calendar_id

    @property
    def provedor(self) -> ProvedorEscrita:
        return self._provedor

    def usa_token(self, access_token: SecretStr) -> bool:
        return self._token == access_token

    @contextmanager
    def lote_escrita(self):
        trava = (
            nullcontext() if self._gate.escrita_ativa_nesta_thread(self._estudante_id)
            else self._gate.escrita(self._estudante_id)
        )
        with trava:
            self._lote.ativo = True
            try:
                yield
            finally:
                self._lote.ativo = False

    def _escrita(self):
        if getattr(self._lote, "ativo", False):
            return nullcontext()
        return self._gate.escrita(self._estudante_id)

    def _segmento(self, identificador: str) -> str:
        formato = _ID_CALENDARPIT if self._provedor == "calendarpit" else _ID_GOOGLE
        if not formato.fullmatch(identificador) or identificador in (".", ".."):
            raise ValueError("Identificador de calendário ou evento inválido.")
        return quote(identificador, safe="")

    def _requisicao(
        self, metodo: str, caminho: str, *, corpo: dict | None = None, etag: str | None = None,
        params: dict | None = None,
    ) -> dict | None:
        headers = {"Authorization": f"Bearer {self._token.get_secret_value()}"}
        if etag is not None:
            headers["If-Match"] = etag
        try:
            with httpx.Client(transport=self._transport, follow_redirects=False, timeout=15, trust_env=False) as client:
                resposta = client.request(metodo, f"{self._base}{caminho}", headers=headers, json=corpo, params=params)
        except httpx.HTTPError:
            raise ErroAgendaEscrita("Falha de comunicação com a agenda.") from None
        status = resposta.status_code
        if status in (409, 412):
            raise ConflitoVersaoAgendaError("O evento mudou no provedor da agenda.", status=status)
        if not resposta.is_success:
            raise ErroAgendaEscrita(f"Requisição à agenda recusada (HTTP {status}).", status=status)
        if status == 204 or metodo == "DELETE" and not resposta.content:
            return None
        try:
            dados = resposta.json()
        except ValueError:
            raise ErroAgendaEscrita("Resposta inválida da agenda.") from None
        if not isinstance(dados, dict):
            raise ErroAgendaEscrita("Resposta inválida da agenda.")
        return dados

    def list_events(self, **filtros: str | int | bool | None) -> list[dict]:
        if not filtros.keys() <= _FILTROS:
            raise ValueError("Filtro de eventos inválido.")
        query = {chave: valor for chave, valor in filtros.items() if valor is not None}
        query.setdefault("maxResults", 250)
        vistos = {query["pageToken"]} if query.get("pageToken") else set()
        eventos = []
        for _ in range(100):
            pagina = self._requisicao("GET", self._eventos, params=query)
            if pagina is None:
                raise ErroAgendaEscrita("Página de eventos da agenda inválida.")
            itens = pagina.get("items", [])
            if not isinstance(itens, list) or not all(isinstance(item, dict) for item in itens):
                raise ErroAgendaEscrita("Página de eventos da agenda inválida.")
            eventos.extend(itens)
            token = pagina.get("nextPageToken")
            if token is None or token == "":
                return eventos
            if not isinstance(token, str) or token in vistos:
                raise ErroAgendaEscrita("Token de paginação da agenda inválido ou repetido.")
            vistos.add(token)
            query["pageToken"] = token
        raise ErroAgendaEscrita("Mais de 100 páginas de eventos na agenda.")

    def get_event(self, event_id: str) -> dict:
        evento = self._requisicao("GET", f"{self._eventos}/{self._segmento(event_id)}")
        if evento is None or evento.get("id") != event_id:
            raise ErroAgendaEscrita("Resposta de evento da agenda inválida.")
        return evento

    def free_busy(self, *, time_min: str, time_max: str, calendar_ids: list[str] | None = None) -> dict:
        ids = [self._calendar_id] if calendar_ids is None else calendar_ids
        if not time_min.strip() or not time_max.strip() or not 1 <= len(ids) <= 50:
            raise ValueError("FreeBusy exige um intervalo e de um a 50 calendários.")
        for calendar_id in ids:
            self._segmento(calendar_id)
        dados = self._requisicao("POST", "/freeBusy", corpo={
            "timeMin": time_min, "timeMax": time_max, "items": [{"id": item} for item in ids],
        })
        if dados is None:
            raise ErroAgendaEscrita("Resposta FreeBusy inválida.")
        return dados

    def _verificar_claim(self, claim_id: str, acao: AcaoAgenda) -> None:
        claim = self._obter_claim(self._estudante_id, claim_id)
        if (
            claim is None or claim.claim_id != claim_id or claim.estudante_id != self._estudante_id
            or claim.provedor != self._provedor or claim.aprovacao_humana_explicita is not True
            or claim.status != "enviado"
        ):
            raise AprovacaoAgendaError("É necessário um claim persistido com aprovação humana explícita.")
        aprovacoes = [item for item in claim.acoes if item.acao_id == acao.acao_id]
        passo = next((item for item in reversed(claim.passos) if item.acao_id == acao.acao_id), None)
        if len(aprovacoes) != 1 or passo is None or passo.status != "enviado" or (
            json.dumps(aprovacoes[0].model_dump(), sort_keys=True) != json.dumps(acao.model_dump(), sort_keys=True)
        ):
            raise AprovacaoAgendaError("A operação difere da ação aprovada no claim.")

    def create_approved_event(self, *, event: dict[str, Any], claim_id: str, acao_id: str) -> dict:
        evento = copy.deepcopy(event)
        event_id = evento.get("id")
        if not isinstance(event_id, str):
            raise AprovacaoAgendaError("O evento aprovado precisa de um identificador estável.")
        _bloco_proprio(evento, event_id)
        acao = AcaoAgenda(
            acao_id=acao_id, tipo="create", calendar_id=self._calendar_id, event_id=event_id, payload=evento,
        )
        with self._escrita():
            self._verificar_claim(claim_id, acao)
            criado = self._requisicao("POST", self._eventos, corpo=acao.payload)
        if criado is None or criado.get("id") != event_id:
            raise ErroAgendaEscrita("Resposta de criação de evento inválida.")
        return criado

    def _alterar_evento(self, acao: AcaoAgenda, claim_id: str) -> dict | None:
        event_id, etag = acao.event_id, acao.etag
        if not _etag_especifico(etag):
            raise AprovacaoAgendaError("A operação exige um ETag específico observado na agenda.")
        caminho = f"{self._eventos}/{self._segmento(event_id)}"
        with self._escrita():
            self._verificar_claim(claim_id, acao)
            try:
                atual = self.get_event(event_id)
            except ErroAgendaEscrita as erro:
                if erro.status == 404:
                    raise ConflitoVersaoAgendaError("O evento foi removido da agenda.", status=404) from None
                raise
            bloco = _bloco_proprio(atual, event_id)
            if atual.get("etag") != etag:
                raise ConflitoVersaoAgendaError("O ETag do evento mudou desde a aprovação.")
            if acao.payload is not None:
                if "id" in acao.payload and acao.payload["id"] != event_id:
                    raise AprovacaoAgendaError("A alteração deve preservar o identificador do evento.")
                if "extendedProperties" in acao.payload:
                    alterado = {"id": event_id, "extendedProperties": acao.payload["extendedProperties"]}
                    if _bloco_proprio(alterado, event_id) != bloco:
                        raise AprovacaoAgendaError("A alteração deve preservar o bloco StudyBuddy.")
            self._verificar_claim(claim_id, acao)
            return self._requisicao(acao.tipo.upper(), caminho, corpo=acao.payload, etag=etag)

    def patch_approved_event(
        self, *, event_id: str, etag: str, changes: dict[str, Any], claim_id: str, acao_id: str,
    ) -> dict:
        acao = AcaoAgenda(
            acao_id=acao_id, tipo="patch", calendar_id=self._calendar_id,
            event_id=event_id, payload=copy.deepcopy(changes), etag=etag,
        )
        atualizado = self._alterar_evento(acao, claim_id)
        if atualizado is None or atualizado.get("id") != event_id:
            raise ErroAgendaEscrita("Resposta de alteração de evento inválida.")
        return atualizado

    def delete_approved_event(self, *, event_id: str, etag: str, claim_id: str, acao_id: str) -> None:
        acao = AcaoAgenda(acao_id=acao_id, tipo="delete", calendar_id=self._calendar_id, event_id=event_id, etag=etag)
        self._alterar_evento(acao, claim_id)
