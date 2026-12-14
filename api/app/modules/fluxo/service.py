"""Regras de negócio das rotas de perfil, check-in e materiais.

Nenhuma consulta SQL direta: toda persistência passa exclusivamente por `RepositorioEstudante`
(`app.modules.estudante`) e a montagem do contexto usa `AgenteResearch`.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import uuid4

from app.core.config import settings
from app.modules.agentes.maestro import maestro_padrao, resumo_grade
from app.modules.agentes.contratos import CheckIn, ContextoEstudante, Material, PropostaGrade, ProvedorAgenda
from app.modules.agentes.research.agenda import AgendaLocal, ErroAgenda
from app.infra.google_agenda import (
    GoogleCalendarProvedor,
    montar_url_oauth_google,
    renovar_token_google,
    trocar_codigo_oauth_google,
)
from app.modules.estudante.modelos import GOOGLE_CALENDAR_SCOPE_READONLY
from app.modules.agentes.research.agente import AgenteResearch
from app.modules.estudante.modelos import (
    CompromissoFixo,
    CredencialAgenda,
    MetaEstudo,
    PerfilEstudante,
    PlanoConfirmado,
    RegistroCheckIn,
    RegistroHistoricoEstudo,
)
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.metricas import service as metricas_service
from app.modules.agentes.research.circadiano import (
    EscalasCheckIn,
    calcular_indice_capacidade,
    dias_da_semana,
    expandir_janelas_refeicoes,
    expandir_janelas_sono,
    mapear_escalas_para_checkin,
)

from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.jornada.repositorio_fluxo_agenda import RepositorioFluxoAgenda
from app.modules.jornada.schemas import ConectarCalendarPitIn
from app.modules.jornada.service import FalhaJornada, ServicoJornada

from . import agenda_escrita, estado_oauth
from .schemas import (
    AgendaConectarIn,
    AgendaEscritaStatusOut,
    AgendaOAuthUrlOut,
    AgendaStatusOut,
    CheckInIn,
    CheckInOut,
    CompromissoCreateIn,
    CompromissoUpdateIn,
    ConfirmarPlanoIn,
    ConfirmarPlanoOut,
    DiaBemEstarOut,
    EntradaOnboardingIn,
    LeituraBemEstarOut,
    MaterialCreateIn,
    MaterialUpdateIn,
    MetaCreateIn,
    MetaUpdateIn,
    PerfilIn,
    PlanoIn,
    PlanoOut,
    PrazoItemOut,
    RecalcularIn,
    RecalculoOut,
    ResumoBemEstarOut,
    SessaoConcluirIn,
)


def _segunda_da_semana(referencia: date | None = None) -> date:
    hoje = referencia or date.today()
    return hoje - timedelta(days=hoje.weekday())


logger = logging.getLogger("studybuddy.fluxo")

SEM_MUDANCA = "Nenhum bloco precisou mudar."
PASSO_INICIO_MIN = 30  # o plano de hoje começa na próxima meia hora cheia

MARGEM_EXPIRACAO = timedelta(seconds=60)  # renova um pouco antes, para o token não vencer no meio da leitura


def _token_env_liberado() -> bool:
    """O token único do `.env` (GOOGLE_CALENDAR_ACCESS_TOKEN) é de desenvolvimento: com login obrigatório ele
    serviria a mesma agenda a todos os estudantes, então só vale com AUTH_OBRIGATORIA=false."""
    return not settings.auth_obrigatoria and bool(settings.google_calendar_access_token.strip())


def _expirou(expira_em: str | None, agora: datetime | None = None) -> bool:
    if not expira_em:
        return False
    try:
        limite = datetime.fromisoformat(expira_em)
    except ValueError:
        return True
    if limite.tzinfo is None:
        limite = limite.replace(tzinfo=timezone.utc)
    return (agora or datetime.now(timezone.utc)) + MARGEM_EXPIRACAO >= limite


def _credencial_valida(
    repo: RepositorioEstudante,
    cred: CredencialAgenda,
    *,
    token_client: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
) -> CredencialAgenda | None:
    """Devolve a credencial pronta para uso, renovando o access token vencido pelo `refresh_token`.

    Se não der para renovar (sem refresh_token, OAuth sem client configurado ou recusa do Google), devolve
    None: o plano segue sem a agenda em vez de quebrar com 401 do Google.
    """
    if not _expirou(cred.expira_em):
        return cred
    try:
        novo = renovar_token_google(
            refresh_token=cred.refresh_token or "",
            client_id=settings.google_calendar_client_id,
            client_secret=settings.google_calendar_client_secret,
            token_client=token_client,
        )
    except (ValueError, ErroAgenda) as exc:
        logger.warning("agenda: token vencido e não renovado (%s); plano segue sem a agenda", type(exc).__name__)
        return None
    renovada = cred.model_copy(update={
        "access_token": novo["access_token"],
        "refresh_token": novo["refresh_token"],
        "escopo": novo["escopo"],
        "expira_em": novo["expira_em"],
    })
    repo.salvar_credencial_agenda(renovada)
    return renovada


def resolver_provedor_agenda(
    repo: RepositorioEstudante,
    estudante_id: str,
    perfil: PerfilEstudante,
    semana_inicio: date,
    *,
    provedor_agenda: ProvedorAgenda | None = None,
    token_client: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
) -> ProvedorAgenda | None:
    """Resolve o provedor somente leitura (injetado nos testes ou Google Calendar via banco/`.env`)."""
    if provedor_agenda is not None:
        return provedor_agenda
    if not perfil.agenda_conectada:
        return None

    cred = repo.obter_credencial_agenda(estudante_id)
    if cred is not None:
        cred = _credencial_valida(repo, cred, token_client=token_client)
    if cred is not None:
        token, calendar_id = cred.access_token, cred.calendar_id
    elif _token_env_liberado():
        token, calendar_id = settings.google_calendar_access_token.strip(), settings.google_calendar_id.strip() or "primary"
    else:
        return None
    if not token:
        return None

    dias = dias_da_semana(semana_inicio, num_dias=5)
    janelas_sono = expandir_janelas_sono(dias, perfil.sono.inicio, perfil.sono.fim)
    janelas_refeicoes = expandir_janelas_refeicoes(
        dias,
        almoco=perfil.refeicoes.almoco,
        jantar=perfil.refeicoes.jantar,
        cafe=perfil.refeicoes.cafe if perfil.refeicoes.incluir_cafe else None,
        duracao_min=perfil.refeicoes.duracao_min,
    )
    return GoogleCalendarProvedor(
        calendar_id=calendar_id,
        access_token=token,
        expediente_estudo=(perfil.expediente_inicio, perfil.expediente_fim),
        sono=janelas_sono,
        refeicoes=janelas_refeicoes,
    )


def salvar_onboarding(
    repo: RepositorioEstudante,
    estudante_id: str,
    entrada: EntradaOnboardingIn,
    *,
    provedor_agenda: ProvedorAgenda | None = None,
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
    agenda = resolver_provedor_agenda(
        repo,
        estudante_id,
        perfil,
        semana,
        provedor_agenda=provedor_agenda,
    )
    research = AgenteResearch(repositorio=repo, provedor_agenda=agenda)
    # Sem persistir: o contexto leva um check-in neutro quando ainda não há um de verdade, e gravá-lo criaria um
    # registro que o estudante não fez (ou trocaria o da segunda-feira). O perfil já foi salvo acima.
    return research.montar_contexto(
        estudante_id=estudante_id,
        semana_inicio=semana,
        persistir=False,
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
    metricas_service.registrar_evento(repo, estudante_id, "checkin_enviado")  # M-P02 ([11.4])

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


class ErroApagarTrechos(RuntimeError):
    """Falha ao atualizar vínculos/trechos no repositório vetorial; nenhum material foi removido."""


def substituir_materiais(
    repo: RepositorioEstudante,
    estudante_id: str,
    materiais: list[Material],
    repo_vetorial=None,
) -> list[Material]:
    if repo_vetorial is not None:
        try:
            repo_vetorial.sincronizar_materiais(estudante_id, {m.id for m in materiais})
        except Exception as exc:
            raise ErroApagarTrechos(estudante_id) from exc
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


def remover_material(repo: RepositorioEstudante, estudante_id: str, material_id: str, repo_vetorial=None) -> bool:
    if repo_vetorial is not None:
        restantes = {m.id for m in repo.listar_materiais(estudante_id)}
        if material_id not in restantes:
            return False
        try:
            repo_vetorial.desvincular_material(estudante_id, material_id)
        except Exception as exc:
            raise ErroApagarTrechos(material_id) from exc
    return repo.remover_material(estudante_id, material_id)


# ---------------------------------------------------------------- Compromissos Fixos Recorrentes
def listar_compromissos(repo: RepositorioEstudante, estudante_id: str) -> list[CompromissoFixo]:
    return repo.listar_compromissos(estudante_id)


def criar_compromisso(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: CompromissoCreateIn,
) -> CompromissoFixo:
    novo_id = (dados.id or f"comp-{uuid4().hex[:8]}").strip()
    if repo.obter_compromisso(estudante_id, novo_id) is not None:
        raise ValueError(f"já existe um compromisso com id {novo_id!r}")
    compromisso = CompromissoFixo(
        id=novo_id,
        estudante_id=estudante_id,
        titulo=dados.titulo.strip(),
        dias_semana=dados.dias_semana,
        inicio=dados.inicio,
        fim=dados.fim,
    )
    return repo.salvar_compromisso(compromisso)


def atualizar_compromisso(
    repo: RepositorioEstudante,
    estudante_id: str,
    compromisso_id: str,
    dados: CompromissoUpdateIn,
) -> CompromissoFixo | None:
    if repo.obter_compromisso(estudante_id, compromisso_id) is None:
        return None
    atualizado = CompromissoFixo(
        id=compromisso_id,
        estudante_id=estudante_id,
        titulo=dados.titulo.strip(),
        dias_semana=dados.dias_semana,
        inicio=dados.inicio,
        fim=dados.fim,
    )
    return repo.salvar_compromisso(atualizado)


def remover_compromisso(repo: RepositorioEstudante, estudante_id: str, compromisso_id: str) -> bool:
    return repo.remover_compromisso(estudante_id, compromisso_id)


# ---------------------------------------------------------------- Prazos (hoje e próximos N dias)
def listar_prazos(
    repo: RepositorioEstudante,
    estudante_id: str,
    *,
    dias: int = 7,
    data_referencia: date | None = None,
) -> list[PrazoItemOut]:
    """Lista prazos (materiais e metas ativas) em `[hoje, hoje + dias]` ordenados do mais próximo ao mais distante."""
    hoje = data_referencia or date.today()
    limite = hoje + timedelta(days=dias)
    itens: list[PrazoItemOut] = []

    for m in repo.listar_materiais(estudante_id):
        if m.prazo is not None and hoje <= m.prazo <= limite:
            itens.append(
                PrazoItemOut(
                    id=m.id,
                    origem="material",
                    titulo=m.titulo,
                    disciplina=m.disciplina,
                    prazo=m.prazo,
                    dias_restantes=(m.prazo - hoje).days,
                    dificuldade=m.dificuldade,
                    carga=m.carga,
                    horas_estimadas=m.horas_estimadas,
                )
            )

    for meta in repo.listar_metas(estudante_id):
        if not meta.concluida and meta.prazo_final is not None and hoje <= meta.prazo_final <= limite:
            itens.append(
                PrazoItemOut(
                    id=meta.id,
                    origem="meta",
                    titulo=meta.titulo,
                    disciplina=None,
                    prazo=meta.prazo_final,
                    dias_restantes=(meta.prazo_final - hoje).days,
                    dificuldade=meta.prioridade,
                    carga=None,
                    horas_estimadas=meta.horas_semanais_meta,
                )
            )

    return sorted(
        itens,
        key=lambda item: (item.prazo, -(item.dificuldade or 0), item.titulo.lower(), item.id),
    )


# ---------------------------------------------------------------- Google Calendar somente leitura (ADR-0007)
def obter_url_oauth_agenda(estudante_id: str, login_hint: str | None = None) -> AgendaOAuthUrlOut:
    """Gera a URL OAuth 2.0 com escopo `calendar.readonly` e `state` assinado para o estudante, sem expor segredos."""
    client_id = settings.google_calendar_client_id.strip()
    if not client_id:
        return AgendaOAuthUrlOut(url=None, escopo=GOOGLE_CALENDAR_SCOPE_READONLY, configurado=False)
    url = montar_url_oauth_google(
        client_id=client_id,
        redirect_uri=settings.google_calendar_redirect_uri,
        state=estado_oauth.emitir(estudante_id),
        login_hint=login_hint,
    )
    return AgendaOAuthUrlOut(url=url, escopo=GOOGLE_CALENDAR_SCOPE_READONLY, configurado=True)


def obter_status_agenda(repo: RepositorioEstudante, estudante_id: str) -> AgendaStatusOut:
    """Informa o estado da conexão somente leitura sem nunca retornar tokens."""
    cred = repo.obter_credencial_agenda(estudante_id)
    if cred is not None:
        return AgendaStatusOut(
            conectada=True,
            modo="somente_leitura",
            escopo=cred.escopo,
            calendar_id=cred.calendar_id,
            origem="banco",
        )
    if _token_env_liberado():
        return AgendaStatusOut(
            conectada=True,
            modo="somente_leitura",
            escopo=GOOGLE_CALENDAR_SCOPE_READONLY,
            calendar_id=settings.google_calendar_id.strip() or "primary",
            origem="env",
        )
    return AgendaStatusOut(
        conectada=False,
        modo="somente_leitura",
        escopo=GOOGLE_CALENDAR_SCOPE_READONLY,
        calendar_id=settings.google_calendar_id.strip() or "primary",
        origem="nenhuma",
    )


def conectar_calendarpit(jornada: ServicoJornada, estudante_id: str, token: str, dados: ConectarCalendarPitIn) -> None:
    if not settings.calendarpit_origin.strip():
        raise FalhaJornada(503, "CALENDARPIT_DESABILITADO", "CalendarPit está desabilitado.")
    estudante = jornada.carregar_titular(estudante_id, token)
    jornada.conectar_calendarpit(estudante, dados, token)


def desconectar_agenda_escrita(jornada: ServicoJornada, estudante_id: str, token: str) -> None:
    jornada.desconectar_agenda(jornada.carregar_titular(estudante_id, token))


def obter_status_agenda_escrita(estudante_id: str, jornada: ServicoJornada) -> AgendaEscritaStatusOut:
    escrita = jornada.repositorio.obter_credencial_escrita(estudante_id)
    return AgendaEscritaStatusOut(
        escrita_conectada=escrita is not None,
        provedor_escrita=escrita.provedor if escrita else "nenhum",
        calendarpit_disponivel=bool(settings.calendarpit_origin.strip()),
        calendar_id=escrita.calendar_id if escrita else "",
    )


def conectar_agenda_somente_leitura(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: AgendaConectarIn,
) -> AgendaStatusOut:
    """Salva o token OAuth somente leitura no banco do Research e marca a agenda como conectada."""
    cred = CredencialAgenda(
        estudante_id=estudante_id,
        access_token=dados.access_token.strip(),
        refresh_token=dados.refresh_token.strip() if dados.refresh_token else None,
        escopo=dados.escopo,
        calendar_id=dados.calendar_id.strip(),
        expira_em=dados.expira_em,
    )
    repo.salvar_credencial_agenda(cred)
    perfil = repo.obter_perfil(estudante_id)
    if perfil is not None and not perfil.agenda_conectada:
        repo.salvar_perfil(perfil.model_copy(update={"agenda_conectada": True}))
    return obter_status_agenda(repo, estudante_id)


def desconectar_agenda(repo: RepositorioEstudante, estudante_id: str) -> None:
    """Remove a credencial OAuth salva no banco e desmarca a conexão no perfil."""
    repo.remover_credencial_agenda(estudante_id)
    perfil = repo.obter_perfil(estudante_id)
    if perfil is not None and perfil.agenda_conectada:
        repo.salvar_perfil(perfil.model_copy(update={"agenda_conectada": False}))


def finalizar_oauth_agenda(
    repo: RepositorioEstudante,
    estudante_id: str,
    code: str,
    *,
    token_client: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
) -> AgendaStatusOut:
    """Troca o `code` OAuth pelo token `calendar.readonly`, salva no banco e devolve apenas o status."""
    client_id = settings.google_calendar_client_id.strip()
    client_secret = settings.google_calendar_client_secret.strip()
    if not client_id or not client_secret:
        raise RuntimeError("OAuth do Google Calendar não está configurado no servidor.")

    trocado = trocar_codigo_oauth_google(
        code=code,
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=settings.google_calendar_redirect_uri,
        token_client=token_client,
    )
    return conectar_agenda_somente_leitura(
        repo,
        estudante_id,
        AgendaConectarIn(
            access_token=trocado["access_token"],
            refresh_token=trocado["refresh_token"],
            escopo=trocado["escopo"],
            calendar_id=settings.google_calendar_id.strip() or "primary",
            expira_em=trocado["expira_em"],
        ),
    )


# ---------------------------------------------------------------- Confirmação do plano
def confirmar_plano(
    repo: RepositorioEstudante, estudante_id: str, dados: ConfirmarPlanoIn, *,
    provedor_agenda: ProvedorAgenda | None = None, jornada: ServicoJornada | None = None,
    token: str | None = None,
) -> ConfirmarPlanoOut:
    if dados.sincronizar_agenda and dados.aprovacao_humana_explicita is not True:
        raise FalhaJornada(422, "APROVACAO_OBRIGATORIA", "Confirme explicitamente a escrita na agenda.")
    registros = RepositorioFluxoAgenda(jornada.repositorio, estudante_id) if jornada is not None else None
    chave = dados.client_request_id
    if chave and registros:
        try:
            digest, anterior = agenda_escrita.reservar_confirmacao(registros, dados)
        except ContaIndisponivelError:
            raise FalhaJornada(403, "CONTA_INDISPONIVEL", "Conta ativa e consentimento LGPD obrigatórios.") from None
        if anterior is not None:
            return anterior

    try:
        salvo, enviada = _salvar_plano_local(repo, estudante_id, dados, provedor_agenda=provedor_agenda)
    except Exception:
        if chave and registros:
            registros.remover_reserva(chave)
        raise
    resposta = ConfirmarPlanoOut(
        semana_inicio=salvo.semana_inicio, blocos_salvos=len(salvo.proposta.blocos), confirmado_em=salvo.confirmado_em,
    )
    if dados.sincronizar_agenda:
        resposta.sincronizacao_status = "erro"
        resposta.sincronizacao_mensagem = "O plano foi salvo. Não foi possível sincronizar a agenda."
        if chave and registros:
            registros.salvar("confirmacao", chave, {"digest": digest, "resposta": resposta.model_dump(mode="json")}, substituir=True)
        if jornada is not None and registros is not None:
            resposta = agenda_escrita.sincronizar_confirmacao(
                jornada, registros, enviada, dados, resposta, salva=salvo.proposta, token=token)
    if chave and registros:
        registros.salvar("confirmacao", chave, {"digest": digest, "resposta": resposta.model_dump(mode="json")}, substituir=True)
    return resposta


def _salvar_plano_local(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: ConfirmarPlanoIn,
    *,
    provedor_agenda: ProvedorAgenda | None = None,
) -> tuple[PlanoConfirmado, PropostaGrade]:
    """Devolve o plano gravado, com as sessões mantidas da semana, e a proposta que o estudante aprovou."""
    if dados.proposta is not None:
        proposta = dados.proposta.model_copy(update={"estudante_id": estudante_id})
    else:
        semana = dados.semana_inicio or _segunda_da_semana()
        perfil = repo.obter_perfil(estudante_id) or PerfilEstudante(estudante_id=estudante_id)
        agenda = resolver_provedor_agenda(
            repo,
            estudante_id,
            perfil,
            semana,
            provedor_agenda=provedor_agenda,
        )
        research = AgenteResearch(repositorio=repo, provedor_agenda=agenda)
        agora = datetime.now()
        filtrar = (lambda ctx: _de_agora_em_diante(ctx, agora)) if _semana_corrente(semana, agora.date()) else None
        resultado = _executar(
            repo, estudante_id, semana, maestro_padrao(research=research, usar_llm=False), agenda,
            hoje=agora.date(), filtrar_contexto=filtrar,
        )
        if not resultado.aprovado or resultado.proposta is None:
            raise FalhaJornada(422, "PLANO_REPROVADO", "Não foi possível validar o plano.")
        proposta = resultado.proposta

    if dados.sincronizar_agenda:
        proposta = agenda_escrita.com_ocorrencias(proposta, estudante_id)
    # A prévia da agenda foi assinada sobre a proposta enviada, sem as sessões que o servidor mantém
    completa = _manter_sessoes_passadas(repo, estudante_id, proposta, date.today())
    if dados.sincronizar_agenda:
        completa = agenda_escrita.com_ocorrencias(completa, estudante_id)
    return repo.salvar_plano_confirmado(completa), proposta


def _manter_sessoes_passadas(repo: RepositorioEstudante, estudante_id: str, proposta, hoje: date):
    """Trocar o plano no meio da semana não apaga o que já passou nem a sessão que o estudante concluiu."""
    if not _semana_corrente(proposta.semana_inicio, hoje):
        return proposta
    anterior = repo.obter_plano_confirmado(estudante_id, semana_inicio=proposta.semana_inicio)
    if anterior is None:
        return proposta
    feitas = _ocorrencias_concluidas(repo, estudante_id)
    ids = {b.id for b in proposta.blocos}
    mantidos = [
        b.model_copy(update={"id": f"{b.id}-ant"}) if b.id in ids else b
        for b in anterior.proposta.blocos
        if (b.dia < hoje or b.bloco_ocorrencia_id in feitas)
        and not any(n.dia == b.dia and n.inicio < b.fim and b.inicio < n.fim for n in proposta.blocos)
    ]
    if not mantidos:
        return proposta
    return proposta.model_copy(
        update={"blocos": sorted(mantidos + proposta.blocos, key=lambda b: (b.dia, b.inicio))})


def _ocorrencias_concluidas(repo: RepositorioEstudante, estudante_id: str) -> set[str]:
    return {s.bloco_ocorrencia_id for s in repo.listar_historico_estudo(estudante_id)
            if s.concluido and s.bloco_ocorrencia_id}


def obter_plano_confirmado(
    repo: RepositorioEstudante,
    estudante_id: str,
    *,
    semana_inicio: date | None = None,
) -> PlanoConfirmado | None:
    return repo.obter_plano_confirmado(estudante_id, semana_inicio=semana_inicio)


# ---------------------------------------------------------------- Plano pelo Maestro ([8.6]) e recálculo ([8.7])
def _research(repo: RepositorioEstudante, estudante_id: str, semana: date,
              provedor_agenda: ProvedorAgenda | None) -> AgenteResearch:
    perfil = repo.obter_perfil(estudante_id) or PerfilEstudante(estudante_id=estudante_id)
    agenda = resolver_provedor_agenda(repo, estudante_id, perfil, semana, provedor_agenda=provedor_agenda)
    return AgenteResearch(repositorio=repo, provedor_agenda=agenda)


def _escalas(repo: RepositorioEstudante, estudante_id: str, *, semana: date, hoje: date) -> dict | None:
    ultimo = repo.obter_ultimo_checkin(estudante_id)
    if ultimo is None:
        return None
    data_ref = ultimo.data_referencia
    if data_ref != hoje and not semana <= data_ref <= semana + timedelta(days=6):
        return None
    return {"humor": ultimo.humor, "qualidade_sono": ultimo.qualidade_sono, "fadiga": ultimo.fadiga}


def _plano_out(r) -> PlanoOut:
    from dataclasses import asdict

    return PlanoOut(
        veredito=r.veredito, resposta_bloqueio=r.veredito.resposta_bloqueio, aprovado=r.aprovado,
        diretiva=r.diretiva, proposta=r.proposta, validacao=r.validacao, mensagem=r.mensagem,
        iteracoes=r.iteracoes, rastro=[asdict(e) for e in r.rastro],
    )


def _executar(repo, estudante_id, semana, maestro, provedor_agenda, *, hoje: date, **kw):
    if getattr(maestro, "research", None) is None:
        maestro.research = _research(repo, estudante_id, semana, provedor_agenda)
    r = maestro.planejar(estudante_id, semana, escalas=_escalas(repo, estudante_id, semana=semana, hoje=hoje), **kw)
    _logar_rastro(r)
    return r


def _logar_rastro(r) -> None:
    """Um log por etapa do Maestro ([11.1]); o `request_id` da requisição entra pelo formato JSON de app/core/logs."""
    diretiva = getattr(r, "diretiva", None)
    rota = getattr(diretiva, "rota", None)
    for e in getattr(r, "rastro", None) or []:
        logger.info("etapa", extra={"agente": e.agente, "acao": e.acao, "duracao_s": round(e.segundos, 4), "rota": rota})
    proposta = getattr(r, "proposta", None)
    logger.info("plano", extra={"rota": rota, "aprovado": bool(getattr(r, "aprovado", False)),
                                "iteracoes": getattr(r, "iteracoes", 0),
                                "blocos": len(proposta.blocos) if proposta is not None else 0})


def _agenda_previa(repo, estudante_id, semana, jornada, provedor_agenda, *, token: str | None = None):
    ocupados, observacao = agenda_escrita.observar_previa(jornada, estudante_id, semana, token=token)
    if observacao is None:
        return provedor_agenda, None
    perfil = repo.obter_perfil(estudante_id) or PerfilEstudante(estudante_id=estudante_id)
    dias = dias_da_semana(semana, num_dias=7)
    return AgendaLocal(
        ocupados=ocupados,
        expediente_estudo=(perfil.expediente_inicio, perfil.expediente_fim),
        sono=expandir_janelas_sono(dias, perfil.sono.inicio, perfil.sono.fim),
        refeicoes=expandir_janelas_refeicoes(
            dias, almoco=perfil.refeicoes.almoco, jantar=perfil.refeicoes.jantar,
            cafe=perfil.refeicoes.cafe if perfil.refeicoes.incluir_cafe else None,
            duracao_min=perfil.refeicoes.duracao_min,
        ),
    ), observacao


def gerar_plano(repo: RepositorioEstudante, estudante_id: str, dados: PlanoIn, *, maestro,
                provedor_agenda: ProvedorAgenda | None = None, agora: datetime | None = None,
                jornada: ServicoJornada | None = None, token: str | None = None) -> PlanoOut:
    """Monta o plano da semana pelo Maestro. Não grava nada: confirmar é `POST /fluxo/confirmar`."""
    agora = agora or datetime.now()
    hoje = agora.date()
    semana = dados.semana_inicio or _segunda_da_semana(hoje)
    filtrar = (lambda ctx: _de_agora_em_diante(ctx, agora)) if _semana_corrente(semana, hoje) else None
    agenda, observacao = _agenda_previa(repo, estudante_id, semana, jornada, provedor_agenda, token=token)
    r = _executar(repo, estudante_id, semana, maestro, agenda, hoje=hoje, pedido=dados.pedido,
                  filtrar_contexto=filtrar)
    return agenda_escrita.registrar_previa(jornada, estudante_id, _plano_out(r), observacao)


def _semana_corrente(semana: date, hoje: date) -> bool:
    return semana <= hoje <= semana + timedelta(days=6)


def _de_agora_em_diante(ctx: ContextoEstudante, agora: datetime) -> ContextoEstudante:
    """Corta as janelas livres que já passaram: ninguém estuda na segunda-feira um plano pedido na quinta."""
    livres = []
    for janela in ctx.livres:
        if janela.dia < agora.date():
            continue
        if janela.dia == agora.date():
            minuto = math.ceil((agora.hour * 60 + agora.minute) / PASSO_INICIO_MIN) * PASSO_INICIO_MIN
            if minuto >= 24 * 60 or time(minuto // 60, minuto % 60) >= janela.fim:
                continue
            janela = janela.model_copy(update={"inicio": max(janela.inicio, time(minuto // 60, minuto % 60))})
        livres.append(janela)
    return ctx.model_copy(update={"livres": livres})


def _sem_horarios(ctx: ContextoEstudante, blocos: list, *, incluir_pausa: bool = False) -> ContextoEstudante:
    """Tira das janelas livres o horário de blocos que não podem receber outra sessão (adiados ou já concluídos)."""
    livres = list(ctx.livres)
    for b in blocos:
        fim = b.fim
        if incluir_pausa and b.pausa_min:
            retorno = datetime.combine(b.dia, b.fim) + timedelta(minutes=b.pausa_min)
            fim = retorno.time() if retorno.date() == b.dia else time.max
        restantes = []
        for janela in livres:
            if janela.dia != b.dia or janela.fim <= b.inicio or fim <= janela.inicio:
                restantes.append(janela)
                continue
            if janela.inicio < b.inicio:
                restantes.append(janela.model_copy(update={"fim": b.inicio}))
            if fim < janela.fim:
                restantes.append(janela.model_copy(update={"inicio": fim}))
        livres = restantes
    return ctx.model_copy(update={"livres": livres})


def _descontar_cumpridas(ctx: ContextoEstudante, cumpridas: list) -> ContextoEstudante:
    """Tira de cada material o que já foi estudado nas sessões cumpridas; material concluído sai do contexto."""
    feito: dict[str, int] = {}
    for b in cumpridas:
        feito[b.material_id] = feito.get(b.material_id, 0) + b.foco_min
    materiais = []
    for m in ctx.materiais:
        horas = round(m.horas_estimadas - feito.get(m.id, 0) / 60, 2)
        if horas > 0:
            materiais.append(m.model_copy(update={"horas_estimadas": horas}))
    return ctx.model_copy(update={"materiais": materiais})


def _rotulo(b) -> str:
    return f"{b.disciplina} em {b.dia:%d/%m} às {b.inicio:%H:%M}"


def descrever_mudancas(atual, nova, *, motivo: str, n_perdidas: int, diretiva,
                       titulos: dict[str, str] | None = None, checkin_registrado: bool = False) -> list[str]:
    """O que mudou entre o plano confirmado e a proposta, e por quê, em frases curtas."""
    mudancas = []
    if checkin_registrado and diretiva is not None and diretiva.rota == "reducao_danos":
        mudancas.append("O recálculo considera o cansaço indicado no seu check-in.")
    elif checkin_registrado and motivo == "checkin":
        mudancas.append("O plano foi refeito com o seu check-in mais recente.")
    if motivo == "sessoes_nao_cumpridas" and n_perdidas:
        sessoes = "sessão não cumprida" if n_perdidas == 1 else "sessões não cumpridas"
        mudancas.append(f"Com {n_perdidas} {sessoes}, a proposta reorganiza os dias restantes a partir de hoje.")
    if nova is None:
        return mudancas
    if atual is None:
        mudancas.append("Você ainda não tinha plano confirmado nesta semana.")
        return mudancas
    chave = lambda b: (b.material_id, b.dia, b.inicio)  # noqa: E731
    antes, depois = {chave(b): b for b in atual.blocos}, {chave(b): b for b in nova.blocos}
    saiu = [antes[k] for k in antes.keys() - depois.keys()]
    entrou = [depois[k] for k in depois.keys() - antes.keys()]
    if saiu:
        mudancas.append(f"Saíram {len(saiu)} bloco(s): " + "; ".join(_rotulo(b) for b in sorted(saiu, key=chave)[:5])
                        + ("…" if len(saiu) > 5 else ""))
    if entrou:
        mudancas.append(f"Entraram {len(entrou)} bloco(s): "
                        + "; ".join(_rotulo(b) for b in sorted(entrou, key=chave)[:5]) + ("…" if len(entrou) > 5 else ""))
    novos_fora = set(nova.fora_da_grade) - set(atual.fora_da_grade)
    if novos_fora:
        mudancas.append(f"Ficaram para depois: {', '.join(sorted((titulos or {}).get(m, m) for m in novos_fora))}.")
    alterou_duracao = any(
        (antes[k].fim, antes[k].foco_min, antes[k].pausa_min) !=
        (depois[k].fim, depois[k].foco_min, depois[k].pausa_min)
        for k in antes.keys() & depois.keys()
    )
    if saiu or entrou or alterou_duracao:
        mudancas.append(f"Antes: {resumo_grade(atual)}. Proposta: {resumo_grade(nova)}.")
    elif not novos_fora:
        mudancas.append(SEM_MUDANCA)
    return mudancas


def recalcular_plano(repo: RepositorioEstudante, estudante_id: str, dados: RecalcularIn, *, maestro,
                     provedor_agenda: ProvedorAgenda | None = None, hoje: date | None = None,
                     jornada: ServicoJornada | None = None,
                     token: str | None = None) -> RecalculoOut:
    """Proposta de novo plano; o confirmado só muda se o estudante confirmar a proposta depois."""
    agora = None if hoje else datetime.now()
    hoje = hoje or agora.date()
    semana = dados.semana_inicio or _segunda_da_semana(hoje)
    salvo = repo.obter_plano_confirmado(estudante_id, semana_inicio=semana)
    atual = salvo.proposta if salvo else None

    corrente = _semana_corrente(semana, hoje)
    feitas = _ocorrencias_concluidas(repo, estudante_id) if atual else set()
    blocos = atual.blocos if atual else []
    # Sai da conta o que já passou e o que foi concluído hoje ou adiantado
    encerrados = [b for b in blocos if b.dia < hoje or b.bloco_ocorrencia_id in feitas] if corrente else []
    cumpridas = [b for b in encerrados if b.id not in dados.sessoes_nao_cumpridas]
    # Bloqueia o horário original da adiada, mas só quem estudou precisa da pausa.
    adiadas = [b for b in blocos if b.dia >= hoje and b.id in dados.sessoes_nao_cumpridas]
    preservadas = [b for b in cumpridas if b.dia >= hoje]

    def filtrar(ctx):  # o que passou não volta, e o que já foi estudado não entra de novo
        if corrente or dados.motivo == "sessoes_nao_cumpridas":
            ctx = ctx.model_copy(update={"livres": [j for j in ctx.livres if j.dia >= hoje]})
        ctx = _sem_horarios(ctx, adiadas)
        ctx = _sem_horarios(ctx, preservadas, incluir_pausa=True)
        if not corrente:
            return ctx
        if agora is not None:
            ctx = _de_agora_em_diante(ctx, agora)
        return _descontar_cumpridas(ctx, cumpridas)

    agenda, observacao = _agenda_previa(repo, estudante_id, semana, jornada, provedor_agenda, token=token)
    r = _executar(repo, estudante_id, semana, maestro, agenda, hoje=hoje,
                  rota="reajustar", filtrar_contexto=filtrar)
    plano = agenda_escrita.registrar_previa(jornada, estudante_id, _plano_out(r), observacao)
    # Compara só o que ainda dá para mudar: sessão passada ou concluída não "saiu" do plano
    comparavel = atual.model_copy(update={"blocos": [b for b in blocos if b not in encerrados]}) if encerrados else atual
    titulos = {m.id: m.titulo for m in r.contexto.materiais} if r.contexto else {}
    mudancas = descrever_mudancas(comparavel, r.proposta, motivo=dados.motivo,
                                  n_perdidas=len(dados.sessoes_nao_cumpridas), diretiva=r.diretiva, titulos=titulos,
                                  checkin_registrado=bool(r.contexto and r.contexto.checkin_registrado))
    return RecalculoOut(plano=plano, mudancas=mudancas, plano_atual=atual, mudou=SEM_MUDANCA not in mudancas)


# ---------------------------------------------------------------- Histórico de sessões ([19.1])
def listar_historico(
    repo: RepositorioEstudante,
    estudante_id: str,
    *,
    semana_inicio: date | None = None,
) -> list[RegistroHistoricoEstudo]:
    """Lista sessões concluídas/registradas do estudante, com filtro opcional por semana (7 dias)."""
    itens = repo.listar_historico_estudo(estudante_id)
    if semana_inicio is None:
        return itens
    fim = semana_inicio + timedelta(days=6)
    return [s for s in itens if semana_inicio <= s.dia <= fim]


def concluir_sessao(
    repo: RepositorioEstudante,
    estudante_id: str,
    dados: SessaoConcluirIn,
) -> RegistroHistoricoEstudo:
    """Registra uma sessão de estudo concluída em `app.historico_estudo`.

    Concluir de novo o mesmo bloco (clique repetido, duas abas) atualiza o registro em vez de criar outro.
    """
    ocorrencia = (dados.bloco_ocorrencia_id or "").strip()
    repetida = next((s.id for s in repo.listar_historico_estudo(estudante_id)
                     if ocorrencia and s.bloco_ocorrencia_id == ocorrencia), None)
    sessao = RegistroHistoricoEstudo(
        id=repetida or (dados.id or f"ses-{uuid4().hex[:8]}").strip(),
        estudante_id=estudante_id,
        material_id=dados.material_id.strip(),
        dia=dados.dia or date.today(),
        minutos_estudados=dados.minutos_estudados,
        planejado_min=dados.planejado_min,
        bloco_ocorrencia_id=dados.bloco_ocorrencia_id.strip() if dados.bloco_ocorrencia_id else None,
        tecnica=dados.tecnica.strip(),
        concluido=dados.concluido,
    )
    return repo.registrar_sessao_estudo(sessao)


# ---------------------------------------------------------------- Metas semanais ([19.1])
def listar_metas(repo: RepositorioEstudante, estudante_id: str) -> list[MetaEstudo]:
    return repo.listar_metas(estudante_id)


def criar_meta(repo: RepositorioEstudante, estudante_id: str, dados: MetaCreateIn) -> MetaEstudo:
    novo_id = (dados.id or f"meta-{uuid4().hex[:8]}").strip()
    if any(m.id == novo_id for m in repo.listar_metas(estudante_id)):
        raise ValueError(f"já existe uma meta com id {novo_id!r}")
    meta = MetaEstudo(
        id=novo_id,
        estudante_id=estudante_id,
        titulo=dados.titulo.strip(),
        horas_semanais_meta=dados.horas_semanais_meta,
        prazo_final=dados.prazo_final,
        prioridade=dados.prioridade,
        concluida=dados.concluida,
    )
    return repo.salvar_meta(meta)


def atualizar_meta(
    repo: RepositorioEstudante,
    estudante_id: str,
    meta_id: str,
    dados: MetaUpdateIn,
) -> MetaEstudo | None:
    if not any(m.id == meta_id for m in repo.listar_metas(estudante_id)):
        return None
    meta = MetaEstudo(
        id=meta_id,
        estudante_id=estudante_id,
        titulo=dados.titulo.strip(),
        horas_semanais_meta=dados.horas_semanais_meta,
        prazo_final=dados.prazo_final,
        prioridade=dados.prioridade,
        concluida=dados.concluida,
    )
    return repo.salvar_meta(meta)


def remover_meta(repo: RepositorioEstudante, estudante_id: str, meta_id: str) -> bool:
    return repo.remover_meta(estudante_id, meta_id)


# ---------------------------------------------------------------- Resumo semanal de bem-estar ([19.1])
_ROTULOS_DIAS: tuple[str, ...] = ("seg", "ter", "qua", "qui", "sex", "sab", "dom")


def _meta_sono_horas(perfil: PerfilEstudante | None) -> float:
    if perfil is None:
        return 8.0
    inicio_min = perfil.sono.inicio.hour * 60 + perfil.sono.inicio.minute
    fim_min = perfil.sono.fim.hour * 60 + perfil.sono.fim.minute
    duracao_min = (fim_min - inicio_min) % (24 * 60)
    if duracao_min <= 0:
        return 8.0
    return round(duracao_min / 60.0, 2)


def _checkins_por_dia(checkins: list[RegistroCheckIn], inicio: date, fim: date) -> dict[date, RegistroCheckIn]:
    # `listar_checkins` vem do mais recente para o mais antigo: o primeiro de cada dia prevalece.
    mapa: dict[date, RegistroCheckIn] = {}
    for reg in checkins:
        if inicio <= reg.data_referencia <= fim and reg.data_referencia not in mapa:
            mapa[reg.data_referencia] = reg
    return mapa


def _media(valores: list[float]) -> float | None:
    if not valores:
        return None
    return round(sum(valores) / len(valores), 2)


def _delta_float(atual: float | None, anterior: float | None) -> float | None:
    if atual is None or anterior is None:
        return None
    return round(atual - anterior, 2)


def _montar_leitura_bem_estar(
    *,
    total_checkins: int,
    sono_medio_h: float | None,
    meta_sono_h: float,
    noites_abaixo_meta: int,
    energia_media: float | None,
    estresse_medio: float | None,
    sessoes_concluidas: int,
    sessoes_planejadas: int,
) -> LeituraBemEstarOut:
    if total_checkins == 0 and sessoes_concluidas == 0:
        return LeituraBemEstarOut(
            resumo="Ainda não há check-ins nem sessões registradas nesta semana.",
            funcionou=[],
            pesou=[],
            ajustar=["Registre o check-in diário para acompanhar sono, energia e estresse ao longo da semana."],
        )

    partes_resumo: list[str] = []
    if total_checkins > 0 and sono_medio_h is not None and energia_media is not None and estresse_medio is not None:
        partes_resumo.append(
            f"{total_checkins} check-in(s) na semana: sono médio de {sono_medio_h:.1f}h "
            f"(meta {meta_sono_h:.1f}h), energia {energia_media:.1f}/5 e estresse {estresse_medio:.1f}/5."
        )
    else:
        partes_resumo.append("Nenhum check-in registrado nesta semana.")
    if sessoes_planejadas > 0:
        partes_resumo.append(f"{sessoes_concluidas} de {sessoes_planejadas} sessões planejadas concluídas.")
    elif sessoes_concluidas > 0:
        partes_resumo.append(f"{sessoes_concluidas} sessão(ões) de estudo concluída(s).")

    funcionou: list[str] = []
    pesou: list[str] = []
    ajustar: list[str] = []

    if sono_medio_h is not None:
        if sono_medio_h >= meta_sono_h:
            funcionou.append(f"Sono médio ({sono_medio_h:.1f}h) dentro da meta de {meta_sono_h:.1f}h.")
        else:
            pesou.append(
                f"Sono médio ({sono_medio_h:.1f}h) abaixo da meta ({meta_sono_h:.1f}h) em {noites_abaixo_meta} noite(s)."
            )
            ajustar.append("Proteja o horário de dormir e evite blocos de alta carga na hora antes do sono.")

    if energia_media is not None:
        if energia_media >= 3.5:
            funcionou.append(f"Boa energia média ao longo da semana ({energia_media:.1f}/5).")
        elif energia_media <= 2.5:
            pesou.append(f"Energia média baixa ({energia_media:.1f}/5).")
            ajustar.append("Reduza a duração dos blocos e priorize tarefas de baixa carga nos dias mais cansativos.")

    if estresse_medio is not None:
        if estresse_medio <= 2.5:
            funcionou.append(f"Estresse sob controle ({estresse_medio:.1f}/5).")
        elif estresse_medio >= 3.5:
            pesou.append(f"Estresse elevado na semana ({estresse_medio:.1f}/5).")
            ajustar.append("Inclua pausas maiores entre blocos e recalcule o plano se a carga apertar.")

    if sessoes_planejadas > 0:
        taxa = sessoes_concluidas / sessoes_planejadas
        if taxa >= 0.7:
            funcionou.append(f"Boa aderência ao plano ({sessoes_concluidas}/{sessoes_planejadas} sessões concluídas).")
        elif sessoes_concluidas == 0:
            pesou.append("Nenhuma sessão do plano semanal foi concluída até o momento.")
            ajustar.append("Quebre os próximos blocos em sessões curtas para retomar o ritmo.")
        else:
            pesou.append(f"Ritmo abaixo do planejado ({sessoes_concluidas}/{sessoes_planejadas} sessões).")
            ajustar.append("Use o recálculo do plano para redistribuir os blocos restantes na semana.")
    elif sessoes_concluidas > 0:
        funcionou.append(f"{sessoes_concluidas} sessão(ões) concluída(s) registradas no histórico.")

    if total_checkins < 4:
        ajustar.append("Registre mais check-ins diários para aumentar a precisão do acompanhamento semanal.")

    return LeituraBemEstarOut(
        resumo=" ".join(partes_resumo),
        funcionou=funcionou,
        pesou=pesou,
        ajustar=ajustar,
    )


def resumo_bem_estar(
    repo: RepositorioEstudante,
    estudante_id: str,
    *,
    semana_inicio: date | None = None,
) -> ResumoBemEstarOut:
    """Agrega KPIs, deltas frente à semana anterior, série de 7 dias e leitura semanal determinística."""
    base = semana_inicio or date.today()
    segunda = _segunda_da_semana(base)
    domingo = segunda + timedelta(days=6)
    segunda_ant = segunda - timedelta(days=7)
    domingo_ant = segunda - timedelta(days=1)

    perfil = repo.obter_perfil(estudante_id)
    meta_sono_h = _meta_sono_horas(perfil)

    checkins = repo.listar_checkins(estudante_id, limite=200)
    atuais = _checkins_por_dia(checkins, segunda, domingo)
    anteriores = _checkins_por_dia(checkins, segunda_ant, domingo_ant)

    historico = repo.listar_historico_estudo(estudante_id)
    hist_atual = [s for s in historico if segunda <= s.dia <= domingo]
    hist_anterior = [s for s in historico if segunda_ant <= s.dia <= domingo_ant]

    sono_medio = _media([r.checkin.horas_sono for r in atuais.values()])
    sono_medio_ant = _media([r.checkin.horas_sono for r in anteriores.values()])
    noites_abaixo = sum(1 for r in atuais.values() if r.checkin.horas_sono < meta_sono_h)
    noites_abaixo_ant = sum(1 for r in anteriores.values() if r.checkin.horas_sono < meta_sono_h)
    energia_media = _media([float(r.checkin.energia) for r in atuais.values()])
    energia_media_ant = _media([float(r.checkin.energia) for r in anteriores.values()])
    estresse_media = _media([float(r.checkin.estresse) for r in atuais.values()])
    estresse_media_ant = _media([float(r.checkin.estresse) for r in anteriores.values()])

    sessoes_concluidas = sum(1 for s in hist_atual if s.concluido)
    sessoes_concluidas_ant = sum(1 for s in hist_anterior if s.concluido)
    tem_semana_anterior = bool(anteriores or hist_anterior)

    plano = repo.obter_plano_confirmado(estudante_id, semana_inicio=segunda)
    sessoes_planejadas = len(plano.proposta.blocos) if plano is not None else 0

    dias_out: list[DiaBemEstarOut] = []
    for offset in range(7):
        dia = segunda + timedelta(days=offset)
        reg = atuais.get(dia)
        sess_dia = [s for s in hist_atual if s.dia == dia]
        dias_out.append(
            DiaBemEstarOut(
                dia=dia,
                dia_semana=_ROTULOS_DIAS[offset],  # type: ignore[arg-type]
                horas_sono=reg.checkin.horas_sono if reg else None,
                energia=reg.checkin.energia if reg else None,
                estresse=reg.checkin.estresse if reg else None,
                humor=reg.humor if reg else None,
                qualidade_sono=reg.qualidade_sono if reg else None,
                fadiga=reg.fadiga if reg else None,
                indice_capacidade=reg.indice_capacidade if reg else None,
                sessoes_concluidas=sum(1 for s in sess_dia if s.concluido),
                minutos_estudados=sum(s.minutos_estudados for s in sess_dia),
            )
        )

    leitura = _montar_leitura_bem_estar(
        total_checkins=len(atuais),
        sono_medio_h=sono_medio,
        meta_sono_h=meta_sono_h,
        noites_abaixo_meta=noites_abaixo,
        energia_media=energia_media,
        estresse_medio=estresse_media,
        sessoes_concluidas=sessoes_concluidas,
        sessoes_planejadas=sessoes_planejadas,
    )

    return ResumoBemEstarOut(
        semana_inicio=segunda,
        semana_fim=domingo,
        sono_medio_h=sono_medio,
        delta_sono_medio_h=_delta_float(sono_medio, sono_medio_ant),
        noites_abaixo_meta=noites_abaixo,
        delta_noites_abaixo_meta=(noites_abaixo - noites_abaixo_ant) if anteriores else None,
        meta_sono_h=meta_sono_h,
        energia_media=energia_media,
        delta_energia_media=_delta_float(energia_media, energia_media_ant),
        estresse_medio=estresse_media,
        delta_estresse_medio=_delta_float(estresse_media, estresse_media_ant),
        sessoes_concluidas=sessoes_concluidas,
        delta_sessoes_concluidas=(sessoes_concluidas - sessoes_concluidas_ant) if tem_semana_anterior else None,
        sessoes_planejadas=sessoes_planejadas,
        total_checkins=len(atuais),
        dias=dias_out,
        leitura=leitura,
    )
