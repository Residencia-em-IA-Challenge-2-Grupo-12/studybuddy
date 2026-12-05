from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.modules.assistente.router import router as assistente_router
from app.modules.example.router import router as example_router
from app.modules.fluxo.router import router as fluxo_router
from app.modules.multimodal.router import router as multimodal_router
from app.modules.rag import repository as rag_repository

app = FastAPI(title=settings.app_name, debug=settings.debug)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(example_router)
app.include_router(assistente_router)
app.include_router(fluxo_router)
app.include_router(multimodal_router)


@app.get("/health")
def health():
    indice = rag_repository.status_indice()
    return {
        "status": "ok" if indice["existe"] else "degraded",
        "indice": indice,
    }
