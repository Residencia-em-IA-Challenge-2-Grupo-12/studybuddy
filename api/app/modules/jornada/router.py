"""Rotas e tradução de erros do contrato HTTP da jornada."""

import hmac
from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus
from pathlib import PurePosixPath
from typing import Annotated
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Form, Path, Query, Request, Response
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException

from app.core import rastreio
from app.core.config import settings
from app.modules.agenda_escrita.write_gate import WriteGateError
from app.modules.conta.sessao import token_do_header

from .dependencias import obter_servico as obter_servico
from .dependencias import servico_da_requisicao
from .exclusao import recursos_exclusao

from . import schemas as s
from .google_auth import ErroGoogleOAuth, _redirect_valido
from .repositorio import ContaIndisponivelError, LimiteEstadoOAuthError
from .service import Estudante, FalhaJornada, RecursosExclusao, ServicoJornada, localizar

PREFIXO = "/api/v1"
router = APIRouter(
    prefix=PREFIXO, tags=["jornada"],
    responses={status: {"model": s.ErroAPI} for status in (401, 403, 404, 409, 422)},
)
bearer = HTTPBearer(auto_error=False)
_ROTAS_LGPD_PENDENTE = frozenset({
    "/conta/termo", "/conta/eu", "/conta/sair", "/api/v1/eu", "/health", "/docs", "/openapi.json",
})
_COOKIE_LOGIN = "sb_oauth_login_state"
_COOKIE_AGENDA = "sb_oauth_agenda_state"

Servico = Annotated[ServicoJornada, Depends(servico_da_requisicao)]
Credenciais = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
IdPath = Annotated[s.Identificador, Path()]
DataPath = Annotated[s.DataISO, Path()]
DataQuery = Annotated[s.DataISO, Query()]


def obter_token(request: Request, _credenciais: Credenciais) -> str:
    token = token_do_header(request.headers.get("Authorization"))
    if token is None:
        raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")
    return token


Token = Annotated[str, Depends(obter_token)]


def obter_estudante(request: Request, token: Token, servico: Servico) -> Iterator[Estudante]:
    sessao = request.state.sessao
    if sessao is None:
        raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")
    estudante = servico.carregar_titular(sessao.conta.estudante_id, token)
    yield estudante
    servico.persistir(estudante)


Titular = Annotated[Estudante, Depends(obter_estudante, scope="function")]


@router.post("/auth/cadastro", status_code=201)
def cadastro(entrada: s.CadastroIn, servico: Servico) -> s.CadastroOut:
    return servico.cadastrar(entrada)


@router.post("/auth/login")
def login(entrada: s.LoginIn, servico: Servico) -> s.SessaoOut:
    return servico.login(entrada)


def _guardar_estado(
    request: Request, response: Response, servico: ServicoJornada, cookie: str, caminho: str, url: str,
) -> s.GoogleIniciarOut:
    estado = parse_qs(urlsplit(url).query)["state"][0]
    response.set_cookie(
        cookie, servico.repositorio.assinar_estado_navegador(estado, finalidade=cookie), max_age=600, path=caminho,
        httponly=True, samesite="lax", secure=request.url.scheme == "https",
    )
    response.headers["Cache-Control"] = "no-store"
    return s.GoogleIniciarOut(url_autorizacao=url)


def _verificar_estado(request: Request, servico: ServicoJornada, cookie: str, state: str) -> None:
    esperado = request.cookies.get(cookie, "")
    digest = servico.repositorio.assinar_estado_navegador(state, finalidade=cookie)
    if not esperado.isascii() or not hmac.compare_digest(esperado, digest):
        raise FalhaJornada(403, "OAUTH_ESTADO_INVALIDO", "Inicie a autorização neste navegador.")


def _limpar_estado(resposta: Response, request: Request, cookie: str) -> Response:
    resposta.delete_cookie(cookie, path=request.url.path, httponly=True, samesite="lax", secure=request.url.scheme == "https")
    resposta.headers["Cache-Control"] = "no-store"
    resposta.headers["Referrer-Policy"] = "no-referrer"
    return resposta


def _origem_cliente(request: Request) -> str:
    return request.client.host if request.client and request.client.host else "desconhecido"


@router.get("/auth/google/iniciar")
def google_iniciar(request: Request, response: Response, servico: Servico) -> s.GoogleIniciarOut:
    url = servico.google_auth.iniciar_login(cliente=_origem_cliente(request))
    return _guardar_estado(request, response, servico, _COOKIE_LOGIN, f"{PREFIXO}/auth/google/callback", url)


@router.get("/auth/google/callback", response_model=s.GoogleCodigoOut)
def google_callback(
    request: Request, servico: Servico, state: Annotated[str, Query(min_length=1, max_length=128)],
    code: Annotated[str, Query(min_length=1, max_length=4096)],
) -> Response:
    _verificar_estado(request, servico, _COOKIE_LOGIN, state)
    try:
        codigo = servico.google_auth.callback_login(state=state, code=code).get_secret_value()
        destino = settings.google_oauth_frontend_url
        if destino and _redirect_valido(destino):
            partes = urlsplit(destino)
            resposta = RedirectResponse(urlunsplit(partes._replace(fragment=urlencode({"codigo": codigo}))), status_code=303)
        else:
            resposta = JSONResponse(s.GoogleCodigoOut(codigo=codigo).model_dump())
    except ErroGoogleOAuth as erro:
        resposta = _responder_erro(400, "GOOGLE_OAUTH", str(erro))
    return _limpar_estado(resposta, request, _COOKIE_LOGIN)


@router.post("/auth/google/trocar")
def google_trocar(entrada: s.GoogleCodigoOut, response: Response, servico: Servico) -> s.SessaoOut:
    response.headers["Cache-Control"] = "no-store"
    return servico.sessao_out(servico.google_auth.trocar_codigo(entrada.codigo))


@router.post("/auth/lgpd/consentir")
def aceitar_lgpd(entrada: s.ConsentimentoLGPDIn, estudante: Titular, servico: Servico) -> s.PerfilProntidaoOut:
    return servico.aceitar_lgpd(estudante, entrada)


@router.get("/agenda/google/iniciar")
def agenda_google_iniciar(
    request: Request, response: Response, token: Token, _estudante: Titular, servico: Servico,
) -> s.GoogleIniciarOut:
    url = servico.google_auth.iniciar_agenda_rw(token)
    return _guardar_estado(request, response, servico, _COOKIE_AGENDA, f"{PREFIXO}/agenda/google/callback", url)


@router.get("/agenda/google/callback", response_model=s.ConexaoAgendaOut)
def agenda_google_callback(
    request: Request, token: Token, estudante: Titular, servico: Servico,
    state: Annotated[str, Query(min_length=1, max_length=128)], code: Annotated[str, Query(min_length=1, max_length=4096)],
) -> Response:
    _verificar_estado(request, servico, _COOKIE_AGENDA, state)
    try:
        with servico.mutacao_agenda(estudante.id):
            servico.google_auth.callback_agenda_rw(state=state, code=code, token_sessao=token)
        resposta = JSONResponse(s.ConexaoAgendaOut(provedor_agenda="google_calendar").model_dump())
    except ErroGoogleOAuth as erro:
        resposta = _responder_erro(400, "GOOGLE_OAUTH", str(erro))
    return _limpar_estado(resposta, request, _COOKIE_AGENDA)


@router.post("/agenda/calendarpit/conectar")
def agenda_calendarpit(
    estudante: Titular, servico: Servico, token: Token, entrada: s.ConectarCalendarPitIn | None = None,
) -> s.ConexaoAgendaOut:
    servico.conectar_calendarpit(estudante, entrada or s.ConectarCalendarPitIn(), token)
    return s.ConexaoAgendaOut(provedor_agenda="calendarpit")


@router.delete("/agenda/conexao", status_code=204)
def agenda_desconectar(estudante: Titular, servico: Servico) -> Response:
    servico.desconectar_agenda(estudante)
    return Response(status_code=204)


@router.delete("/auth/sessao", status_code=204)
def sair(token: Token, servico: Servico, _estudante: Titular) -> Response:
    servico.encerrar_sessao(token)
    return Response(status_code=204)


@router.get("/eu")
def eu(estudante: Titular, servico: Servico) -> s.PerfilProntidaoOut:
    return servico.prontidao(estudante)


@router.put("/eu/perfil")
def perfil(entrada: s.PerfilIn, estudante: Titular, servico: Servico) -> s.PerfilProntidaoOut:
    if estudante.perfil != entrada:
        estudante.perfil = entrada
        estudante.registrar_entrada()
    return servico.prontidao(estudante)


@router.put("/eu/consentimentos/llm")
def consentimento(entrada: s.ConsentimentoLLMIn, estudante: Titular, servico: Servico) -> s.ConsentimentoLLMOut:
    return servico.consentir(estudante, entrada)


@router.get("/eu/exportacao")
def exportacao(estudante: Titular, servico: Servico) -> s.ExportacaoDadosOut:
    return servico.exportar(estudante)


@router.delete("/eu", status_code=204)
def apagar(
    request: Request, estudante: Titular, servico: Servico,
    recursos: Annotated[RecursosExclusao, Depends(recursos_exclusao)],
) -> Response:
    autenticado_em = request.state.sessao.autenticado_em
    idade_maxima = timedelta(minutes=settings.reautenticacao_exclusao_minutos)
    if not servico.usa_postgres and (
        autenticado_em is None or not timedelta(0) <= servico.repositorio.agora() - autenticado_em <= idade_maxima
    ):
        raise FalhaJornada(403, "REAUTENTICACAO_NECESSARIA", "Entre novamente para excluir a conta.")
    servico.apagar(estudante, recursos=recursos)
    return Response(status_code=204)


@router.get("/eu/compromissos")
def compromissos(estudante: Titular) -> s.CompromissosOut:
    return estudante.compromissos


@router.put("/eu/compromissos")
def salvar_compromissos(entrada: s.CompromissosIn, estudante: Titular) -> s.CompromissosOut:
    dados = s.CompromissosOut(**entrada.model_dump())
    if estudante.compromissos != dados:
        estudante.compromissos = dados
        estudante.registrar_entrada()
    return dados


@router.get("/materiais")
def materiais(estudante: Titular) -> list[s.MaterialOut]:
    return list(estudante.materiais.values())


@router.post("/materiais", status_code=201)
def criar_material(entrada: s.MaterialCriacaoIn, estudante: Titular, servico: Servico) -> s.MaterialOut:
    return servico.criar_material(estudante, entrada)


@router.put("/materiais/{material_id}")
def editar_material(
    material_id: IdPath, entrada: s.MaterialIn, estudante: Titular, servico: Servico,
) -> s.MaterialOut:
    localizar(estudante.materiais, material_id, "Material não encontrado.")
    return servico.salvar_material(estudante, material_id, entrada)


@router.delete("/materiais/{material_id}", status_code=204)
def remover_material(material_id: IdPath, estudante: Titular, servico: Servico) -> Response:
    servico.remover_material(estudante, material_id)
    return Response(status_code=204)


@router.post("/materiais/extracoes")
def extrair(
    estudante: Titular, servico: Servico,
    entrada: Annotated[s.ExtracaoFormulario, Form(media_type="multipart/form-data")],
) -> s.ExtracaoOut:
    raw = entrada.arquivo.filename
    if not raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise FalhaJornada(422, "ARQUIVO_INVALIDO", "Informe um nome de arquivo válido.")
    nome = PurePosixPath(raw.replace("\\", "/")).name.strip()
    if not nome or nome in {".", ".."} or len(nome) > 300:
        raise FalhaJornada(422, "ARQUIVO_INVALIDO", "Informe um nome de arquivo válido.")
    dados = entrada.arquivo.file.read(settings.arquivo_max_bytes + 1)
    return servico.extrair(estudante, nome, dados, entrada.pedido)


@router.post("/materiais/confirmar")
def confirmar_extracao(
    entrada: s.ConfirmarExtracaoIn, estudante: Titular, servico: Servico,
) -> s.ExtracaoConfirmadaOut:
    return servico.confirmar_extracao(estudante, entrada)


@router.get("/checkins")
def checkins(de: DataQuery, ate: DataQuery, estudante: Titular, servico: Servico) -> s.CheckinsOut:
    return servico.checkins(estudante, de, ate)


@router.put("/checkins/diarios/{data}")
def checkin_diario(
    data: DataPath, entrada: s.CheckinDiarioIn, estudante: Titular, servico: Servico,
) -> s.CheckinDiarioOut:
    return servico.checkin_diario(estudante, data, entrada)


@router.put("/checkins/sessoes/{bloco_ocorrencia_id}")
def checkin_sessao(
    bloco_ocorrencia_id: IdPath, entrada: s.CheckinSessaoIn, estudante: Titular, servico: Servico,
) -> s.CheckinSessaoOut:
    return servico.checkin_sessao(estudante, bloco_ocorrencia_id, entrada)


@router.post("/mentor/turnos")
def turno(entrada: s.TurnoIn, estudante: Titular, servico: Servico) -> s.TurnoOut:
    return servico.turno(estudante, entrada)


@router.get("/fontes/{fonte_id}")
def fonte(fonte_id: IdPath, estudante: Titular, servico: Servico) -> s.FonteDetalheOut:
    return servico.fonte(estudante, fonte_id)


@router.post("/planos/previas")
def previa(entrada: s.CriarPreviaIn, estudante: Titular, servico: Servico) -> s.PreviaPlanoOut:
    return servico.criar_previa(estudante, entrada)


@router.post("/planos/{previa_id}/recalcular")
def recalcular(previa_id: IdPath, estudante: Titular, servico: Servico) -> s.PreviaPlanoOut:
    return servico.recalcular(estudante, previa_id)


@router.post("/planos/{previa_id}/confirmar")
def confirmar(
    previa_id: IdPath, entrada: s.ConfirmarPlanoIn, estudante: Titular, servico: Servico,
) -> s.ConfirmarPlanoOut:
    return servico.confirmar(estudante, previa_id, entrada)


@router.get("/planos")
def plano(semana: DataQuery, estudante: Titular) -> s.PlanoConfirmadoOut:
    return localizar(estudante.planos, semana, "Plano confirmado não encontrado para esta semana.")


@router.get("/calendario")
def calendario(de: DataQuery, ate: DataQuery, estudante: Titular, servico: Servico) -> s.CalendarioIntervaloOut:
    return servico.calendario(estudante, de, ate)


def _jornada(request: Request) -> bool:
    caminho = request.url.path
    return caminho == PREFIXO or caminho.startswith(PREFIXO + "/")


def verificar_lgpd(request: Request) -> Response | None:
    caminho = request.url.path.rstrip("/")
    sessao = request.state.sessao
    if (
        sessao is not None and not sessao.conta.consentiu_lgpd
        and caminho not in _ROTAS_LGPD_PENDENTE
        and not caminho.startswith("/api/v1/auth/")
        and caminho.startswith(("/api/v1/", "/fluxo/", "/multimodal/", "/assistente/"))
    ):
        return _responder_erro(403, "CONSENTIMENTO_LGPD_PENDENTE", "Aceite o termo LGPD antes de continuar.")
    return None


def _responder_erro(
    status: int, codigo: str, mensagem: str, *, campo: str | None = None,
    detalhes: s.JsonValue = None, headers: dict[str, str] | None = None,
) -> JSONResponse:
    if status == 401:
        headers = {"WWW-Authenticate": "Bearer", **(headers or {})}
    erro = s.ErroAPI(erro=s.ErroDetalhe(
        codigo=codigo, mensagem=mensagem, request_id=rastreio.request_id.get() or uuid4().hex,
        campo=campo, detalhes=detalhes,
    ))
    return JSONResponse(erro.model_dump(mode="json", exclude_none=True), status_code=status, headers=headers)


def registrar_erros(app: FastAPI):
    @app.exception_handler(ErroGoogleOAuth)
    async def falha_oauth(_request: Request, exc: ErroGoogleOAuth):
        return _responder_erro(400, "GOOGLE_OAUTH", str(exc))

    @app.exception_handler(LimiteEstadoOAuthError)
    async def limite_oauth(_request: Request, _exc: LimiteEstadoOAuthError):
        return _responder_erro(429, "LIMITE_OAUTH", "Aguarde antes de iniciar outra autorização.")

    @app.exception_handler(ContaIndisponivelError)
    async def conta_indisponivel(_request: Request, _exc: ContaIndisponivelError):
        return _responder_erro(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")

    @app.exception_handler(WriteGateError)
    async def agenda_ocupada(_request: Request, _exc: WriteGateError):
        return _responder_erro(409, "AGENDA_OCUPADA", "Há uma operação em andamento na agenda.")

    @app.exception_handler(FalhaJornada)
    async def falha_jornada(_request: Request, exc: FalhaJornada):
        return _responder_erro(exc.status, exc.codigo, str(exc))

    @app.exception_handler(HTTPException)
    async def falha_http(request: Request, exc: HTTPException):
        if not _jornada(request):
            return await http_exception_handler(request, exc)
        codigo = {404: "NAO_ENCONTRADO", 405: "METODO_NAO_PERMITIDO"}.get(exc.status_code, "REQUISICAO_INVALIDA")
        mensagem = {
            404: "Rota não encontrada.", 405: "Método não permitido para esta rota.",
        }.get(exc.status_code)
        if mensagem is None:
            mensagem = str(exc.detail or HTTPStatus(exc.status_code).phrase)
        return _responder_erro(exc.status_code, codigo, mensagem, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def falha_validacao(request: Request, exc: RequestValidationError):
        if not _jornada(request):
            return await request_validation_exception_handler(request, exc)
        detalhes = [
            {"campo": ".".join(map(str, erro["loc"])), "tipo": erro["type"]}
            for erro in exc.errors()
        ]
        return _responder_erro(
            422, "VALIDACAO_INVALIDA", "Confira os campos da requisição.",
            campo=detalhes[0]["campo"] if detalhes else None, detalhes=detalhes,
        )
