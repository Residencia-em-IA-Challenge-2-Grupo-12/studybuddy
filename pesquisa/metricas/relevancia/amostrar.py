"""Sorteia a amostra estratificada para validar o filtro de relevância da ingestão.

Estratos: tema x faixa de nota (<0.5, 0.5-0.6, 0.6-0.7, >=0.7). Cada tema recebe a mesma cota,
dividida entre as faixas; faixa com menos documentos que a cota entrega todos e a sobra vai para
as outras faixas do tema. Guarda o tamanho de cada estrato para ponderar as estimativas.

Gera dois arquivos:
- amostra.json: completa (nota, faixa, estrato), para a análise;
- amostra_cega.json: sem nota nem faixa, para a página de rotulagem.

Rodar a partir de pesquisa/:  python -m metricas.relevancia.amostrar --total 300
"""

import argparse
import json
import random
from pathlib import Path

import psycopg

FAIXAS = [("<0.5", 0.0, 0.5), ("0.5-0.6", 0.5, 0.6), ("0.6-0.7", 0.6, 0.7), (">=0.7", 0.7, 1.01)]
PASTA = Path(__file__).resolve().parent
MAX_RESUMO = 1500


def faixa_de(nota: float) -> str:
    return next(nome for nome, minimo, maximo in FAIXAS if minimo <= nota < maximo)


def alocar(populacao: dict[str, int], cota: int) -> dict[str, int]:
    """Divide a cota do tema entre as faixas, repassando a sobra das faixas pequenas."""
    alocado = {faixa: 0 for faixa in populacao}
    restante = cota
    abertas = [f for f in populacao if populacao[f] > 0]
    while restante > 0 and abertas:
        parte = max(1, restante // len(abertas))
        for faixa in list(abertas):
            extra = min(parte, populacao[faixa] - alocado[faixa], restante)
            alocado[faixa] += extra
            restante -= extra
            if alocado[faixa] >= populacao[faixa]:
                abertas.remove(faixa)
            if restante == 0:
                break
    return alocado


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--total", type=int, default=300)
    parser.add_argument("--semente", type=int, default=20261202)
    parser.add_argument("--database-url", default="postgresql://studybuddy:studybuddy@localhost:5433/studybuddy")
    args = parser.parse_args()

    with psycopg.connect(args.database_url) as conexao:
        linhas = conexao.execute(
            """
            SELECT id, tema, relevancia, fonte, metadados->>'titulo', metadados->>'resumo',
                   metadados->>'ano', coalesce(metadados->>'revista', ''), doi
            FROM bronze.candidatos
            WHERE relevancia IS NOT NULL
              AND coalesce(metadados->>'titulo', '') <> '' AND length(coalesce(metadados->>'resumo', '')) >= 200
            ORDER BY id
            """
        ).fetchall()

    por_estrato: dict[tuple[str, str], list] = {}
    for linha in linhas:
        por_estrato.setdefault((linha[1], faixa_de(linha[2])), []).append(linha)
    temas = sorted({tema for tema, _ in por_estrato})
    cota_tema = args.total // len(temas)

    sorteio = random.Random(args.semente)
    amostra, estratos = [], []
    for tema in temas:
        populacao = {faixa: len(por_estrato.get((tema, faixa), [])) for faixa, _, _ in FAIXAS}
        for faixa, n in alocar(populacao, cota_tema).items():
            escolhidos = sorteio.sample(por_estrato.get((tema, faixa), []), n)
            estratos.append({"tema": tema, "faixa": faixa, "populacao": populacao[faixa], "amostra": n})
            for i, tema_, nota, fonte, titulo, resumo, ano, revista, doi in escolhidos:
                amostra.append({
                    "id": str(i), "tema": tema_, "faixa": faixa, "relevancia": round(nota, 4), "fonte": fonte,
                    "titulo": titulo.strip(), "resumo": resumo.strip()[:MAX_RESUMO], "ano": ano,
                    "revista": revista, "doi": doi,
                })
    sorteio.shuffle(amostra)

    (PASTA / "amostra.json").write_text(
        json.dumps({"semente": args.semente, "estratos": estratos, "itens": amostra}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    cega = [{k: v for k, v in item.items() if k not in ("faixa", "relevancia", "fonte")} for item in amostra]
    (PASTA / "amostra_cega.json").write_text(json.dumps(cega, ensure_ascii=False), encoding="utf-8")
    print(f"{len(amostra)} itens em {len(estratos)} estratos")
    for e in estratos:
        print(f"  {e['tema']:20} {e['faixa']:8} {e['amostra']:3} de {e['populacao']}")


if __name__ == "__main__":
    main()
