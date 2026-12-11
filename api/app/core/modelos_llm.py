"""Porta dos modelos de linguagem usados pelos agentes e pelo RAG.

Os agentes chamam `modelos_llm.triagem()`, `modelos_llm.communication()` etc. sem conhecer o Ollama: a
implementação (`app/infra/llm.py`) se registra aqui ao ser importada, o que `app/dependencias.py` faz na
subida da API. Nos testes, troque a função da porta (`monkeypatch.setattr(modelos_llm, "triagem", ...)`).
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

_implementacao: ModuleType | Any | None = None


def registrar(implementacao: ModuleType | Any) -> None:
    global _implementacao
    _implementacao = implementacao


def _impl():
    if _implementacao is None:
        raise RuntimeError("Nenhum provedor de LLM registrado: importe app.dependencias (ou app.infra.llm) antes.")
    return _implementacao


def gerador():
    return _impl().gerador()


def communication():
    return _impl().communication()


def triagem():
    return _impl().triagem()


def maestro():
    return _impl().maestro()


def analysis(modelo: str | None = None):
    return _impl().analysis(modelo)


def research(modelo: str | None = None):
    return _impl().research(modelo)


def guardrails():
    return _impl().guardrails()


def guardrails_fallback():
    return _impl().guardrails_fallback()


def guardrails_veredito():
    return _impl().guardrails_veredito()


def moderacao():
    return _impl().moderacao()


def moderacao_usa_prompt() -> bool:
    return _impl().moderacao_usa_prompt()
