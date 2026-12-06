"""Portão de regressão antes de ativar uma coleção publicada ([7.5]).

A ouro chega aprovada pelo portão do Databricks (qualidade dos documentos). Este portão olha a busca: roda o
gabarito (`pesquisa/metricas/dataset/gabarito.json` + `gabarito_temas.json`, que cobre os 8 temas) na coleção nova e na ativa e só deixa ativar se a nova
não piorar além da tolerância. As métricas não dependem do nome do arquivo de cada artigo (os 20 `.txt`
antigos não existem na ouro):

  - acerto por tema@K: a pergunta em escopo acerta se algum dos K trechos mais próximos é de um dos `temas`
    esperados (metadado `tema` dos chunks da ouro; a coleção legada não tem e fica sem essa métrica);
  - separação (AUC): chance de uma pergunta em escopo ficar mais perto da base que uma fora de escopo;
  - recusa sem erro: fração das fora de escopo recusadas por um corte que não recusa nenhuma em escopo;
  - tau recalibrado: o corte do porteiro para esta coleção, entre a maior distância em escopo e a primeira
    fora de escopo acima dela. Fica gravado no `ativa.json`, de onde a API lê o corte.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

GABARITO_PADRAO = Path(__file__).resolve().parents[1] / "pesquisa" / "metricas" / "dataset" / "gabarito.json"
TOLERANCIA_PADRAO = 0.05
K_PADRAO = 5

# buscar(perguntas, k) -> para cada pergunta, os k trechos mais próximos como (tema ou None, distância)
Busca = Callable[[list[str], int], list[list[tuple[str | None, float]]]]


@dataclass(frozen=True)
class PerguntaPortao:
    id: str
    pergunta: str
    em_escopo: bool
    temas: list[str] = field(default_factory=list)


def carregar_gabarito(caminho: Path = GABARITO_PADRAO) -> list[PerguntaPortao]:
    """O gabarito e, se existir ao lado dele, o `gabarito_temas.json`: perguntas por tema da ouro, sem as
    `fontes_esperadas` dos 20 resumos legados (que o validador do gabarito antigo exige)."""
    itens = json.loads(caminho.read_text(encoding="utf-8"))
    temas = caminho.with_name("gabarito_temas.json")
    if temas.exists():
        itens += json.loads(temas.read_text(encoding="utf-8"))["perguntas"]
    return [PerguntaPortao(i["id"], i["pergunta"], i["tipo"] != "fora_de_escopo", list(i.get("temas") or []))
            for i in itens]


def auc(dist_em_escopo: list[float], dist_fora: list[float]) -> float | None:
    """Mann-Whitney, como `pesquisa/metricas/recuperacao/metrics.auc_separacao` (empate vale meio)."""
    if not dist_em_escopo or not dist_fora:
        return None
    pares = sum(1.0 if a < b else 0.5 if a == b else 0.0 for a in dist_em_escopo for b in dist_fora)
    return pares / (len(dist_em_escopo) * len(dist_fora))


def tau_calibrado(dist_em_escopo: list[float], dist_fora: list[float]) -> float | None:
    """Corte que não recusa nenhuma pergunta em escopo, no meio do caminho até a fora de escopo seguinte."""
    if not dist_em_escopo:
        return None
    maior = max(dist_em_escopo)
    acima = [d for d in dist_fora if d > maior]
    return maior + (min(acima) - maior) / 2 if acima else maior


def _r(valor: float | None) -> float | None:
    return None if valor is None else round(valor, 4)


def avaliar(buscar: Busca, perguntas: list[PerguntaPortao], k: int = K_PADRAO) -> dict:
    """Métricas de uma coleção sobre o gabarito."""
    resultados = buscar([p.pergunta for p in perguntas], k)
    d_in, d_out, acertos, com_tema, sem_tema_na_colecao = [], [], [], 0, True
    for p, trechos in zip(perguntas, resultados):
        if not trechos:
            continue
        (d_in if p.em_escopo else d_out).append(trechos[0][1])
        if any(t for t, _ in trechos):
            sem_tema_na_colecao = False
        if p.em_escopo and p.temas:
            com_tema += 1
            acertos.append(any(t in p.temas for t, _ in trechos[:k]))
    fora = d_out
    tau = tau_calibrado(d_in, fora)
    return {
        "k": k,
        "perguntas_em_escopo": len(d_in),
        "perguntas_fora_de_escopo": len(fora),
        "acerto_tema_at_k": None if sem_tema_na_colecao or not com_tema else _r(sum(acertos) / com_tema),
        "auc_separacao": _r(auc(d_in, fora)),
        "recusa_sem_erro": _r(sum(d > max(d_in) for d in fora) / len(fora)) if d_in and fora else None,
        "tau_calibrado": _r(tau),
        "d1_em_escopo_max": _r(max(d_in)) if d_in else None,
    }


def comparar(nova: dict, ativa: dict | None, tolerancia: float = TOLERANCIA_PADRAO) -> dict:
    """Aprova se nenhuma métrica comparável piorou mais que a tolerância (em pontos absolutos)."""
    motivos = []
    if not nova["perguntas_em_escopo"]:
        motivos.append("a coleção nova não devolveu trecho para nenhuma pergunta em escopo")
    comparadas = []
    if ativa:
        for nome in ("acerto_tema_at_k", "auc_separacao", "recusa_sem_erro"):
            a, n = ativa.get(nome), nova.get(nome)
            if a is None or n is None:
                continue
            comparadas.append(nome)
            if n < a - tolerancia:
                motivos.append(f"{nome} caiu de {a} para {n} (tolerância {tolerancia})")
    return {"aprovado": not motivos, "motivos": motivos, "comparadas": comparadas, "tolerancia": tolerancia,
            "nova": nova, "ativa": ativa}


def busca_chroma(chroma_dir: Path, colecao: str, embedder: Callable[[list[str]], list[list[float]]]) -> Busca:
    """Busca no Chroma local com a mesma distância que a API usa (a padrão da coleção)."""
    import chromadb

    col = chromadb.PersistentClient(path=str(chroma_dir)).get_collection(colecao)

    def buscar(perguntas: list[str], k: int) -> list[list[tuple[str | None, float]]]:
        r = col.query(query_embeddings=embedder(perguntas), n_results=k, include=["metadatas", "distances"])
        return [[((m or {}).get("tema"), float(d)) for m, d in zip(ms, ds)]
                for ms, ds in zip(r["metadatas"], r["distances"])]

    return buscar
