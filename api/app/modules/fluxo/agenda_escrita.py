"""Prévia de agenda e confirmação explícita da escrita do plano do fluxo."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, timedelta

from app.modules.agenda_escrita.claimed_calendar import ErroAgendaEscrita
from app.modules.agenda_escrita.write_gate import WriteGateError
from app.modules.agentes.contratos import Janela, PropostaGrade, gerar_bloco_ocorrencia_id
from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.jornada import schemas as jornada_s
from app.modules.jornada.estado import EstadoConcorrenteError
from app.modules.jornada.integracao_agenda import observar_agenda, sincronizar_agenda
from app.modules.jornada.repositorio_fluxo_agenda import RepositorioFluxoAgenda
from app.modules.jornada.service import FalhaJornada, ServicoJornada
from .schemas import ConfirmarPlanoIn, ConfirmarPlanoOut, PlanoOut

logger = logging.getLogger(__name__)
_ERROS_AGENDA = (ErroAgendaEscrita, WriteGateError, ContaIndisponivelError, EstadoConcorrenteError,
                 FalhaJornada, ValueError, TimeoutError)
_VALIDADE_PREVIA = timedelta(minutes=30)


def _digest(dados: object) -> str:
    return hashlib.sha256(json.dumps(dados, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def com_ocorrencias(proposta: PropostaGrade, estudante_id: str) -> PropostaGrade:
    blocos = [
        b if b.bloco_ocorrencia_id else b.model_copy(update={
            "bloco_ocorrencia_id": gerar_bloco_ocorrencia_id(estudante_id, b.dia, b.inicio, b.fim, b.material_id),
        })
        for b in proposta.blocos
    ]
    return proposta.model_copy(update={"estudante_id": estudante_id, "blocos": blocos})


def _observar(jornada: ServicoJornada, estudante_id: str, semana: date, *, token: str | None = None, sob_trava: bool = False):
    if jornada.repositorio.obter_credencial_escrita(estudante_id) is None:
        return None
    estudante = jornada.carregar_titular(estudante_id, token) if token else jornada.carregar(estudante_id)
    agenda = jornada.cliente_agenda(estudante, trava_pg_ativa=sob_trava, renovar_token=True)
    if agenda is None:
        return None
    atual = jornada.repositorio.obter_credencial_escrita(estudante_id)
    if (
        atual is None or atual.provedor != agenda.provedor or atual.calendar_id != agenda.calendar_id
        or not agenda.usa_token(atual.access_token)
    ):
        raise ErroAgendaEscrita("A conexão com a agenda mudou.")
    observar_agenda(agenda, estudante, semana, semana + timedelta(days=6), semana=semana)
    if jornada.repositorio.obter_credencial_escrita(estudante_id) != atual:
        raise ErroAgendaEscrita("A conexão com a agenda mudou.")
    identidade = (atual.refresh_token or atual.access_token).get_secret_value()
    observacao = {
        "semana_inicio": semana.isoformat(),
        "provedor": agenda.provedor,
        "conexao": _digest([agenda.calendar_id, identidade]),
        "digest_agenda": jornada.digest_agenda(estudante, semana),
        "etags": estudante.eventos,
        "blocos_anteriores": estudante.blocos_agenda,
    }
    return estudante, agenda, observacao


def observar_previa(
    jornada: ServicoJornada | None, estudante_id: str, semana: date, *, token: str | None = None,
):
    if jornada is None:
        return [], None
    try:
        observada = _observar(jornada, estudante_id, semana, token=token)
    except _ERROS_AGENDA:
        return [], None
    if observada is None:
        return [], None
    estudante, _, observacao = observada
    return [Janela(**j.model_dump()) for j in estudante.ocupados_agenda], observacao


def registrar_previa(
    jornada: ServicoJornada | None, estudante_id: str, plano: PlanoOut, observacao: dict | None,
) -> PlanoOut:
    if plano.proposta is None:
        return plano
    plano.proposta = com_ocorrencias(plano.proposta, estudante_id)
    if jornada is not None and observacao is not None and plano.aprovado:
        chave = jornada.gerar_id()
        try:
            RepositorioFluxoAgenda(jornada.repositorio, estudante_id).salvar("previa", chave, {
                **observacao,
                "digest_proposta": _digest(plano.proposta.model_dump(mode="json")),
                "expira_em": (jornada.repositorio.agora() + _VALIDADE_PREVIA).isoformat(),
            })
        except ContaIndisponivelError:
            return plano
        plano.previa_agenda_id = chave
        plano.digest_agenda = observacao["digest_agenda"]
    return plano


def reservar_confirmacao(
    registros: RepositorioFluxoAgenda, dados: ConfirmarPlanoIn,
) -> tuple[str, ConfirmarPlanoOut | None]:
    chave = dados.client_request_id
    assert chave is not None
    digest = _digest(dados.model_dump(mode="json"))
    if registros.salvar("confirmacao", chave, {"digest": digest}):
        return digest, None
    anterior = registros.obter("confirmacao", chave)
    if anterior is None or anterior["digest"] != digest:
        raise FalhaJornada(409, "CHAVE_IDEMPOTENCIA_REUTILIZADA", "A chave já foi usada em outra confirmação.")
    if "resposta" not in anterior:
        raise FalhaJornada(409, "CONFIRMACAO_EM_ANDAMENTO", "A confirmação ainda está em andamento.")
    return digest, ConfirmarPlanoOut.model_validate(anterior["resposta"])


def _conflito(resposta: ConfirmarPlanoOut) -> ConfirmarPlanoOut:
    resposta.sincronizacao_status = "conflito_versao"
    resposta.sincronizacao_mensagem = "A prévia mudou ou expirou. Recalcule o plano antes de sincronizar."
    return resposta


def _com_sessoes_mantidas(proposta: PropostaGrade, salva: PropostaGrade, previa: dict) -> PropostaGrade:
    """Junta as sessões passadas ou concluídas que já estão na agenda, para a sincronização não apagar o evento delas.

    As que nunca foram para a agenda ficam de fora: o estudante não aprovou criar esses eventos.
    """
    na_agenda = set(previa["blocos_anteriores"].values())
    enviadas = {b.bloco_ocorrencia_id for b in proposta.blocos}
    mantidas = [b for b in salva.blocos
                if b.bloco_ocorrencia_id in na_agenda and b.bloco_ocorrencia_id not in enviadas]
    return proposta.model_copy(update={"blocos": mantidas + proposta.blocos}) if mantidas else proposta


def sincronizar_confirmacao(
    jornada: ServicoJornada, registros: RepositorioFluxoAgenda, proposta: PropostaGrade,
    dados: ConfirmarPlanoIn, resposta: ConfirmarPlanoOut, *, salva: PropostaGrade, token: str | None = None,
) -> ConfirmarPlanoOut:
    estudante_id = proposta.estudante_id
    semana = proposta.semana_inicio
    claim = None
    try:
        with jornada.mutacao_agenda(estudante_id):
            previa = registros.obter("previa", dados.previa_agenda_id) if dados.previa_agenda_id else None
            if (
                previa is None or previa["semana_inicio"] != semana.isoformat()
                or previa["expira_em"] <= jornada.repositorio.agora().isoformat()
                or previa["digest_agenda"] != dados.digest_agenda
                or previa["digest_proposta"] != _digest(proposta.model_dump(mode="json"))
            ):
                return _conflito(resposta)
            observada = _observar(jornada, estudante_id, semana, token=token, sob_trava=True)
            if observada is None:
                return _conflito(resposta)
            estudante, agenda, atual = observada
            resposta.sincronizacao_provedor = atual["provedor"]
            if any(previa[campo] != valor for campo, valor in atual.items()):
                return _conflito(resposta)
            claim = _sincronizar(jornada, estudante, agenda, _com_sessoes_mantidas(proposta, salva, previa), previa)
    except Exception:
        logger.exception("Não foi possível sincronizar o plano confirmado.")
        resposta.sincronizacao_status = "erro"
        resposta.sincronizacao_mensagem = "O plano foi salvo, mas não foi possível sincronizar a agenda."
        return resposta
    resposta.sincronizacao_status = claim.status
    resposta.sincronizacao_claim_id = claim.claim_id
    resposta.sincronizacao_etag_verificado = claim.etag_verificado
    resposta.acoes_aprovadas = len(claim.acoes_aprovadas)
    if claim.status == "sincronizado":
        resposta.destino = "produto_e_agenda"
        resposta.escrito_no_google_calendar = claim.provedor == "google_calendar"
        resposta.sincronizacao_mensagem = "Plano sincronizado com a agenda."
    elif claim.status == "conflito_versao":
        return _conflito(resposta)
    elif claim.status == "falha_parcial":
        resposta.sincronizacao_mensagem = "A agenda recebeu parte do plano. Recalcule antes de tentar novamente."
    elif claim.status == "erro":
        resposta.sincronizacao_mensagem = "O plano foi salvo, mas não foi possível sincronizar a agenda."
    return resposta


def _sincronizar(jornada, estudante, agenda, proposta, previa):
    semana = proposta.semana_inicio
    anterior = estudante.planos.get(semana)
    versao = anterior.versao_plano + 1 if anterior else 1
    claim = jornada_s.ReivindicacaoEscrita(
        claim_id=jornada.gerar_id(), provedor=agenda.provedor, status="erro", acoes_aprovadas=[], etag_verificado=False,
    )
    plano = jornada_s.PlanoConfirmadoOut(
        plano_id=anterior.plano_id if anterior else jornada.gerar_id(),
        versao_plano=versao, secao="semana_atual" if semana <= date.today() else "proxima_semana",
        proposta=jornada_s.PropostaPlano.model_validate({
            **proposta.model_dump(exclude={"deficit_min", "avisos"}),
            "deficit_min": {},
            "blocos": [
                b.model_dump() | {"alinhamento": b.alinhamento or "aceitavel", "motivo_escolha": b.motivo_escolha or ""}
                for b in proposta.blocos
            ],
        }),
        validacao=jornada_s.ValidacaoPlano(status="APROVADO", violacoes=[], avisos=[]),
        mensagem=jornada_s.MensagemFinal(markdown="Plano semanal confirmado.", tom="direto", links=[]),
        reivindicacao_escrita=claim,
    )
    estudante.registrar_entrada()
    estudante.planos[semana] = plano
    estudante.historico_planos.append(plano)
    persistir_claim = None
    if jornada.usa_postgres:
        def persistir_claim(intencao):
            jornada.persistir(estudante, claim=(intencao, versao), encerrar_claims_abandonados=True)
    try:
        sincronizar_agenda(
            jornada.repositorio, agenda, estudante, plano, claim, previa["etags"],
            previa["blocos_anteriores"], previa["digest_agenda"], persistir_claim=persistir_claim,
        )
    except _ERROS_AGENDA:
        if jornada.usa_postgres:
            claim.status = jornada.repositorio.encerrar_claim_ativo(estudante.id, claim.claim_id) or "erro"
        else:
            claim.status = "erro"
    return claim
