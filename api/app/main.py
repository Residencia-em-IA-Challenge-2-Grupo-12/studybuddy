import asyncio
import logging
import math
import time
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from anyio import move_on_after, to_thread
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app import erros
from app.core import limite_llm, logs, rastreio
from app.core.caminhos import caminho_da_rota
from app.core.config import settings
from app.core.limite_upload import LimiteUploadMiddleware
from app.dependencias import get_repositorio_estudante, obter_servico, resolver_servico
from app.infra import observabilidade, saude
from app.modules.assistente.router import router as assistente_router
from app.modules.conta.router import router as conta_router
from app.modules.fluxo.router import router as fluxo_router
from app.modules.conta.exclusao_pg import ORCAMENTO_RETOMADA_SEGUNDOS
from app.modules.conta.sessao import ESTUDANTE_PADRAO, token_do_header
from app.modules.jornada.exclusao import resolver_recursos_exclusao
from app.modules.jornada.router import registrar_erros, verificar_lgpd
from app.modules.jornada.router import router as jornada_router
from app.modules.maestro.agendador import AgendadorCheckin
from app.modules.maestro.notificacoes import criar_repositorio_notificacoes
from app.modules.maestro.router import router as maestro_router
from app.modules.metricas.router import router as metricas_router
from app.modules.multimodal.router import router as multimodal_router
from app.modules.rag import repository as rag_repository

logs.configurar(settings.log_level)
logger = logging.getLogger("studybuddy.http")

class _OcultarConsultaCallbackOAuth(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # No formato de acesso do Uvicorn o terceiro argumento é o caminho com a query.
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            caminho = args[2].partition("?")[0]
            if caminho.rstrip("/").endswith(("/fluxo/agenda/callback", "/fluxo/agenda/escrita/oauth-callback", "/conta/google/callback")):
                record.args = (*args[:2], caminho, *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_OcultarConsultaCallbackOAuth())


def _retomar_exclusoes(app: FastAPI, servico) -> None:
    try:
        servico.retomar_exclusoes_pendentes(resolver_recursos_exclusao(app))
    except Exception:
        logger.warning("Há exclusões LGPD pendentes de nova tentativa.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if (settings.database_url.strip() or obter_servico in app.dependency_overrides
            or Path(settings.estudantes_db_path).is_file()):
        # Valida a configuração antes de iniciar a API, inclusive a chave da Jornada no PostgreSQL.
        servico = await run_in_threadpool(resolver_servico, app)
        if servico.usa_postgres:
            # Uma revogação HTTP já iniciada pode terminar no worker sem atrasar a subida da API.
            with move_on_after(ORCAMENTO_RETOMADA_SEGUNDOS):
                await to_thread.run_sync(_retomar_exclusoes, app, servico, abandon_on_cancel=True)
        else:
            await run_in_threadpool(_retomar_exclusoes, app, servico)
    agendador = None
    if settings.maestro_agendador and settings.database_url.strip():
        agendador = asyncio.create_task(
            AgendadorCheckin(lambda: criar_repositorio_notificacoes(get_repositorio_estudante())).rodar())
    try:
        yield
    finally:
        if agendador is not None:
            agendador.cancel()


app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
erros.registrar(app)


async def _chamar(request: Request, call_next, caminho: str, titular: str | None):
    """Rotas com LLM passam pela cota do estudante e pela fila da GPU (app/core/limite_llm.py)."""
    if not titular or not limite_llm.rota_llm(request.method, caminho):
        return await call_next(request)
    if limite_llm.FILA.estudante_no_teto(titular):
        mensagem = (f"Você já tem {settings.llm_concorrencia_por_estudante} pedidos ao assistente em andamento. "
                    "Espere um deles terminar.")
        return JSONResponse(erros.corpo_erro(429, codigo="llm_simultaneos_estudante", mensagem=mensagem),
                            status_code=429, headers={"Retry-After": "10"})
    espera = limite_llm.espera_da_cota(titular)
    if espera:
        mensagem = (f"Você chegou ao limite de {settings.llm_limite_por_hora} pedidos ao assistente por hora. "
                    "Tente de novo mais tarde.")
        return JSONResponse(erros.corpo_erro(429, codigo="limite_llm_estudante", mensagem=mensagem),
                            status_code=429, headers={"Retry-After": str(math.ceil(espera))})
    if not await limite_llm.FILA.entrar(titular):
        mensagem = "O assistente está atendendo outras pessoas agora. Tente de novo em instantes."
        return JSONResponse(erros.corpo_erro(429, codigo="llm_ocupado", mensagem=mensagem),
                            status_code=429, headers={"Retry-After": "10"})
    try:
        return await call_next(request)
    finally:
        limite_llm.FILA.sair(titular)


async def com_request_id(request: Request, call_next):
    """Um `request_id` por requisição ([0.6], [11.1]): vai para o header, para todo log da requisição e para a
    tabela auditoria.chamadas_llm. Também é a última rede de segurança: erro não tratado vira 500 sem stack trace."""
    rid = (request.headers.get("X-Request-ID") or "")[:64] or rastreio.novo_request_id()
    token = rastreio.request_id.set(rid)
    inicio = time.perf_counter()
    pseudo = None
    try:
        try:
            caminho = caminho_da_rota(request.scope)
            bearer = token_do_header(request.headers.get("Authorization"))
            serializar = caminho.startswith("/api/v1/") or (request.method, caminho.rstrip("/")) in {
                ("POST", "/conta/sair"),
                ("DELETE", "/conta"),
            }
            sessao = None
            operacao = nullcontext()
            titular = None
            if bearer and caminho.rstrip("/") != "/health":
                servico = await run_in_threadpool(resolver_servico, request.app)
                request.state.servico_jornada = servico
                resolver_sessao = servico.repositorio.resolver_sessao
                sessao = await run_in_threadpool(resolver_sessao, bearer)
                if serializar and sessao is not None and not servico.usa_postgres:
                    operacao = servico.operacao(sessao.conta.estudante_id)
            elif caminho.startswith(("/fluxo/", "/multimodal/", "/assistente/", "/conta", "/metricas", "/maestro/", "/estudantes/")):
                if not settings.auth_obrigatoria:
                    titular = (request.query_params.get("estudante_id") or request.headers.get("X-Estudante-Id")
                               or ESTUDANTE_PADRAO).strip() or ESTUDANTE_PADRAO

            async with operacao:
                if serializar and sessao is not None and not servico.usa_postgres:
                    # A sessão pode ter sido revogada enquanto a requisição esperava pela operação anterior.
                    sessao = await run_in_threadpool(resolver_sessao, bearer)
                request.state.sessao = sessao
                if sessao is not None:
                    titular = sessao.conta.estudante_id
                estudante = rastreio.estudante.set(titular)
                autenticada = rastreio.conta_autenticada.set(sessao is not None)
                pseudo = logs.estudante_pseudonimo.set(
                    await run_in_threadpool(rastreio.pseudonimo, titular) if titular else None)
                try:
                    bloqueio = verificar_lgpd(request)
                    resposta = bloqueio if bloqueio is not None else await _chamar(request, call_next, caminho, titular)
                finally:
                    rastreio.conta_autenticada.reset(autenticada)
                    rastreio.estudante.reset(estudante)
        except Exception as exc:  # o que nenhum handler de app/erros.py tratou
            resposta = await erros.erro_no_middleware(request, exc)
        logger.info("requisicao", extra={"metodo": request.method, "rota": request.url.path,
                                         "status": resposta.status_code,
                                         "duracao_s": round(time.perf_counter() - inicio, 4)})
    finally:
        if pseudo is not None:
            logs.estudante_pseudonimo.reset(pseudo)
        rastreio.request_id.reset(token)
    resposta.headers["X-Request-ID"] = rid
    return resposta


# Ordem: o último adicionado é o mais externo (CORS > request_id > limite de upload). Por dentro do CORS, até o
# 500 e o 413 ([17.1]) saem com os headers de CORS e o navegador consegue ler a mensagem; por fora do limite de
# upload, o 413 também leva o X-Request-ID.
app.add_middleware(LimiteUploadMiddleware)
app.middleware("http")(com_request_id)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

observabilidade.iniciar_mlflow()

app.include_router(assistente_router)
app.include_router(fluxo_router)
app.include_router(conta_router)
app.include_router(multimodal_router)
app.include_router(maestro_router)
app.include_router(metricas_router)
app.include_router(jornada_router)
registrar_erros(app)


@app.get("/health/", include_in_schema=False)
@app.get("/health")
def health():
    """Responde mesmo com dependências fora ([11.2]): `ollama`, `postgres` e `indice` dizem o que está fora.

    `status` é `degraded` quando o índice não existe ou o Postgres configurado não responde. O healthcheck do
    compose só olha o código 200, então a API sobe mesmo sem o Ollama.
    """
    estado = {"ollama": saude.ollama(), "postgres": saude.postgres()}
    indice = rag_repository.status_indice()
    fora = [nome for nome, valor in estado.items() if valor == "indisponivel"]
    if not indice["existe"]:
        fora.append("indice")
    degradado = (not indice["existe"]) or estado["postgres"] == "indisponivel"
    return {"status": "degraded" if degradado else "ok", **estado, "indice": indice, "fora_do_ar": fora}
