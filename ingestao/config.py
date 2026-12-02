"""Configuração da esteira, lida de variáveis de ambiente (ver .env.example na raiz)."""

import os
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _carregar_env(caminho: Path) -> None:
    """Lê um .env simples (CHAVE=valor) sem sobrescrever o que já está no ambiente."""
    if not caminho.is_file():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip())


@dataclass(frozen=True)
class Config:
    database_url: str
    contato_email: str
    openalex_api_key: str
    max_bytes: int
    timeout: float
    intervalo: float  # segundos entre downloads, para respeitar as fontes

    @property
    def user_agent(self) -> str:
        base = "studybuddy-ingestao/0.1"
        return f"{base} (mailto:{self.contato_email})" if self.contato_email else base


def carregar() -> Config:
    _carregar_env(RAIZ / ".env")
    return Config(
        database_url=os.environ.get(
            "INGESTAO_DATABASE_URL", "postgresql://studybuddy:studybuddy@localhost:5433/studybuddy"
        ),
        contato_email=os.environ.get("INGESTAO_CONTATO_EMAIL", ""),
        openalex_api_key=os.environ.get("INGESTAO_OPENALEX_API_KEY", ""),
        max_bytes=int(os.environ.get("INGESTAO_MAX_BYTES", 25 * 1024 * 1024)),
        timeout=float(os.environ.get("INGESTAO_TIMEOUT", 60)),
        intervalo=float(os.environ.get("INGESTAO_INTERVALO", 1.0)),
    )
