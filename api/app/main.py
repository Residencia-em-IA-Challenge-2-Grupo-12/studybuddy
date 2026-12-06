from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.modules.assistente.router import router as assistente_router
from app.modules.example.router import router as example_router
from app.modules.jornada.router import registrar_erros, router as jornada_router

app = FastAPI(title=settings.app_name, debug=settings.debug)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(example_router)
app.include_router(assistente_router)
app.include_router(jornada_router)
registrar_erros(app)


@app.get("/health")
def health():
    return {"status": "ok"}
