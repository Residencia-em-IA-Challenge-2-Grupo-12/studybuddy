"""Rotas e tradução de erros do contrato HTTP da jornada."""

from collections.abc import AsyncIterator
from http import HTTPStatus
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Form, Path, Query, Request, Response
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException

from app.core import rastreio
from app.core.config import settings

from . import schemas as s
from .service import Estudante, FalhaJornada, ServicoJornada, localizar

PREFIXO = "/api/v1"
router = APIRouter(
    prefix=PREFIXO, tags=["jornada"],
    responses={status: {"model": s.ErroAPI} for status in (401, 403, 404, 409, 422)},
)
bearer = HTTPBearer(auto_error=False)
servico_padrao = ServicoJornada()


def obter_servico() -> ServicoJornada:
    return servico_padrao


async def servico_em_uso(servico: Annotated[ServicoJornada, Depends(obter_servico)]) -> AsyncIterator[ServicoJornada]:
    # Serializa autenticação, mutações, leitura e serialização da resposta na mesma operação.
    async with servico.lock:
        yield servico


Servico = Annotated[ServicoJornada, Depends(servico_em_uso, scope="function")]
Credenciais = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
IdPath = Annotated[s.Identificador, Path()]
DataPath = Annotated[s.DataISO, Path()]
DataQuery = Annotated[s.DataISO, Query()]


def obter_token(credenciais: Credenciais) -> str:
    if credenciais is None:
        raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")
    return credenciais.credentials


Token = Annotated[str, Depends(obter_token)]


def obter_estudante(token: Token, servico: Servico) -> Estudante:
    return servico.autenticar(token)


Titular = Annotated[Estudante, Depends(obter_estudante)]


@router.post("/auth/cadastro", status_code=201)
def cadastro(entrada: s.CadastroIn, servico: Servico) -> s.CadastroOut:
    return servico.cadastrar(entrada)


@router.post("/auth/login")
def login(entrada: s.LoginIn, servico: Servico) -> s.SessaoOut:
    return servico.login(entrada)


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
def apagar(estudante: Titular, servico: Servico) -> Response:
    servico.apagar(estudante)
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
    nome = entrada.arquivo.filename
    if not nome or len(nome) > 300:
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
