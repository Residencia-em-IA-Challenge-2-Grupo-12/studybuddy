from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.modules.assistente.router import router as assistente_router
from app.modules.example.router import router as example_router

app = FastAPI(title=settings.app_name, debug=settings.debug)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(example_router)
app.include_router(assistente_router)


@app.get("/health")
def health():
    """A API responde mesmo sem Ollama (o healthcheck do compose não depende dele); `ollama` avisa o estado."""
    import httpx

    try:
        ollama = "ok" if httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1.0).is_success else "erro"
    except httpx.HTTPError:
        ollama = "indisponivel"
    return {"status": "ok", "ollama": ollama}
