"""Camada de apresentação: rotas HTTP de perfil/onboarding, check-in e CRUD de materiais."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from app.core import cifra
from app.core.config import settings
from app.modules.agentes.contratos import ContextoEstudante, Material, ProvedorAgenda
from app.modules.agentes.research.agenda import ErroAgenda
from app.modules.conta import service as conta_service
from app.modules.conta.repositorio import RepositorioContas
from app.modules.conta.sessao import token_do_header
from app.modules.jornada.schemas import ConectarCalendarPitIn
from app.modules.jornada.service import FalhaJornada, ServicoJornada
from app.modules.estudante.modelos import (
    CompromissoFixo,
    MetaEstudo,
    PerfilEstudante,
    PlanoConfirmado,
    RegistroCheckIn,
    RegistroHistoricoEstudo,
)
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.maestro.service import registrar_plano
from app.modules.maestro.sessao import RepositorioSessao
from app.dependencias import (
    get_estudante_id,
    get_maestro,
    get_oauth_token_client,
    get_provedor_agenda,
    get_repositorio_contas,
    get_repositorio_estudante,
    get_repositorio_sessao,
    get_repositorio_vetorial,
    obter_token,
    servico_da_requisicao,
)

from . import estado_oauth, oauth_escrita, service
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
    EntradaOnboardingIn,
    MateriaisLoteIn,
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

router = APIRouter(prefix="/fluxo", tags=["fluxo"])
logger = logging.getLogger(__name__)



def _erro_repositorio_vetorial(exc: Exception) -> HTTPException:
    logger.error("Falha ao apagar os trechos do upload %s no pgvector", exc, exc_info=exc.__cause__)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Não foi possível apagar o conteúdo do material agora. Nada foi removido; tente de novo.",
    )



# Quem é o estudante: pela sessão ([8.2]); ver app/modules/conta/sessao.py
# ---------------------------------------------------------------- Perfil e Onboarding
@router.post("/contexto", response_model=ContextoEstudante)
def criar_contexto_onboarding(
    dados: EntradaOnboardingIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    provedor_agenda: ProvedorAgenda | None = Depends(get_provedor_agenda),
):
    """Salva o perfil circadiano do onboarding e devolve o `ContextoEstudante` completo."""
    return service.salvar_onboarding(repo, estudante_id, dados, provedor_agenda=provedor_agenda)


@router.get("/perfil", response_model=PerfilEstudante)
def obter_perfil(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Consulta o perfil circadiano salvo (cronotipo, janela de sono e refeições)."""
    perfil = service.obter_perfil(repo, estudante_id)
    if perfil is None:
        raise HTTPException(status_code=404, detail=f"Perfil não encontrado para {estudante_id!r}.")
    return perfil


@router.put("/perfil", response_model=PerfilEstudante)
def salvar_perfil(
    dados: PerfilIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Cria ou atualiza o perfil circadiano do estudante (cronotipo, sono e refeições)."""
    return service.atualizar_perfil(repo, estudante_id, dados)


# ---------------------------------------------------------------- Check-in diário
@router.post("/checkin", response_model=CheckInOut)
def registrar_checkin(
    dados: CheckInIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Registra o check-in diário (energia/fadiga, sono, estresse e humor) e devolve o índice de capacidade."""
    return service.registrar_checkin(repo, estudante_id, dados)


@router.get("/checkin/ultimo", response_model=RegistroCheckIn)
def obter_ultimo_checkin(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Devolve o check-in mais recente do estudante."""
    ultimo = service.obter_ultimo_checkin(repo, estudante_id)
    if ultimo is None:
        raise HTTPException(status_code=404, detail=f"Nenhum check-in registrado para {estudante_id!r}.")
    return ultimo


@router.get("/checkins", response_model=list[RegistroCheckIn])
def listar_checkins(
    limite: int = Query(default=30, ge=1, le=365),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista o histórico de check-ins do estudante, do mais recente para o mais antigo."""
    return service.listar_checkins(repo, estudante_id, limite=limite)


# ---------------------------------------------------------------- CRUD de Materiais
@router.get("/materiais", response_model=list[Material])
def listar_materiais(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista os materiais cadastrados do estudante."""
    return service.listar_materiais(repo, estudante_id)


@router.post("/materiais", response_model=list[Material])
def salvar_materiais_lote(
    dados: MateriaisLoteIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    repo_vetorial=Depends(get_repositorio_vetorial),
):
    """Sincroniza a lista completa de materiais enviada pela tela `/materiais`."""
    try:
        return service.substituir_materiais(repo, estudante_id, dados.materiais, repo_vetorial)
    except service.ErroApagarTrechos as exc:
        raise _erro_repositorio_vetorial(exc) from exc


@router.post("/materiais/itens", response_model=Material, status_code=status.HTTP_201_CREATED)
def criar_material(
    dados: MaterialCreateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Cria um novo material no acervo do estudante."""
    try:
        return service.criar_material(repo, estudante_id, dados)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/materiais/{material_id}", response_model=Material)
def atualizar_material(
    material_id: str,
    dados: MaterialUpdateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Atualiza disciplina, título, carga, horas estimadas, dificuldade e prazo de um material."""
    atualizado = service.atualizar_material(repo, estudante_id, material_id, dados)
    if atualizado is None:
        raise HTTPException(status_code=404, detail=f"Material {material_id!r} não encontrado.")
    return atualizado


@router.delete("/materiais/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_material(
    material_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    repo_vetorial=Depends(get_repositorio_vetorial),
):
    """Remove um material do acervo do estudante; se era o último do upload, o CASCADE remove os trechos no pgvector."""
    try:
        removido = service.remover_material(repo, estudante_id, material_id, repo_vetorial)
    except service.ErroApagarTrechos as exc:
        raise _erro_repositorio_vetorial(exc) from exc
    if not removido:
        raise HTTPException(status_code=404, detail=f"Material {material_id!r} não encontrado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- CRUD de Compromissos Fixos Recorrentes
@router.get("/compromissos", response_model=list[CompromissoFixo])
def listar_compromissos(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista os compromissos fixos recorrentes cadastrados do estudante."""
    return service.listar_compromissos(repo, estudante_id)


@router.post("/compromissos", response_model=CompromissoFixo, status_code=status.HTTP_201_CREATED)
def criar_compromisso(
    dados: CompromissoCreateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Cadastra um compromisso fixo recorrente (dias da semana, hora de início e término)."""
    try:
        return service.criar_compromisso(repo, estudante_id, dados)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/compromissos/{compromisso_id}", response_model=CompromissoFixo)
def atualizar_compromisso(
    compromisso_id: str,
    dados: CompromissoUpdateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Atualiza um compromisso fixo recorrente existente."""
    atualizado = service.atualizar_compromisso(repo, estudante_id, compromisso_id, dados)
    if atualizado is None:
        raise HTTPException(status_code=404, detail=f"Compromisso {compromisso_id!r} não encontrado.")
    return atualizado


@router.delete("/compromissos/{compromisso_id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_compromisso(
    compromisso_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Remove um compromisso fixo recorrente."""
    if not service.remover_compromisso(repo, estudante_id, compromisso_id):
        raise HTTPException(status_code=404, detail=f"Compromisso {compromisso_id!r} não encontrado.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Prazos (do dia e próximos 7 dias)
@router.get("/prazos/hoje", response_model=list[PrazoItemOut])
def prazos_do_dia(
    data_referencia: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista provas, entregas e metas com prazo exatamente no dia de referência."""
    return service.listar_prazos(repo, estudante_id, dias=0, data_referencia=data_referencia)


@router.get("/prazos/proximos", response_model=list[PrazoItemOut])
def prazos_proximos(
    dias: int = Query(default=7, ge=0, le=90),
    data_referencia: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista prazos dos próximos N dias (padrão: 7), ordenados da data mais próxima para a mais distante."""
    return service.listar_prazos(repo, estudante_id, dias=dias, data_referencia=data_referencia)


# ---------------------------------------------------------------- Google Calendar somente leitura (ADR-0007)
@router.get("/agenda/oauth-url", response_model=AgendaOAuthUrlOut)
def obter_url_oauth_agenda(
    login_hint: str | None = Query(default=None, max_length=200),
    estudante_id: str = Depends(get_estudante_id),
):
    """Devolve a URL OAuth 2.0 do Google Calendar (`calendar.readonly`) com `state` assinado para este estudante."""
    try:
        return service.obter_url_oauth_agenda(estudante_id, login_hint=login_hint)
    except cifra.ChaveAusente as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/agenda/callback", response_model=AgendaStatusOut)
def callback_oauth_agenda(
    request: Request,
    code: str | None = Query(default=None, min_length=1),
    error: str | None = Query(default=None, max_length=200),
    state: str | None = Query(default=None, max_length=500),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    token_client: Callable[[str, dict[str, str]], dict[str, Any]] | None = Depends(get_oauth_token_client),
):
    """Callback OAuth 2.0: troca `code` por token `calendar.readonly`, salva no banco e retorna só o status.

    O Google redireciona o navegador sem o token de sessão: o estudante vem do `state` assinado
    emitido por `/agenda/oauth-url` (validade curta e uso único, o que também barra CSRF).
    """
    origem_legada = settings.google_calendar_web_origin.strip().rstrip("/")
    origem_front = settings.frontend_url.strip().rstrip("/")
    usar_legado = bool(origem_legada)
    origem = origem_legada if usar_legado else origem_front
    destino = urlsplit(origem)
    navegador = (
        "text/html" in request.headers.get("accept", "")
        and origem in settings.cors_origins
        and destino.scheme in ("http", "https")
        and bool(destino.hostname)
        and not (destino.username or destino.password or destino.path or destino.query or destino.fragment)
    )

    def voltar(resultado: str) -> RedirectResponse:
        if usar_legado:
            url_volta = f"{origem}/onboarding?agenda={resultado}"
        else:
            status_cal = "conectado" if resultado == "conectada" else "negado"
            url_volta = f"{origem}/onboarding?passo=3&calendar={status_cal}"
        return RedirectResponse(
            url_volta,
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    if error and navegador:
        try:
            estado_oauth.consumir(state)
        except ValueError:
            return voltar("falha")
        return voltar("negada" if error == "access_denied" else "falha")
    if error:
        raise HTTPException(status_code=400, detail=f"Autorização Google OAuth cancelada ou negada ({error}).")
    if not code:
        if navegador:
            return voltar("falha")
        raise HTTPException(status_code=400, detail="Parâmetro 'code' ausente no callback OAuth.")
    try:
        estudante_id = estado_oauth.consumir(state)
        resultado = service.finalizar_oauth_agenda(repo, estudante_id, code, token_client=token_client)
    except ValueError as exc:
        if navegador:
            return voltar("falha")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        if navegador:
            return voltar("indisponivel")
        if isinstance(exc, ErroAgenda):
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return voltar("conectada") if navegador else resultado


@router.get("/agenda/status", response_model=AgendaStatusOut)
def status_agenda(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Status da conexão somente leitura (`calendar.readonly`) — nunca expõe tokens (RNF09)."""
    return service.obter_status_agenda(repo, estudante_id)


@router.get("/agenda/escrita/status", response_model=AgendaEscritaStatusOut)
def status_agenda_escrita(
    estudante_id: str = Depends(get_estudante_id),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    """Status da conexão de escrita (Google Calendar `calendar.events` ou CalendarPit)."""
    return service.obter_status_agenda_escrita(estudante_id, jornada)


_CABECALHOS_OAUTH = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


@router.get("/agenda/escrita/oauth-url", response_model=AgendaOAuthUrlOut)
def obter_url_escrita(
    response: Response,
    origem: oauth_escrita.Origem = "conta",
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    token: str = Depends(obter_token),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    _exigir_consentimento_plano(contas, estudante_id)
    url, cookie, seguro = oauth_escrita.iniciar(jornada, token, origem)
    response.set_cookie(oauth_escrita.COOKIE, cookie, max_age=600, path=settings.caminho_publico(oauth_escrita.CAMINHO_CALLBACK),
                        httponly=True, secure=seguro, samesite="lax")
    response.headers.update(_CABECALHOS_OAUTH)
    return AgendaOAuthUrlOut(url=url, escopo=oauth_escrita.ESCOPO, configurado=True)


@router.get("/agenda/escrita/oauth-callback", response_model=AgendaEscritaStatusOut)
def callback_oauth_escrita(
    request: Request,
    state: str | None = Query(default=None, max_length=128),
    code: str | None = Query(default=None, max_length=4096),
    error: str | None = Query(default=None, max_length=200),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    origem: oauth_escrita.Origem = "conta"
    cookie_valido = False
    try:
        token, origem = oauth_escrita.validar_cookie(state, request.cookies.get(oauth_escrita.COOKIE))
        cookie_valido = True
        if error:
            raise FalhaJornada(400, "GOOGLE_OAUTH", "Autorização de escrita negada ou cancelada.")
        if not state or not code:
            raise FalhaJornada(400, "GOOGLE_OAUTH", "Autorização de escrita cancelada.")
        estudante_id = oauth_escrita.finalizar(jornada, token, state, code)
        dados = service.obter_status_agenda_escrita(estudante_id, jornada)
        resposta = JSONResponse(dados.model_dump())
        resultado = "conectada"
    except FalhaJornada as erro:
        resposta = JSONResponse({"detail": str(erro)}, status_code=erro.status)
        resultado = "negada" if cookie_valido and error == "access_denied" else "falha"

    frontend = settings.frontend_url.strip().rstrip("/")
    partes = urlsplit(frontend)
    if (
        "text/html" in request.headers.get("accept", "") and frontend in settings.cors_origins
        and partes.scheme in ("http", "https") and partes.hostname
        and not (partes.username or partes.password or partes.path or partes.query or partes.fragment)
    ):
        destino = "/onboarding?passo=3&" if origem == "onboarding" else "/conta?"
        resposta = RedirectResponse(f"{frontend}{destino}agenda_escrita={resultado}", status_code=303)
    resposta.delete_cookie(oauth_escrita.COOKIE, path=settings.caminho_publico(oauth_escrita.CAMINHO_CALLBACK),
                           httponly=True, secure=request.url.scheme == "https", samesite="lax")
    resposta.headers.update(_CABECALHOS_OAUTH)
    return resposta


@router.post("/agenda/calendarpit/conectar", response_model=AgendaEscritaStatusOut)
def conectar_calendarpit(
    dados: ConectarCalendarPitIn | None = None,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    token: str = Depends(obter_token),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    _exigir_consentimento_plano(contas, estudante_id)
    service.conectar_calendarpit(jornada, estudante_id, token, dados or ConectarCalendarPitIn())
    return service.obter_status_agenda_escrita(estudante_id, jornada)


@router.delete("/agenda/escrita", status_code=204)
def desconectar_agenda_escrita(
    estudante_id: str = Depends(get_estudante_id),
    token: str = Depends(obter_token),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    service.desconectar_agenda_escrita(jornada, estudante_id, token)
    return Response(status_code=204)


@router.post("/agenda/conectar", response_model=AgendaStatusOut)
def conectar_agenda(
    dados: AgendaConectarIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Salva a credencial OAuth `calendar.readonly` no banco local do estudante (nunca em log/prompt)."""
    try:
        return service.conectar_agenda_somente_leitura(repo, estudante_id, dados)
    except cifra.ChaveAusente as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.delete("/agenda", status_code=status.HTTP_204_NO_CONTENT)
def desconectar_agenda(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Remove a credencial OAuth armazenada e desconecta a agenda do perfil."""
    service.desconectar_agenda(repo, estudante_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _exigir_consentimento_plano(contas: RepositorioContas, estudante_id: str) -> None:
    try:
        conta_service.exigir_consentimento_ativo(contas, estudante_id)
    except conta_service.ConsentimentoRevogado:
        raise HTTPException(
            status_code=403,
            detail="Consentimento LGPD revogado. Aceite novamente o termo para gerar ou ajustar planos.",
        ) from None


# ---------------------------------------------------------------- Plano pelo Maestro e recálculo
@router.post("/plano", response_model=PlanoOut)
def gerar_plano(
    request: Request,
    dados: PlanoIn | None = None,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    provedor_agenda: ProvedorAgenda | None = Depends(get_provedor_agenda),
    maestro=Depends(get_maestro),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
    sessoes: RepositorioSessao = Depends(get_repositorio_sessao),
):
    """Guardrails -> Research -> Analysis <-> Validation -> Communication. Não grava: confirme em `/fluxo/confirmar`."""
    _exigir_consentimento_plano(contas, estudante_id)
    plano = service.gerar_plano(
        repo, estudante_id, dados or PlanoIn(), maestro=maestro,
        provedor_agenda=provedor_agenda, jornada=jornada,
        token=token_do_header(request.headers.get("authorization")),
    )
    registrar_plano(sessoes, estudante_id, plano)
    return plano


@router.post("/plano/recalcular", response_model=RecalculoOut)
def recalcular_plano(
    request: Request,
    dados: RecalcularIn | None = None,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    provedor_agenda: ProvedorAgenda | None = Depends(get_provedor_agenda),
    maestro=Depends(get_maestro),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
    sessoes: RepositorioSessao = Depends(get_repositorio_sessao),
):
    """Proposta de novo plano (check-in ruim ou sessões não cumpridas), com o que mudou e por quê. Nada é gravado."""
    _exigir_consentimento_plano(contas, estudante_id)
    revisao = service.recalcular_plano(
        repo, estudante_id, dados or RecalcularIn(), maestro=maestro,
        provedor_agenda=provedor_agenda, jornada=jornada,
        token=token_do_header(request.headers.get("authorization")),
    )
    registrar_plano(sessoes, estudante_id, revisao.plano)
    return revisao


# ---------------------------------------------------------------- Confirmação do plano
@router.post("/confirmar", response_model=ConfirmarPlanoOut)
def confirmar_plano(
    request: Request,
    dados: ConfirmarPlanoIn | None = None,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    provedor_agenda: ProvedorAgenda | None = Depends(get_provedor_agenda),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    _exigir_consentimento_plano(contas, estudante_id)
    return service.confirmar_plano(
        repo, estudante_id, dados or ConfirmarPlanoIn(), provedor_agenda=provedor_agenda,
        jornada=jornada, token=token_do_header(request.headers.get("authorization")),
    )


@router.get("/plano/confirmado", response_model=PlanoConfirmado)
def obter_plano_confirmado(
    semana_inicio: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Consulta o plano semanal confirmado e salvo no banco do produto."""
    salvo = service.obter_plano_confirmado(repo, estudante_id, semana_inicio=semana_inicio)
    if salvo is None:
        raise HTTPException(status_code=404, detail=f"Nenhum plano confirmado para {estudante_id!r}.")
    return salvo


# ---------------------------------------------------------------- Histórico de sessões ([19.1])
@router.get("/historico", response_model=list[RegistroHistoricoEstudo])
def listar_historico(
    semana_inicio: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista sessões de estudo do estudante, opcionalmente filtradas por semana (7 dias a partir de `semana_inicio`)."""
    return service.listar_historico(repo, estudante_id, semana_inicio=semana_inicio)


@router.post("/sessoes/concluir", response_model=RegistroHistoricoEstudo, status_code=status.HTTP_201_CREATED)
def concluir_sessao(
    dados: SessaoConcluirIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Persiste uma sessão de estudo concluída em `app.historico_estudo`."""
    return service.concluir_sessao(repo, estudante_id, dados)


# ---------------------------------------------------------------- CRUD de Metas Semanais ([19.1])
@router.get("/metas", response_model=list[MetaEstudo])
def listar_metas(
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Lista metas semanais cadastradas do estudante."""
    return service.listar_metas(repo, estudante_id)


@router.post("/metas", response_model=MetaEstudo, status_code=status.HTTP_201_CREATED)
def criar_meta(
    dados: MetaCreateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Cria uma meta semanal em `app.metas_estudo`."""
    try:
        return service.criar_meta(repo, estudante_id, dados)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/metas/{meta_id}", response_model=MetaEstudo)
def atualizar_meta(
    meta_id: str,
    dados: MetaUpdateIn,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Atualiza uma meta semanal existente."""
    atualizada = service.atualizar_meta(repo, estudante_id, meta_id, dados)
    if atualizada is None:
        raise HTTPException(status_code=404, detail=f"Meta {meta_id!r} não encontrada.")
    return atualizada


@router.delete("/metas/{meta_id}", status_code=status.HTTP_204_NO_CONTENT)
def remover_meta(
    meta_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Remove uma meta semanal do estudante."""
    if not service.remover_meta(repo, estudante_id, meta_id):
        raise HTTPException(status_code=404, detail=f"Meta {meta_id!r} não encontrada.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- Resumo semanal de bem-estar ([19.1])
@router.get("/bem-estar/resumo", response_model=ResumoBemEstarOut)
def resumo_bem_estar(
    semana_inicio: date | None = Query(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
):
    """Calcula KPIs semanais, deltas frente à semana anterior, série de 7 dias e leitura determinística."""
    return service.resumo_bem_estar(repo, estudante_id, semana_inicio=semana_inicio)
