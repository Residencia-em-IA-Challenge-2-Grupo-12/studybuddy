"""Mesmas 110 perguntas, mesma camada ouro, modelo diferente: compara as configurações no assistente real.

    DATABASE_URL=postgresql://... OLLAMA_BASE_URL=http://localhost:11434 \\
      python -m experimentos.modelos.diversidade.gold                 # gera as respostas (retoma de onde parou)
    python -m experimentos.modelos.diversidade.gold --tabela [--juiz 3] # resume em gold.json e gold.md

Cada configuração roda em um processo próprio, porque a API guarda o cliente do modelo em cache. O banco precisa ter a
versão da ouro publicada em `rag.chunks` e ativa em `rag.publicacao_ativa`.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

PASTA = Path(__file__).parent
PESQUISA = PASTA.parents[2]
GUARDA = ("OLLAMA_GUARDRAILS_MODEL", "OLLAMA_MODERACAO_MODEL")
ESCRITA = ("OLLAMA_LLM_MODEL", "OLLAMA_TRIAGEM_MODEL")


def _config(guarda: str, escrita: str) -> dict[str, str]:
    return {**dict.fromkeys(GUARDA, guarda), **dict.fromkeys(ESCRITA, escrita)}


CONFIGS = {
    "atual": _config("qwen3:4b-q8_0", "qwen3:8b"),
    "um_qwen3_8b": _config("qwen3:8b", "qwen3:8b"),
    "um_llama31_8b": _config("llama3.1:8b", "llama3.1:8b"),
    "um_qwen35_4b": _config("qwen3.5:4b", "qwen3.5:4b"),
    "um_gemma4_e4b": _config("gemma4:e4b", "gemma4:e4b"),
}


def respostas(nome: str) -> Path:
    return PASTA / "respostas" / f"{nome}.jsonl"


def gerar(nomes: list[str], limite: int | None) -> None:
    subprocess.run([sys.executable, "-c", "from metricas.gold.runner import exigir_corpus_padrao as e; e()"], cwd=PESQUISA,
                   env={**os.environ, "PYTHONPATH": os.pathsep.join([str(PESQUISA.parent / "api"), str(PESQUISA)])}, check=True)
    for nome in nomes:
        print(f"== {nome} {CONFIGS[nome]}", flush=True)
        codigo = ("from pathlib import Path; from metricas.gold.runner import rodar; "
                  f"rodar(Path({str(respostas(nome))!r}), ['agentes'], {limite!r})")
        ambiente = {**os.environ, **CONFIGS[nome], "AUDITORIA_ATIVA": "false",
                    "PYTHONPATH": os.pathsep.join([str(PESQUISA.parent / "api"), str(PESQUISA)])}
        subprocess.run([sys.executable, "-c", codigo], cwd=PESQUISA, env=ambiente, check=True)


def amostra_do_juiz(linhas: list[dict], por_tema: int) -> list[str]:
    """As primeiras `por_tema` perguntas de cada tema, com pontos-chave: as mesmas para todas as configurações."""
    por: dict[str, list[str]] = {}
    for l in linhas:
        if not l["fora_de_escopo"] and l["pontos_chave"]:
            por.setdefault(l["temas"][0], []).append(l["id"])
    return [ids[i] for i in range(por_tema) for ids in por.values() if i < len(ids)]


def tabela(nomes: list[str], juiz_por_tema: int) -> None:
    from metricas.gold.avaliar import julgar
    from metricas.gold.metricas import avaliar_linha, resumir

    campos = [("Latência p50 (s)", "latencia_p50_s", 0), ("Latência p95 (s)", "latencia_p95_s", 0),
              ("Em escopo: respondidas", "em_escopo_respondidas", 1), ("Em escopo: recusadas", "em_escopo_recusadas", 1),
              ("Em escopo: barradas pelo guardrails", "em_escopo_bloqueadas", 1),
              ("Fora de escopo: recusadas ou barradas", "fora_de_escopo_recusadas", 1),
              ("Tema certo no top-5", "tema_hit_k", 1),
              ("Artigo marcado no top-5 (piso)", "artigo_hit_k", 1), ("Respostas com citação válida", "respostas_com_citacao", 1),
              ("Citou artigo do tema certo", "citou_tema_certo", 1),
              ("Citações removidas por resposta", "citacoes_removidas_media", 0),
              ("Fidelidade aos trechos (juiz)", "fidelidade", 1), ("Completude (juiz)", "completude", 1),
              ("Respostas julgadas", "julgadas", 0),
              ("Erros", "erros", 0)]
    todas = {n: [json.loads(l) for l in respostas(n).read_text(encoding="utf-8").splitlines() if l]
             for n in nomes if respostas(n).exists()}
    caches = {n: respostas(n).with_name(f"{n}_juiz.json") for n in todas}
    # Uma pergunta por vez em todas as configurações: se o tempo acabar, a comparação parcial continua justa.
    for id_ in amostra_do_juiz(next(iter(todas.values())), juiz_por_tema) if juiz_por_tema else []:
        for nome, linhas in todas.items():
            julgar([l for l in linhas if l["id"] == id_], caches[nome], relevancia=False)
    resumos = {}
    for nome, linhas in todas.items():
        notas = julgar([], caches[nome]) if caches[nome].exists() else {}
        resumos[nome] = resumir([avaliar_linha(l) for l in linhas], notas)["agentes"]
        resumos[nome]["julgadas"] = sum(n.get("fidelidade") is not None for n in notas.values())
    (PASTA / "gold.json").write_text(json.dumps(resumos, ensure_ascii=False, indent=1), encoding="utf-8")

    def valor(v, pct):
        return "-" if v is None else f"{v:.0%}" if pct else f"{v:.2f}" if isinstance(v, float) else str(v)

    md = ["| Métrica | " + " | ".join(resumos) + " |", "| :-- |" + " --: |" * len(resumos)]
    md += [f"| {r} | " + " | ".join(valor(resumos[n][c], p) for n in resumos) + " |" for r, c, p in campos]
    (PASTA / "gold.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--configs", nargs="*", default=list(CONFIGS), choices=list(CONFIGS))
    ap.add_argument("--limite", type=int)
    ap.add_argument("--tabela", action="store_true")
    ap.add_argument("--juiz", type=int, default=0, metavar="N", help="julga N perguntas por tema com o gemma3:12b")
    args = ap.parse_args()
    if args.tabela:
        tabela(args.configs, args.juiz)
    else:
        gerar(args.configs, args.limite)


if __name__ == "__main__":
    main()
