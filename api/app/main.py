import logging
import time

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app import erros
from app.core import logs, rastreio
from app.core.config import settings
from app.core.limite_upload import LimiteUploadMiddleware
from app.dependencias import estudante_para_auditoria
from app.infra import observabilidade, saude
from app.modules.assistente.router import router as assistente_router
from app.modules.conta.router import router as conta_router
from app.modules.fluxo.router import router as fluxo_router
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
            if caminho.rstrip("/").endswith("/fluxo/agenda/callback"):
                record.args = (*args[:2], caminho, *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_OcultarConsultaCallbackOAuth())

app = FastAPI(title=settings.app_name, debug=settings.debug)
erros.registrar(app)


async def com_request_id(request: Request, call_next):
    """Um `request_id` por requisição ([0.6], [11.1]): vai para o header, para todo log da requisição e para a
    tabela auditoria.chamadas_llm. Também é a última rede de segurança: erro não tratado vira 500 sem stack trace."""
    rid = (request.headers.get("X-Request-ID") or "")[:64] or rastreio.novo_request_id()
    token = rastreio.request_id.set(rid)
    # A consulta da sessão vai ao Postgres: numa thread, para não travar o loop de eventos de todos os requests
    pseudo_fonte = await run_in_threadpool(
        estudante_para_auditoria, request.headers.get("Authorization"), request.headers.get("X-Estudante-Id"))
    estudante = rastreio.estudante.set(pseudo_fonte)
    pseudo = logs.estudante_pseudonimo.set(
        await run_in_threadpool(rastreio.pseudonimo, pseudo_fonte) if pseudo_fonte else None)
    inicio = time.perf_counter()
    try:
        try:
            resposta = await call_next(request)
        except Exception as exc:  # o que nenhum handler de app/erros.py tratou
            resposta = erros.erro_inesperado(exc)
        logger.info("requisicao", extra={"metodo": request.method, "rota": request.url.path,
                                         "status": resposta.status_code,
                                         "duracao_s": round(time.perf_counter() - inicio, 4)})
    finally:
        rastreio.request_id.reset(token)
        rastreio.estudante.reset(estudante)
        logs.estudante_pseudonimo.reset(pseudo)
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
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

observabilidade.iniciar_mlflow()

app.include_router(assistente_router)
app.include_router(fluxo_router)
app.include_router(conta_router)
app.include_router(multimodal_router)
app.include_router(metricas_router)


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
