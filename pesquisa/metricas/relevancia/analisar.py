"""Analisa os rótulos da página de rotulagem contra a nota de relevância (bge-m3).

Entrada: amostra.json (com nota e estrato) e a pasta com os rótulos exportados da página
(um JSON por pessoa: {"itens": {id: "util"|"parcial"|"inutil"}}).

Saídas por tema, ponderadas pelo tamanho dos estratos (a amostra não é proporcional):
- precisao: entre os candidatos acima do corte, fração útil (parcial conta meio);
- perda: entre os abaixo do corte, fração útil;
- melhor corte: o que maximiza o F1 de "útil" na amostra;
- kappa de Cohen entre as pessoas (rótulo consensual = maioria; empate fica de fora).

Rodar a partir de pesquisa/:  python -m metricas.relevancia.analisar --rotulos <pasta> [--corte 0.6]
"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

PASTA = Path(__file__).resolve().parent
VALOR = {"util": 1.0, "parcial": 0.5, "inutil": 0.0}


def kappa(pares: list[tuple[str, str]]) -> float | None:
    """Kappa de Cohen para dois avaliadores sobre os mesmos itens."""
    if not pares:
        return None
    n = len(pares)
    observado = sum(a == b for a, b in pares) / n
    ca, cb = Counter(a for a, _ in pares), Counter(b for _, b in pares)
    esperado = sum(ca[k] * cb[k] for k in VALOR) / n**2
    return 1.0 if esperado == 1 else (observado - esperado) / (1 - esperado)


def consenso(rotulos: list[str]) -> str | None:
    contagem = Counter(rotulos).most_common()
    if not contagem or (len(contagem) > 1 and contagem[0][1] == contagem[1][1]):
        return None
    return contagem[0][0]


def media_ponderada(itens: list[dict], pesos: dict[tuple, float]) -> float | None:
    total = sum(pesos[(i["tema"], i["faixa"])] for i in itens)
    if not total:
        return None
    return sum(pesos[(i["tema"], i["faixa"])] * VALOR[i["rotulo"]] for i in itens) / total


def melhor_corte(itens: list[dict]) -> tuple[float, float] | None:
    """Corte que maximiza o F1 de 'útil' (sem ponderar: é uma escolha de limiar, não uma estimativa)."""
    uteis = sum(i["rotulo"] == "util" for i in itens)
    if not uteis:
        return None
    melhor = None
    for corte in sorted({i["relevancia"] for i in itens}):
        acima = [i for i in itens if i["relevancia"] >= corte]
        vp = sum(i["rotulo"] == "util" for i in acima)
        if not vp:
            continue
        precisao, recall = vp / len(acima), vp / uteis
        f1 = 2 * precisao * recall / (precisao + recall)
        if melhor is None or f1 > melhor[1]:
            melhor = (corte, f1)
    return melhor


def analisar(amostra: dict, por_pessoa: dict[str, dict[str, str]], corte: float) -> dict:
    # peso de cada item = tamanho do estrato / itens amostrados nele
    pesos = {(e["tema"], e["faixa"]): e["populacao"] / e["amostra"] for e in amostra["estratos"] if e["amostra"]}
    pessoas = sorted(por_pessoa)
    itens = []
    for item in amostra["itens"]:
        rotulos = [por_pessoa[p][item["id"]] for p in pessoas if item["id"] in por_pessoa[p]]
        rotulo = consenso(rotulos)
        if rotulo:
            itens.append({**item, "rotulo": rotulo})

    concordancia = {}
    for i, a in enumerate(pessoas):
        for b in pessoas[i + 1:]:
            comuns = set(por_pessoa[a]) & set(por_pessoa[b])
            k = kappa([(por_pessoa[a][x], por_pessoa[b][x]) for x in comuns])
            concordancia[f"{a} x {b}"] = {"itens": len(comuns), "kappa": None if k is None else round(k, 3)}

    por_tema = defaultdict(list)
    for item in itens:
        por_tema[item["tema"]].append(item)
    temas = {}
    for tema, lista in sorted(por_tema.items()):
        acima = [i for i in lista if i["relevancia"] >= corte]
        abaixo = [i for i in lista if i["relevancia"] < corte]
        mc = melhor_corte(lista)
        temas[tema] = {
            "rotulados": len(lista),
            "precisao_acima_do_corte": _r(media_ponderada(acima, pesos)),
            "util_abaixo_do_corte": _r(media_ponderada(abaixo, pesos)),
            "melhor_corte": None if mc is None else {"corte": round(mc[0], 3), "f1": round(mc[1], 3)},
            "rotulos": dict(Counter(i["rotulo"] for i in lista)),
        }
    acima = [i for i in itens if i["relevancia"] >= corte]
    return {
        "corte": corte,
        "pessoas": len(pessoas),
        "itens_com_consenso": len(itens),
        "precisao_geral_acima_do_corte": _r(media_ponderada(acima, pesos)),
        "concordancia": concordancia,
        "por_tema": temas,
    }


def _r(valor: float | None) -> float | None:
    return None if valor is None else round(valor, 3)


def carregar_rotulos(pasta: Path) -> dict[str, dict[str, str]]:
    """Um JSON por pessoa (como o ArtifactData exporta com out_dir: <pasta>/rotulos/<id>.json)."""
    por_pessoa = {}
    for arquivo in sorted(pasta.rglob("*.json")):
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        itens = (dados.get("data") or dados).get("itens") or {}
        if itens:
            por_pessoa[arquivo.stem] = itens
    return por_pessoa


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rotulos", type=Path, required=True)
    parser.add_argument("--corte", type=float, default=0.6)
    args = parser.parse_args()
    amostra = json.loads((PASTA / "amostra.json").read_text(encoding="utf-8"))
    resultado = analisar(amostra, carregar_rotulos(args.rotulos), args.corte)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
