import logging
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.core import rastreio
from app.core.config import settings
from app.core.limite_upload import LimiteUploadMiddleware
from app.modules.assistente.router import router as assistente_router
from app.modules.conta.router import router as conta_router
from app.modules.conta.sessao import contas_da_requisicao, estudante_sem_sessao, token_do_header
from app.modules.example.router import router as example_router
from app.modules.fluxo.router import router as fluxo_router
from app.modules.jornada.dependencias import get_repositorio_contas, obter_servico, resolver_servico
from app.modules.jornada.exclusao import resolver_recursos_exclusao
from app.modules.jornada.router import registrar_erros, verificar_lgpd
from app.modules.jornada.router import router as jornada_router
from app.modules.multimodal.router import router as multimodal_router
from app.modules.rag import repository as rag_repository


def _retomar_exclusoes(app: FastAPI) -> None:
    if settings.database_url.strip():
        return
    if not (
        {obter_servico, get_repositorio_contas} & app.dependency_overrides.keys()
        or Path(settings.estudantes_db_path).is_file()
    ):
        return
    try:
        servico = resolver_servico(app)
        servico.retomar_exclusoes_pendentes(resolver_recursos_exclusao(app))
    except Exception:
        logging.getLogger(__name__).warning("Há exclusões LGPD pendentes de nova tentativa.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(_retomar_exclusoes, app)
    yield


app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
# O rastreio e o CORS envolvem o limite de upload para incluir seus headers no 413 ([17.1]).
app.add_middleware(LimiteUploadMiddleware)

rastreio.iniciar_mlflow()


@app.middleware("http")
async def com_request_id(request: Request, call_next):
    """Um `request_id` por requisição ([0.6]): vai para o header, para os logs e para a tabela chamada_llm."""
    rid = (request.headers.get("X-Request-ID") or "")[:64] or rastreio.novo_request_id()
    token = rastreio.request_id.set(rid)
    try:
        caminho = request.url.path
        modo_pg = bool(settings.database_url.strip())
        if modo_pg and (caminho == "/api/v1" or caminho.startswith("/api/v1/")):
            return JSONResponse(
                {"detail": "Jornada em Postgres em implantação (PR-R2)."},
                status_code=503, headers={"X-Request-ID": rid},
            )
        bearer = token_do_header(request.headers.get("Authorization"))
        serializar = caminho.startswith("/api/v1/") or (request.method, caminho.rstrip("/")) in {
            ("POST", "/conta/sair"),
            ("DELETE", "/conta"),
        }
        sessao = None
        operacao = nullcontext()
        titular = None
        if bearer and caminho != "/health":
            if modo_pg:
                contas = await run_in_threadpool(contas_da_requisicao, request)
                request.state.contas_pg = contas
                titular = await run_in_threadpool(contas.estudante_da_sessao, bearer)
            else:
                servico = await run_in_threadpool(resolver_servico, request.app)
                request.state.servico_jornada = servico
                resolver_sessao = servico.repositorio.resolver_sessao
                sessao = await run_in_threadpool(resolver_sessao, bearer)
                if serializar and sessao is not None:
                    operacao = servico.operacao(sessao.conta.estudante_id)
        elif caminho.startswith(("/fluxo/", "/multimodal/", "/assistente/", "/conta")):
            titular = estudante_sem_sessao(
                request.query_params.get("estudante_id"), request.headers.get("X-Estudante-Id"),
            )

        async with operacao:
            if serializar and sessao is not None:
                # A sessão pode ter sido revogada enquanto a requisição esperava pela operação anterior.
                sessao = await run_in_threadpool(resolver_sessao, bearer)
            request.state.sessao = sessao
            if sessao is not None:
                titular = sessao.conta.estudante_id
            request.state.estudante_autenticado = titular if bearer else None
            estudante = rastreio.estudante.set(titular)
            try:
                bloqueio = None if modo_pg else verificar_lgpd(request)
                resposta = bloqueio if bloqueio is not None else await call_next(request)
            finally:
                rastreio.estudante.reset(estudante)
    finally:
        rastreio.request_id.reset(token)
    resposta.headers["X-Request-ID"] = rid
    return resposta

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

app.include_router(example_router)
app.include_router(assistente_router)
app.include_router(fluxo_router)
app.include_router(conta_router)
app.include_router(multimodal_router)
app.include_router(jornada_router)
registrar_erros(app)


@app.get("/health")
def health():
    """A API responde mesmo sem Ollama (o healthcheck do compose não depende dele); `ollama` e `indice` avisam o estado."""
    import httpx

    try:
        ollama = "ok" if httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1.0).is_success else "erro"
    except httpx.HTTPError:
        ollama = "indisponivel"
    indice = rag_repository.status_indice()
    return {"status": "ok" if indice["existe"] else "degraded", "ollama": ollama, "indice": indice}
