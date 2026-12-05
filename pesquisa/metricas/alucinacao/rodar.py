"""Aplica as checagens determinísticas às saídas salvas do Analysis ([0.4], etapa A). Sem LLM: roda no CI.

Junta cada registro de `experimentos/modelos/resultados/analysis/*.jsonl` (a resposta) com a foto do caso em
`casos_analysis.json` (contexto e blocos que o modelo recebeu) e mede, por configuração:

  - `taxa_sem_base`: fração dos números/horários/datas da resposta que não estão no contexto;
  - `respostas_com_valor_sem_base`: fração das respostas com ao menos um valor sem base;
  - `consistencia_grade`: fração das respostas que só citam dias e horários da grade.

    python -m metricas.alucinacao.rodar             # grava relatorios/alucinacao_analysis.{json,md}
    python -m metricas.alucinacao.rodar --sem-gravar
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import consistencia_grade, numeros

PESQUISA = Path(__file__).resolve().parents[2]
RESULTADOS = PESQUISA / "experimentos" / "modelos" / "resultados" / "analysis"
CASOS = Path(__file__).parent / "casos_analysis.json"
RELATORIOS = PESQUISA / "metricas" / "relatorios"


def avaliar_registro(registro: dict, caso: dict) -> dict:
    resposta = registro.get("resposta") or ""
    n = numeros.checar(resposta, caso["contexto"])
    g = consistencia_grade.checar(resposta, caso["blocos"])
    return {"caso": registro["caso"], "valores": n["valores"], "sem_base": n["sem_base"],
            "taxa_sem_base": n["taxa_sem_base"], **g}


def _media(valores: list[float]) -> float | None:
    return round(sum(valores) / len(valores), 4) if valores else None


def avaliar(resultados: Path = RESULTADOS, casos: Path = CASOS) -> dict:
    fotos = json.loads(casos.read_text(encoding="utf-8"))
    por_config: dict[str, dict] = {}
    for arquivo in sorted(resultados.glob("*.jsonl")):
        itens, sem_foto = [], 0
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            registro = json.loads(linha)
            if not registro.get("resposta"):
                continue
            if registro["caso"] not in fotos:
                sem_foto += 1
                continue
            itens.append(avaliar_registro(registro, fotos[registro["caso"]]))
        if not itens:
            continue
        com_valores = [i for i in itens if i["valores"]]
        por_config[arquivo.stem] = {
            "respostas": len(itens),
            "sem_foto": sem_foto,
            "taxa_sem_base": _media([i["taxa_sem_base"] for i in com_valores]),
            "respostas_com_valor_sem_base": _media([float(bool(i["sem_base"])) for i in itens]),
            "consistencia_grade": _media([float(i["consistente"]) for i in itens]),
            "exemplos": [i for i in itens if i["sem_base"] or not i["consistente"]][:5],
        }
    return por_config


def markdown(por_config: dict) -> str:
    linhas = [
        "# Alucinação determinística do Analysis ([0.4], etapa A)", "",
        "Gerado por `python -m metricas.alucinacao.rodar` sobre `experimentos/modelos/resultados/analysis/`.",
        "Valor sem base não prova erro (pode ser uma conta certa), mas aponta onde olhar.", "",
        "| Configuração | Respostas | Valores sem base | Respostas com valor sem base | Consistência com a grade |",
        "| :-- | --: | --: | --: | --: |",
    ]
    def pct(v):
        return "–" if v is None else f"{v:.0%}"
    for nome, r in sorted(por_config.items()):
        linhas.append(f"| {nome} | {r['respostas']} | {pct(r['taxa_sem_base'])} | "
                      f"{pct(r['respostas_com_valor_sem_base'])} | {pct(r['consistencia_grade'])} |")
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--sem-gravar", action="store_true")
    args = p.parse_args(argv)
    por_config = avaliar()
    if not args.sem_gravar:
        (RELATORIOS / "alucinacao_analysis.json").write_text(
            json.dumps(por_config, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (RELATORIOS / "alucinacao_analysis.md").write_text(markdown(por_config), encoding="utf-8")
    print(markdown(por_config))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
