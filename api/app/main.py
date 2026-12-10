import logging

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.core import rastreio
from app.core.config import settings
from app.core.limite_upload import LimiteUploadMiddleware
from app.modules.assistente.router import router as assistente_router
from app.modules.conta.router import router as conta_router
from app.modules.conta.sessao import estudante_para_auditoria
from app.modules.example.router import router as example_router
from app.modules.fluxo.router import router as fluxo_router
from app.modules.multimodal.router import router as multimodal_router
from app.modules.rag import repository as rag_repository

app = FastAPI(title=settings.app_name, debug=settings.debug)


class _OcultarConsultaCallbackOAuth(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # No formato de acesso do Uvicorn o terceiro argumento é o caminho com a query.
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            caminho = args[2].partition("?")[0]
            if caminho.rstrip("/").endswith("/fluxo/agenda/callback"):
                record.args = (*args[:2], caminho, *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_OcultarConsultaCallbackOAuth())

# Antes do CORS, para o 413 sair com os headers de CORS e o navegador conseguir ler a mensagem ([17.1])
app.add_middleware(LimiteUploadMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

rastreio.iniciar_mlflow()


@app.middleware("http")
async def com_request_id(request: Request, call_next):
    """Um `request_id` por requisição ([0.6]): vai para o header, para os logs e para a tabela chamada_llm."""
    rid = (request.headers.get("X-Request-ID") or "")[:64] or rastreio.novo_request_id()
    token = rastreio.request_id.set(rid)
    # A consulta da sessão vai ao Postgres: numa thread, para não travar o loop de eventos de todos os requests
    pseudo_fonte = await run_in_threadpool(
        estudante_para_auditoria, request.headers.get("Authorization"), request.headers.get("X-Estudante-Id"))
    estudante = rastreio.estudante.set(pseudo_fonte)
    try:
        resposta = await call_next(request)
    finally:
        rastreio.request_id.reset(token)
        rastreio.estudante.reset(estudante)
    resposta.headers["X-Request-ID"] = rid
    return resposta

app.include_router(example_router)
app.include_router(assistente_router)
app.include_router(fluxo_router)
app.include_router(conta_router)
app.include_router(multimodal_router)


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
