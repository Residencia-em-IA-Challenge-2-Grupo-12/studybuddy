import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.core import rastreio
from app.core.config import settings
from app.modules.assistente.router import router as assistente_router
from app.modules.example.router import router as example_router
from app.modules.fluxo.router import router as fluxo_router
from app.modules.jornada.router import obter_servico, registrar_erros, resolver_servico, router as jornada_router, verificar_lgpd
from app.modules.multimodal.router import router as multimodal_router
from app.modules.rag import repository as rag_repository

def _retomar_exclusoes(app: FastAPI) -> None:
    if obter_servico in app.dependency_overrides or Path(settings.estudantes_db_path).is_file():
        servico = resolver_servico(app)
        try:
            servico.repositorio.retomar_exclusoes_pendentes(armazenamento=servico.armazenamento, chroma_repo=servico.chroma_repo)
        except Exception:
            logging.getLogger(__name__).warning("Há exclusões LGPD pendentes de nova tentativa.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(_retomar_exclusoes, app)
    yield


app = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)

rastreio.iniciar_mlflow()


@app.middleware("http")
async def com_request_id(request: Request, call_next):
    """Um `request_id` por requisição ([0.6]): vai para o header, para os logs e para a tabela chamada_llm."""
    rid = (request.headers.get("X-Request-ID") or "")[:64] or rastreio.novo_request_id()
    token = rastreio.request_id.set(rid)
    estudante = rastreio.estudante.set(request.headers.get("X-Estudante-Id"))
    try:
        resposta = await run_in_threadpool(verificar_lgpd, request) or await call_next(request)
    finally:
        rastreio.request_id.reset(token)
        rastreio.estudante.reset(estudante)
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
