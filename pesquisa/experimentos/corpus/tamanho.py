"""Quantos artigos o corpus de teste precisa ter? Mede a busca com bases de tamanhos diferentes.

Para cada tamanho, sorteia muitas bases a partir dos 665 artigos da ouro v2 (`ORIGEM`) e roda as 110 perguntas com a
mesma distância da API (L2 ao quadrado, bge-m3), por força bruta: não há LLM nem erro do índice aproximado.

    PYTHONPATH=../api:.. python -m experimentos.corpus.tamanho      # a partir de pesquisa/; escreve tamanho.json e .md
"""
from __future__ import annotations

import gzip
import json
import os
import urllib.request
from pathlib import Path

import numpy as np

from metricas.gold.corpus import COPIAS, carregar
from metricas.gold.metricas import DATASET, carregar_perguntas

PASTA = Path(__file__).parent
TAMANHOS = (50, 100, 160, 200, 300, 400, 500, 600)
SORTEIOS = 300
ORIGEM = "ouro-teste-v1"  # o corpus maior, de onde saem todas as bases sorteadas
K = 5
METRICAS = ("tema_5", "artigo_5", "artigo_mrr", "auc", "recusa_sem_erro", "tau", "d1_mediana")


def carregar_trechos() -> tuple[np.ndarray, np.ndarray, list[str], list[str]]:
    """Vetores, índice do artigo de cada trecho, artigos (sha) e tema de cada artigo."""
    manifesto = carregar(ORIGEM)
    colunas = manifesto["colunas"].split(", ")
    i_sha, i_vet = colunas.index("content_sha256"), colunas.index("embedding")
    artigos = list(manifesto["artigos"])
    posicao = {sha: i for i, sha in enumerate(artigos)}
    vetores = np.empty((manifesto["total_trechos"], 1024), dtype=np.float32)
    dono = np.empty(manifesto["total_trechos"], dtype=np.int32)
    with gzip.open(COPIAS / f"{manifesto['nome']}.copy.gz", "rt", encoding="utf-8", newline="\n") as f:
        for n, linha in enumerate(f):
            campos = linha.rstrip("\n").split("\t")  # no COPY em texto, tab e quebra dentro do campo vêm escapados
            vetores[n] = np.fromstring(campos[i_vet][1:-1], sep=",", dtype=np.float32)
            dono[n] = posicao[campos[i_sha]]
    assert n + 1 == manifesto["total_trechos"]
    return vetores, dono, artigos, [manifesto["artigos"][a]["tema"] for a in artigos]


def embutir(textos: list[str]) -> np.ndarray:
    url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434") + "/api/embed"
    corpo = {"model": "bge-m3", "input": textos, "keep_alive": 0, "options": {"num_gpu": 0}}  # CPU: não disputa a GPU
    req = urllib.request.Request(url, json.dumps(corpo).encode(), {"Content-Type": "application/json"})
    return np.array(json.load(urllib.request.urlopen(req, timeout=600))["embeddings"], dtype=np.float32)


class Estudo:
    def __init__(self) -> None:
        self.perguntas = carregar_perguntas()
        vetores, self.dono, self.artigos, self.temas = carregar_trechos()
        q = embutir([p["pergunta"] for p in self.perguntas])
        dist = (q**2).sum(1)[:, None] + (vetores**2).sum(1)[None] - 2 * q @ vetores.T
        self.ordem = np.argsort(dist, axis=1)  # trechos do mais perto ao mais longe, por pergunta
        self.dist = np.take_along_axis(dist, self.ordem, axis=1)
        self.dono_ord = self.dono[self.ordem]
        self.fora = np.array([p["fora_de_escopo"] for p in self.perguntas])
        nomes = sorted(set(self.temas))
        self.tema_art = np.array([nomes.index(t) for t in self.temas])
        self.aceita = np.array([[t in p["temas"] for t in nomes] for p in self.perguntas])
        curto = {f"artigo_{a[:12]}": i for i, a in enumerate(self.artigos)}
        self.marcado = np.array([curto.get(p.get("artigo_esperado") or "", -1) for p in self.perguntas])
        self.trechos_por_artigo = np.bincount(self.dono, minlength=len(self.artigos))

    def medir(self, artigos: np.ndarray, quais: np.ndarray | None = None) -> dict[str, float]:
        """Métricas da busca em uma base só com esses artigos, nas perguntas `quais` (padrão: todas)."""
        quais = np.arange(len(self.perguntas)) if quais is None else quais
        na_base = np.zeros(len(self.artigos), dtype=bool)
        na_base[artigos] = True
        tema, hit, rr, d1 = [], [], [], np.empty(len(quais))
        for j, i in enumerate(quais):
            topo = np.flatnonzero(na_base[self.dono_ord[i]])[:K]
            donos = self.dono_ord[i, topo]
            d1[j] = self.dist[i, topo[0]]
            if self.fora[i]:
                continue
            tema.append(self.aceita[i, self.tema_art[donos]].any())
            if self.marcado[i] >= 0 and na_base[self.marcado[i]]:
                onde = np.flatnonzero(donos == self.marcado[i])
                hit.append(onde.size > 0)
                rr.append(1 / (onde[0] + 1) if onde.size else 0.0)
        dentro, fora = d1[~self.fora[quais]], d1[self.fora[quais]]
        maior, acima = dentro.max(), fora[fora > dentro.max()]
        return {"tema_5": np.mean(tema), "artigo_5": np.mean(hit) if hit else np.nan,
                "artigo_mrr": np.mean(rr) if rr else np.nan,
                "auc": ((dentro[:, None] < fora).sum() + 0.5 * (dentro[:, None] == fora).sum()) / (len(dentro) * len(fora)),
                "recusa_sem_erro": (fora > maior).mean(),
                "tau": maior + (acima.min() - maior) / 2 if acima.size else maior, "d1_mediana": np.median(dentro)}


def resumir(medidas: list[dict]) -> dict:
    saida = {}
    for m in METRICAS:
        v = np.array([x[m] for x in medidas], dtype=float)
        saida[m] = {"media": float(np.nanmean(v)), "p5": float(np.nanpercentile(v, 5)),
                    "p95": float(np.nanpercentile(v, 95)), "desvio": float(np.nanstd(v))}
    return saida


def rodar() -> dict:
    e, rng = Estudo(), np.random.default_rng(42)
    total = np.arange(len(e.artigos))
    marcados = np.unique(e.marcado[e.marcado >= 0])
    resto = np.setdiff1d(total, marcados)
    novas = {p["id"] for p in json.loads((DATASET / "gabarito_ouro.json").read_text(encoding="utf-8"))["perguntas"]}
    portao = np.array([i for i, p in enumerate(e.perguntas) if p["id"] not in novas])  # as 42 do portão de publicação
    r: dict = {"perguntas": len(e.perguntas), "em_escopo": int((~e.fora).sum()), "sorteios": SORTEIOS,
               "validacao_portao": e.medir(total, portao), "completo": e.medir(total),
               "livre": {}, "marcados_fixos": {}}
    for n in TAMANHOS:
        livres = [rng.choice(total, n, replace=False) for _ in range(SORTEIOS)]
        r["livre"][n] = {**resumir([e.medir(a) for a in livres]),
                         "trechos": float(np.mean([e.trechos_por_artigo[a].sum() for a in livres]))}
        if n > len(marcados):
            r["marcados_fixos"][n] = resumir(
                [e.medir(np.concatenate([marcados, rng.choice(resto, n - len(marcados), replace=False)]))
                 for _ in range(SORTEIOS)])
    # Perto do total, dois sorteios quase coincidem e a variação encolhe sozinha. Metades sem artigo em comum não têm isso.
    pares = []
    for _ in range(SORTEIOS):
        p = rng.permutation(total)
        a, b = e.medir(p[:332]), e.medir(p[332:664])
        pares.append({m: abs(a[m] - b[m]) for m in METRICAS})
    r["metades_sem_repeticao"] = resumir(pares)
    # 20 artigos por tema (o menor tema tem 20) contra 160 sorteados com a proporção real.
    por_tema = [np.flatnonzero(e.tema_art == t) for t in np.unique(e.tema_art)]
    r["equilibrado_160"] = resumir([e.medir(np.concatenate([rng.choice(t, 20, replace=False) for t in por_tema]))
                                    for _ in range(SORTEIOS)])
    # Incerteza que vem das perguntas, com a base inteira: reamostra dentro e fora de escopo separadamente.
    d, f = np.flatnonzero(~e.fora), np.flatnonzero(e.fora)
    r["bootstrap_perguntas"] = resumir([e.medir(total, np.concatenate([rng.choice(d, d.size), rng.choice(f, f.size)]))
                                        for _ in range(2000)])
    return r


def tabela(r: dict) -> str:
    def linha(nome, x):
        c = [f"{x[m]['media']:.3f} ({x[m]['p5']:.3f} a {x[m]['p95']:.3f})" for m in ("tema_5", "auc", "recusa_sem_erro", "tau")]
        return f"| {nome} | " + " | ".join(c) + " |"

    c = r["completo"]
    md = ["| Artigos | Tema certo no top-5 | Separação (AUC) | Recusa sem erro | Tau |", "| --: |" + " --: |" * 4]
    md += [linha(n, x) for n, x in r["livre"].items()]
    md += [f"| **665** | {c['tema_5']:.3f} | {c['auc']:.3f} | {c['recusa_sem_erro']:.3f} | {c['tau']:.3f} |",
           linha("160, 20 por tema", r["equilibrado_160"]), linha("665, reamostrando perguntas", r["bootstrap_perguntas"]),
           "", "| Artigos | Artigo marcado no top-5 | MRR |", "| --: | --: | --: |"]
    md += [f"| {n} | {x['artigo_5']['media']:.3f} | {x['artigo_mrr']['media']:.3f} |" for n, x in r["marcados_fixos"].items()]
    md.append(f"| **665** | {c['artigo_5']:.3f} | {c['artigo_mrr']:.3f} |")
    return "\n".join(md) + "\n"


def main() -> None:
    r = rodar()
    (PASTA / "tamanho.json").write_text(json.dumps(r, indent=1, default=float) + "\n", encoding="utf-8")
    (PASTA / "tamanho.md").write_text(tabela(r), encoding="utf-8")
    print("validação do portão:", {k: round(float(v), 4) for k, v in r["validacao_portao"].items()})
    print(tabela(r))
    print("metades:", {m: (round(v["media"], 4), round(v["p95"], 4)) for m, v in r["metades_sem_repeticao"].items()})


if __name__ == "__main__":
    main()
