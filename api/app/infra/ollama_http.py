"""Chamadas HTTP diretas ao Ollama, para os extratores multimodais e o check-in por áudio.

Os agentes de texto usam o `ChatOllama` do LangChain (`app/infra/llm.py`, pela porta `app/core/modelos_llm.py`); aqui ficam as chamadas que
precisam de imagens, áudio ou `format=schema` sem passar pelo LangChain.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

ERROS_DE_REDE = (urllib.error.URLError, TimeoutError)  # o que os chamadores tratam como "Ollama fora do ar"


def post_json(base_url: str, caminho: str, payload: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    """POST com corpo JSON e resposta JSON. Erros de rede e HTTP sobem como as exceções do `urllib`."""
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}{caminho}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def chat(base_url: str, payload: dict[str, Any], *, timeout: float) -> str:
    """`/api/chat` sem streaming; devolve o conteúdo da mensagem.

    Versões do Ollama sem suporte ao campo `think` respondem 400: nesse caso repete uma vez sem ele.
    """
    try:
        dados = post_json(base_url, "/api/chat", payload, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code != 400 or "think" not in payload:
            raise
        dados = post_json(base_url, "/api/chat", {k: v for k, v in payload.items() if k != "think"}, timeout=timeout)
    return str((dados.get("message") or {}).get("content", "")).strip()
