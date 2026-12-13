"""Caminho da rota sem o prefixo do proxy.

Atrás do Caddy, o Uvicorn roda com `--root-path /api` e põe o prefixo no `path` do escopo ASGI
(`/api/fluxo/plano`). As regras que comparam caminhos (limite de upload, LGPD, sessão, limite de LLM)
precisam do caminho da rota (`/fluxo/plano`), senão deixam de valer em produção.
"""

from collections.abc import Mapping
from typing import Any


def caminho_da_rota(scope: Mapping[str, Any]) -> str:
    caminho = scope.get("path", "")
    raiz = (scope.get("root_path") or "").rstrip("/")
    if raiz and (caminho == raiz or caminho.startswith(raiz + "/")):
        return caminho[len(raiz):] or "/"
    return caminho
