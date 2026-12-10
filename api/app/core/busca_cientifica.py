"""Porta da busca na base científica (pgvector) usada pelos agentes.

A implementação é `app/modules/rag/repository.py`, que se registra aqui ao ser importada (o que
`app/dependencias.py` faz na subida da API). Os agentes não conhecem o Postgres: só `buscar` e `barrada`.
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
        raise RuntimeError("Nenhuma busca registrada: importe app.dependencias (ou app.modules.rag.repository) antes.")
    return _implementacao


def buscar(consulta: str, k: int | None = None) -> list[tuple[Any, float]]:
    """Os `k` trechos mais próximos da consulta, com a distância L2² de cada um."""
    return _impl().buscar(consulta, k)


def barrada(d1: float) -> bool:
    """Se a distância passa do corte do porteiro (a pergunta está fora da base)."""
    return _impl().barrada(d1)


def corte_porteiro() -> float | None:
    """O corte de distância em vigor (None com o porteiro desligado)."""
    return _impl().corte_porteiro()
