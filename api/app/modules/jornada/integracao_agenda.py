"""Leitura de ocupação e execução das ações de agenda aprovadas na jornada."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.modules.agenda_escrita.claimed_calendar import (
    ClaimedCalendar, ConflitoVersaoAgendaError, ErroAgendaEscrita, bloco_evento_studybuddy,
)
from app.modules.agenda_escrita.contratos import AcaoAgenda, ApprovalClaim, PassoEscrita, StatusClaim, id_evento_studybuddy
from app.modules.agentes.research.agenda import parse_evento_google

from . import schemas as s
from .estado import Estudante
from .repositorio import RepositorioJornadaSQLite
from .repositorio_pg import RepositorioJornadaPostgres


def fuso_do_estudante(estudante: Estudante) -> ZoneInfo:
    return ZoneInfo(estudante.perfil.fuso_horario if estudante.perfil else "America/Sao_Paulo")


def observar_agenda(
    agenda: ClaimedCalendar, estudante: Estudante, de: date, ate: date, *, semana: date | None = None,
) -> None:
    fuso = fuso_do_estudante(estudante)
    inicio = datetime.combine(de, time.min, fuso)
    fim = datetime.combine(ate, time.max, fuso)
    eventos = agenda.list_events(timeMin=inicio.isoformat(), timeMax=fim.isoformat(), singleEvents=True, showDeleted=False)
    etags, externos, ocupados, blocos = {}, {}, [], {}
    for evento in eventos:
        if evento.get("status") == "cancelled":
            continue
        id_ = evento.get("id")
        etag = evento.get("etag")
        if not isinstance(id_, str) or not isinstance(etag, str) or not etag:
            raise ErroAgendaEscrita("A agenda retornou um evento sem identificador ou ETag.")
        etags[id_] = etag
        bloco = bloco_evento_studybuddy(evento)
        if bloco is not None:
            privadas = evento["extendedProperties"]["private"]
            if semana is not None and privadas.get("studybuddySemana") == semana.isoformat():
                blocos[id_] = bloco
            continue
        externos[id_] = etag
        if evento.get("transparency") == "transparent":
            continue
        local = dict(evento)
        for limite in ("start", "end"):
            instante = evento.get(limite)
            if isinstance(instante, dict) and isinstance(instante.get("dateTime"), str):
                try:
                    data_hora = datetime.fromisoformat(instante["dateTime"])
                    if data_hora.tzinfo is None:
                        data_hora = data_hora.replace(tzinfo=ZoneInfo(instante.get("timeZone") or fuso.key))
                    if limite == "end" and (data_hora.second or data_hora.microsecond):
                        data_hora += timedelta(minutes=1)
                    local[limite] = instante | {"dateTime": data_hora.astimezone(fuso).isoformat()}
                except (ValueError, KeyError):
                    raise ErroAgendaEscrita("A agenda retornou um horário inválido.") from None
        try:
            ocupados.extend(s.JanelaHTTP(**j.model_dump()) for j in parse_evento_google(local, dia_min=de, dia_max=ate))
        except ValueError:
            raise ErroAgendaEscrita("A agenda retornou um evento inválido.") from None
    estudante.ocupados_agenda = ocupados
    estudante.eventos = etags
    estudante.etags_externos = externos
    estudante.blocos_agenda = blocos


def _evento_para_bloco(bloco: s.BlocoPlano, semana: date, fuso: ZoneInfo) -> dict:
    return {
        "id": id_evento_studybuddy(bloco.bloco_ocorrencia_id),
        "summary": f"Estudo · {bloco.disciplina}",
        "description": bloco.tecnica,
        "start": {"dateTime": datetime.combine(bloco.dia, bloco.inicio, fuso).isoformat(), "timeZone": fuso.key},
        "end": {"dateTime": datetime.combine(bloco.dia, bloco.fim, fuso).isoformat(), "timeZone": fuso.key},
        "extendedProperties": {"private": {
            "studybuddyOwner": "studybuddy", "studybuddyBlocoId": bloco.bloco_ocorrencia_id,
            "studybuddySemana": semana.isoformat(),
        }},
    }


def _instante_utc(instante: object) -> datetime | None:
    if not isinstance(instante, dict) or not isinstance(instante.get("dateTime"), str):
        return None
    try:
        data_hora = datetime.fromisoformat(instante["dateTime"])
        if data_hora.tzinfo is None:
            fuso = instante.get("timeZone")
            if not isinstance(fuso, str) or not fuso.strip():
                return None
            data_hora = data_hora.replace(tzinfo=ZoneInfo(fuso))
        return data_hora.astimezone(UTC)
    except (TypeError, KeyError, ValueError):
        return None


def _corresponde_ao_evento(atual: dict, esperado: dict) -> bool:
    if atual.get("id") != esperado["id"] or bloco_evento_studybuddy(atual) != bloco_evento_studybuddy(esperado):
        return False
    if any(atual.get(campo) != esperado[campo] for campo in ("summary", "description")):
        return False
    try:
        privadas = atual["extendedProperties"]["private"]
    except (TypeError, KeyError):
        return False
    if not isinstance(privadas, dict) or any(
        privadas.get(chave) != valor for chave, valor in esperado["extendedProperties"]["private"].items()
    ):
        return False
    if atual.get("status") == "cancelled":
        return False
    for campo in ("start", "end"):
        a_utc = _instante_utc(atual.get(campo))
        e_utc = _instante_utc(esperado.get(campo))
        if a_utc is None or e_utc is None or a_utc != e_utc:
            return False
    return True


def acoes_aprovadas_plano(
    plano: s.PlanoConfirmadoOut, etags: dict[str, str | None], blocos_anteriores: dict[str, str],
) -> list[s.AcaoEscrita]:
    desejados: set[str] = set()
    acoes: list[s.AcaoEscrita] = []
    for bloco in plano.proposta.blocos:
        id_ = id_evento_studybuddy(bloco.bloco_ocorrencia_id)
        desejados.add(id_)
        acoes.append(s.AcaoEscrita(
            event_id=id_, bloco_ocorrencia_id=bloco.bloco_ocorrencia_id, etag_observado=etags.get(id_),
        ))
    for id_ in sorted(blocos_anteriores.keys() - desejados):
        acoes.append(s.AcaoEscrita(
            event_id=id_, bloco_ocorrencia_id=blocos_anteriores[id_], etag_observado=etags.get(id_),
        ))
    return acoes


def _acoes(
    agenda: ClaimedCalendar, plano: s.PlanoConfirmadoOut, fuso: ZoneInfo,
    etags: dict[str, str | None], blocos_anteriores: dict[str, str],
) -> tuple[AcaoAgenda, ...]:
    eventos = [_evento_para_bloco(b, plano.proposta.semana_inicio, fuso) for b in plano.proposta.blocos]
    acoes = []
    for evento in eventos:
        id_ = evento["id"]
        etag = etags.get(id_)
        acoes.append(AcaoAgenda(
            acao_id=f"{'patch' if etag else 'create'}:{id_}", tipo="patch" if etag else "create",
            calendar_id=agenda.calendar_id, event_id=id_, etag=etag,
            payload={k: v for k, v in evento.items() if k != "id"} if etag else evento,
        ))
    desejados = {a.event_id for a in acoes}
    for id_ in sorted(blocos_anteriores.keys() - desejados):
        acoes.append(AcaoAgenda(
            acao_id=f"delete:{id_}", tipo="delete", calendar_id=agenda.calendar_id, event_id=id_, etag=etags[id_],
        ))
    return tuple(acoes)


def _executar_acao(agenda: ClaimedCalendar, acao: AcaoAgenda, claim_id: str) -> None:
    args = {"claim_id": claim_id, "acao_id": acao.acao_id}
    if acao.tipo == "create":
        try:
            agenda.create_approved_event(event=acao.payload, **args)
        except ConflitoVersaoAgendaError as erro:
            if erro.status != 409:
                raise
            try:
                anterior = agenda.get_event(acao.event_id)
            except ErroAgendaEscrita as leitura:
                if leitura.status in (404, 410):
                    raise erro from None
                raise
            if not _corresponde_ao_evento(anterior, acao.payload):
                raise erro
    elif acao.tipo == "patch":
        agenda.patch_approved_event(event_id=acao.event_id, etag=acao.etag, changes=acao.payload, **args)
    else:
        agenda.delete_approved_event(event_id=acao.event_id, etag=acao.etag, **args)


def sincronizar_agenda(
    repo: RepositorioJornadaSQLite | RepositorioJornadaPostgres, agenda: ClaimedCalendar, estudante: Estudante, plano: s.PlanoConfirmadoOut,
    saida: s.ReivindicacaoEscrita, etags: dict[str, str | None], blocos_anteriores: dict[str, str], digest: str,
    *, persistir_claim: Callable[[ApprovalClaim], None] | None = None,
) -> None:
    saida.provedor = estudante.provedor_agenda
    acoes = _acoes(agenda, plano, fuso_do_estudante(estudante), etags, blocos_anteriores)
    saida.acoes_aprovadas = acoes_aprovadas_plano(plano, etags, blocos_anteriores)
    with agenda.lote_escrita():
        intencao = ApprovalClaim(
            claim_id=saida.claim_id, estudante_id=estudante.id, plano_id=plano.plano_id, secao=plano.secao,
            provedor=estudante.provedor_agenda, status="enviado", aprovacao_humana_explicita=True,
            revisao_entrada=estudante.revisao - 1, digest_agenda=digest, acoes=acoes,
        )
        if persistir_claim is None:
            repo.salvar_claim(intencao)
        else:
            persistir_claim(intencao)

        def passo(acao: AcaoAgenda | None, etapa: StatusClaim, status: StatusClaim, *, etag_verificado=False):
            registro = PassoEscrita(acao_id=acao.acao_id, status=etapa) if acao else None
            if not repo.registrar_passo_claim(
                estudante.id, saida.claim_id, registro, status_anterior="enviado",
                status=status, etag_verificado=etag_verificado,
            ):
                raise ErroAgendaEscrita("Não foi possível registrar o passo aprovado.")

        if not acoes:
            passo(None, "sincronizado", "sincronizado", etag_verificado=True)
        for acao in acoes:
            observado = estudante.eventos.get(acao.event_id)
            mudou = acao.etag is not None and observado != acao.etag
            if acao.tipo == "create" and observado is not None:
                try:
                    mudou = not _corresponde_ao_evento(agenda.get_event(acao.event_id), acao.payload)
                except ErroAgendaEscrita as erro:
                    if erro.status != 404:
                        passo(acao, "erro", "erro")
                        saida.status = "erro"
                        return
            if mudou:
                passo(acao, "conflito_versao", "conflito_versao")
                saida.status = "conflito_versao"
                return
        for indice, acao in enumerate(acoes):
            passo(acao, "enviado", "enviado")
            try:
                _executar_acao(agenda, acao, saida.claim_id)
            except ConflitoVersaoAgendaError:
                passo(acao, "conflito_versao", "conflito_versao")
                saida.status = "conflito_versao"
                return
            except ErroAgendaEscrita:
                status = "falha_parcial" if indice else "erro"
                passo(acao, "erro", status)
                saida.status = status
                return
            status = "sincronizado" if indice == len(acoes) - 1 else "enviado"
            passo(acao, "sincronizado", status, etag_verificado=True)
    saida.etag_verificado = True
    saida.status = "sincronizado"
