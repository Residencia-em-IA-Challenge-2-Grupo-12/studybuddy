"""Filtro de relevância: compara título + resumo do candidato com a descrição do tema (bge-m3 no Ollama)."""

import math
from typing import TYPE_CHECKING

import httpx

from ingestao.bronze import Candidato

if TYPE_CHECKING:
    from ingestao.busca import Tema

MAX_RESUMO = 1500


class ErroRelevancia(Exception):
    pass


def texto_tema(tema: "Tema") -> str:
    return f"{tema.nome}. {tema.descricao}".strip()


def texto_candidato(candidato: Candidato) -> str:
    meta = candidato.metadados or {}
    return f"{meta.get('titulo') or ''}. {(meta.get('resumo') or '')[:MAX_RESUMO]}".strip()


def cosseno(a: list[float], b: list[float]) -> float:
    produto = sum(x * y for x, y in zip(a, b))
    normas = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return produto / normas if normas else 0.0


class AvaliadorOllama:
    def __init__(self, cliente: httpx.Client, base_url: str, modelo: str, lote: int = 32):
        self.cliente = cliente
        self.url = base_url.rstrip("/") + "/api/embed"
        self.modelo = modelo
        self.lote = lote
        self._temas: dict[str, list[float]] = {}

    def _embed(self, textos: list[str]) -> list[list[float]]:
        vetores = []
        for i in range(0, len(textos), self.lote):
            try:
                resposta = self.cliente.post(self.url, json={"model": self.modelo, "input": textos[i:i + self.lote]})
                resposta.raise_for_status()
            except httpx.HTTPError as erro:
                raise ErroRelevancia(f"Ollama ({self.modelo}) indisponível em {self.url}: {erro}") from erro
            vetores.extend(resposta.json()["embeddings"])
        return vetores

    def verificar(self) -> None:
        self._embed(["teste"])

    def __call__(self, tema: "Tema", candidatos: list[Candidato]) -> list[float]:
        if not candidatos:
            return []
        if tema.id not in self._temas:
            self._temas[tema.id] = self._embed([texto_tema(tema)])[0]
        referencia = self._temas[tema.id]
        return [cosseno(referencia, v) for v in self._embed([texto_candidato(c) for c in candidatos])]
