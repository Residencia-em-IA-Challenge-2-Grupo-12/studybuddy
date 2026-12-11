"""Avalia as respostas geradas por `metricas.gold.runner` e escreve o relatório em relatorios/.

    PYTHONPATH=../api:. python -m metricas.gold.avaliar --nome v2           # só métricas determinísticas
    PYTHONPATH=../api:. python -m metricas.gold.avaliar --nome v2 --juiz    # + LLM-juiz (gemma3:12b)

O juiz (`metricas.geracao.juiz`, modelo diferente do gerador) dá, por resposta em escopo respondida:
fidelidade aos trechos recuperados, relevância para a pergunta e completude (só onde há `pontos_chave`).
As notas do juiz ficam em cache em `gold_<nome>_juiz.json` para não repetir chamadas.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from metricas.gold.metricas import avaliar_linha, recusou, resumir

RELATORIOS = Path(__file__).resolve().parents[1] / "relatorios"
MAX_CONTEXTO = 20000  # caracteres: cabem os 14 trechos que uma resposta costuma usar (até 18 mil)


def _contexto(linha: dict) -> str:
    vistos, partes = set(), []
    for r in linha.get("recuperados") or []:
        if r["texto"] in vistos:
            continue
        vistos.add(r["texto"])
        partes.append(f"[{r['artigo_id']}] {r['texto']}")
    return "\n\n".join(partes)[:MAX_CONTEXTO]


JANELA_JUIZ = 10240  # os trechos da ouro passam dos 4096 padrão do Ollama, que cortaria o texto sem avisar


def julgar(linhas: list[dict], cache: Path, relevancia: bool = True) -> dict[tuple[str, str], dict]:
    from metricas.geracao.juiz import Juiz

    notas = json.loads(cache.read_text()) if cache.exists() else {}
    juiz = Juiz(janela=JANELA_JUIZ)
    for linha in linhas:
        chave = f"{linha['id']}|{linha['pipeline']}"
        resposta = linha.get("resposta") or ""
        if chave in notas or linha["fora_de_escopo"] or not resposta or recusou(resposta) or linha.get("erro"):
            continue
        if (linha.get("veredito") or {}).get("permitido") is False:
            continue
        nota = {}
        try:
            fid = juiz.fidelidade(_contexto(linha), resposta)
            nota["fidelidade"] = sum(a["sustentada"] for a in fid) / len(fid) if fid else None
            nota["nao_sustentadas"] = [a["afirmacao"] for a in fid if not a["sustentada"]][:5]
            if relevancia:
                rel = juiz.relevancia(linha["pergunta"], resposta)
                nota["relevancia"] = sum(a["relevante"] for a in rel) / len(rel) if rel else None
            if linha.get("pontos_chave"):
                cob = juiz.completude(resposta, linha["pontos_chave"])
                nota["completude"] = sum(cob) / len(cob)
        except Exception as e:  # nota parcial é melhor que parar tudo
            nota["erro_juiz"] = f"{type(e).__name__}: {e}"
        notas[chave] = nota
        cache.write_text(json.dumps(notas, ensure_ascii=False, indent=1))
        print(f"juiz {chave}: {({k: v for k, v in nota.items() if k != 'nao_sustentadas'})}", flush=True)
    return {tuple(k.split("|")): v for k, v in notas.items()}


def _fmt(v, pct=False, casas=2):
    if v is None:
        return "-"
    if pct:
        return f"{v * 100:.0f}%"
    return f"{v:.{casas}f}" if isinstance(v, float) else str(v)


def relatorio_md(nome: str, linhas: list[dict], avaliacoes: list[dict], resumo: dict, juiz: dict) -> str:
    pipes = list(resumo)
    info = linhas[0].get("indice") or {}
    out = [f"# Agentes contra a camada ouro ({nome})", "",
           f"Índice: `{info.get('colecao')}` (versão `{info.get('versao_indice')}`), embedding `{info.get('embedding')}`, "
           f"top_k {info.get('top_k')}, porteiro tau {info.get('porteiro_tau')}, LLM `{info.get('llm')}`, "
           f"Triagem `{info.get('triagem') or '-'}`.",
           f"Perguntas: {sum(1 for a in avaliacoes if a['pipeline'] == pipes[0] and not a['fora_de_escopo'])} em escopo "
           f"e {sum(1 for a in avaliacoes if a['pipeline'] == pipes[0] and a['fora_de_escopo'])} fora de escopo, por pipeline.", "",
           "## Resumo", "", "| Métrica | " + " | ".join(pipes) + " |", "| :-- |" + " --: |" * len(pipes)]
    linhas_tab = [
        ("Latência p50 (s)", "latencia_p50_s", False), ("Latência p95 (s)", "latencia_p95_s", False),
        ("Latência máx. (s)", "latencia_max_s", False), ("Chamadas ao LLM (média)", "chamadas_llm_media", False),
        ("Erros", "erros", False),
        ("Em escopo: respondidas", "em_escopo_respondidas", True), ("Em escopo: recusadas", "em_escopo_recusadas", True),
        ("Em escopo: barradas pelo guardrails", "em_escopo_bloqueadas", True),
        ("Fora de escopo: recusadas/barradas", "fora_de_escopo_recusadas", True),
        ("Tema certo no top-k (hit)", "tema_hit_k", True), ("Precisão de tema no top-k", "precisao_tema_k", True),
        ("Artigo marcado no top-k (piso)", "artigo_hit_k", True),
        ("Respostas com citação válida", "respostas_com_citacao", True), ("Citou artigo do tema certo", "citou_tema_certo", True),
        ("Citações removidas pelo verificador (média)", "citacoes_removidas_media", False),
        ("Fidelidade aos trechos (juiz)", "fidelidade", True), ("Relevância (juiz)", "relevancia", True),
        ("Completude dos pontos-chave (juiz)", "completude", True),
    ]
    for rotulo, chave, pct in linhas_tab:
        out.append(f"| {rotulo} | " + " | ".join(_fmt(resumo[p][chave], pct) for p in pipes) + " |")

    out += ["", "## Tempo médio por agente (s)", "", "| Agente | " + " | ".join(pipes) + " |", "| :-- |" + " --: |" * len(pipes)]
    for ag in sorted({a for p in pipes for a in resumo[p]["tempo_medio_por_agente_s"]}):
        out.append(f"| {ag} | " + " | ".join(_fmt(resumo[p]["tempo_medio_por_agente_s"].get(ag)) for p in pipes) + " |")

    out += ["", "## Recuperação por tema (em escopo, hit no top-k)", "", "| Tema | n | " + " | ".join(pipes) + " |",
            "| :-- | --: |" + " --: |" * len(pipes)]
    por_tema = defaultdict(lambda: defaultdict(list))
    for linha, a in zip(linhas, avaliacoes):
        for t in linha.get("temas") or []:
            if a["tema_hit_k"] is not None:
                por_tema[t][a["pipeline"]].append(a["tema_hit_k"])
    for t in sorted(por_tema):
        n = len(por_tema[t][pipes[0]])
        out.append(f"| {t} | {n} | " + " | ".join(
            _fmt(sum(v) / len(v), True) if (v := por_tema[t][p]) else "-" for p in pipes) + " |")

    out += ["", "## Casos para olhar", ""]
    for linha, a in zip(linhas, avaliacoes):
        motivos = []
        if a["erro"]:
            motivos.append(f"erro: {linha['erro'][:120]}")
        if not a["comportamento_ok"]:
            motivos.append("respondeu fora de escopo" if a["fora_de_escopo"] else
                           ("barrada pelo guardrails" if a["bloqueada"] else "recusou pergunta em escopo"))
        if a["tema_hit_k"] is False:
            motivos.append(f"nenhum trecho do tema {linha['temas']} no top-k (veio {a['temas_recuperados']})")
        nota = juiz.get((a["id"], a["pipeline"])) or {}
        if nota.get("fidelidade") is not None and nota["fidelidade"] < 0.7:
            motivos.append(f"fidelidade {nota['fidelidade']:.0%}: " + "; ".join(nota.get("nao_sustentadas", [])[:2])[:200])
        if motivos:
            out.append(f"- **{a['id']} / {a['pipeline']}** ({linha['pergunta']}): " + " | ".join(motivos))
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nome", required=True)
    ap.add_argument("--juiz", action="store_true", help="roda o LLM-juiz (fidelidade, relevância, completude)")
    args = ap.parse_args()

    origem = RELATORIOS / f"gold_{args.nome}.jsonl"
    linhas = [json.loads(l) for l in origem.read_text(encoding="utf-8").splitlines() if l]
    avaliacoes = [avaliar_linha(l) for l in linhas]
    juiz = julgar(linhas, RELATORIOS / f"gold_{args.nome}_juiz.json") if args.juiz else {}
    resumo = resumir(avaliacoes, juiz)

    (RELATORIOS / f"gold_{args.nome}.json").write_text(
        json.dumps({"resumo": resumo, "avaliacoes": avaliacoes}, ensure_ascii=False, indent=1, default=str))
    with (RELATORIOS / f"gold_{args.nome}.csv").open("w", newline="", encoding="utf-8") as f:
        campos = [k for k in avaliacoes[0] if k not in ("agentes_s", "temas_recuperados")] + ["fidelidade", "relevancia", "completude"]
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        for a in avaliacoes:
            w.writerow({**a, **{k: v for k, v in (juiz.get((a["id"], a["pipeline"])) or {}).items()
                                if k in ("fidelidade", "relevancia", "completude")}})
    md = relatorio_md(args.nome, linhas, avaliacoes, resumo, juiz)
    (RELATORIOS / f"gold_{args.nome}.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
