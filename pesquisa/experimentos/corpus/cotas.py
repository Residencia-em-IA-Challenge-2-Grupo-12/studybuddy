"""Quantos artigos por tema? Compara cotas a partir dos mesmos 665 artigos, com a mesma medição de `tamanho.py`.

Cada cota é medida com a seleção que iria para o corpus (semente 42) e com 300 outras, para separar o efeito da cota do
efeito dos artigos sorteados. O tau é calibrado como no portão de publicação, nas 42 perguntas dele.

    PYTHONPATH=../api:..:. python -m experimentos.corpus.cotas      # a partir de pesquisa/; escreve cotas.json e cotas.md
"""
from __future__ import annotations

import json

import numpy as np

from experimentos.corpus.tamanho import ORIGEM, PASTA, SORTEIOS, Estudo, resumir
from metricas.gold.corpus import carregar, escolher, marcados_no_gabarito
from metricas.gold.metricas import DATASET

COTAS = (15, 20, 25, 30, 40, 60, 100, 385)


def main() -> None:
    e, artigos = Estudo(), carregar(ORIGEM)["artigos"]
    obrigatorios = marcados_no_gabarito(artigos)
    temas = sorted({v["tema"] for v in artigos.values()})
    posicao = {a: i for i, a in enumerate(e.artigos)}
    novas = {p["id"] for p in json.loads((DATASET / "gabarito_ouro.json").read_text(encoding="utf-8"))["perguntas"]}
    portao = np.array([i for i, p in enumerate(e.perguntas) if p["id"] not in novas])
    r = {}
    for cota in COTAS:
        def base(semente: int) -> np.ndarray:
            return np.array([posicao[a] for a in escolher(artigos, obrigatorios, dict.fromkeys(temas, cota), semente)])

        b = base(42)
        por_tema = np.bincount(e.tema_art[b])
        r[cota] = {"artigos": len(b), "trechos": int(e.trechos_por_artigo[b].sum()), "por_tema": dict(zip(temas, por_tema.tolist())),
                   "maior_tema": float(por_tema.max() / len(b)), "escolhida": e.medir(b), "tau_portao": e.medir(b, portao)["tau"],
                   "sorteios": resumir([e.medir(base(s)) for s in range(SORTEIOS)])}
    (PASTA / "cotas.json").write_text(json.dumps(r, ensure_ascii=False, indent=1, default=float) + "\n", encoding="utf-8")
    md = ["| Máximo por tema | Artigos | Trechos | Maior tema | Tema certo no top-5 | Artigo marcado no top-5 | MRR | AUC | Recusa sem erro | Tau do portão |",
          "| --: |" + " --: |" * 9]
    for cota, x in r.items():
        s, m = x["sorteios"], x["escolhida"]
        faixa = lambda k: f"{m[k]:.3f} ({s[k]['p5']:.3f} a {s[k]['p95']:.3f})"  # noqa: E731
        md.append(f"| {cota} | {x['artigos']} | {x['trechos']} | {x['maior_tema']:.0%} | " + " | ".join(
            faixa(k) for k in ("tema_5", "artigo_5", "artigo_mrr", "auc", "recusa_sem_erro")) + f" | {x['tau_portao']:.4f} |")
    (PASTA / "cotas.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
