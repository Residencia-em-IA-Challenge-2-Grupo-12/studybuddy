"""Checagens do `/health` ([11.2]): o que está fora do ar, sem derrubar a resposta."""

from __future__ import annotations

import httpx

from app.core.config import settings


def ollama() -> str:
    try:
        return "ok" if httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=1.0).is_success else "erro"
    except httpx.HTTPError:
        return "indisponivel"


def postgres() -> str:
    """`ok`, `indisponivel` ou `nao_configurado` (sem `DATABASE_URL`, a API usa os repositórios em memória)."""
    url = settings.database_url.strip()
    if not url:
        return "nao_configurado"
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=2) as conn:
            conn.execute("SELECT 1")
        return "ok"
    except Exception:
        return "indisponivel"
