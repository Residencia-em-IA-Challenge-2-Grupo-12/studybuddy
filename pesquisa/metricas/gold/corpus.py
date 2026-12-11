"""Corpus padrão de teste: os mesmos artigos, com os mesmos trechos e o mesmo tau, em toda avaliação contra a ouro.

A ouro cresce e pode reprocessar um artigo. Sem um corpus fixo, duas medições em dias diferentes não são comparáveis.
`dataset/corpus/<nome>.json` guarda a lista dos artigos e o resumo (hash) do texto de cada um; a cópia dos trechos com
os vetores fica fora do Git, em `dados/corpus/`. O padrão é `PADRAO`; os anteriores ficam para refazer medições antigas.

    DATABASE_URL=... python -m metricas.gold.corpus conferir            # o banco tem exatamente o corpus padrão?
    DATABASE_URL=... python -m metricas.gold.corpus montar              # carrega a cópia em um banco de teste
    DATABASE_URL=... python -m metricas.gold.corpus congelar --nome X   # cria um corpus a partir da versão ativa
    python -m metricas.gold.corpus equilibrar --origem X --nome Y --por-tema 20 [--cota sono=40 ...]
                                                                        # corta X em no máximo N artigos por tema

Depois de criar um corpus novo, aponte `PADRAO` para ele e meça de novo o que for comparar.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import random
import re
from pathlib import Path

PESQUISA = Path(__file__).resolve().parents[2]
PADRAO = "ouro-teste-v2"
MANIFESTOS = PESQUISA / "metricas" / "dataset" / "corpus"
COPIAS = PESQUISA / "dados" / "corpus"
PUBLICACAO = ("versao_publicacao", "colecao", "embedding_model", "metrica_distancia", "tau", "chunk_size",
              "chunk_overlap", "versao_chunker", "total_docs", "total_chunks")

SQL_ARTIGOS = """
    SELECT content_sha256, min(tema), count(*),
           md5(string_agg(md5(texto), '' ORDER BY ordem_chunk, md5(texto)))
    FROM rag.chunks WHERE versao_publicacao = %s GROUP BY 1 ORDER BY 1
"""


class CorpusDiferente(RuntimeError):
    """O banco não tem o corpus padrão: a medição não seria comparável com as anteriores."""


def carregar(nome: str = PADRAO) -> dict:
    return json.loads((MANIFESTOS / f"{nome}.json").read_text(encoding="utf-8"))


def _novo(nome: str) -> tuple[Path, Path]:
    """Caminhos do manifesto e da cópia. Um corpus nunca é sobrescrito: medições antigas dependem dele."""
    manifesto, copia = MANIFESTOS / f"{nome}.json", COPIAS / f"{nome}.copy.gz"
    if manifesto.exists() or copia.exists():
        raise SystemExit(f"o corpus {nome!r} já existe: escolha outro nome")
    COPIAS.mkdir(parents=True, exist_ok=True)
    return manifesto, copia


def _gravar(caminho: Path, manifesto: dict) -> None:
    caminho.write_text(json.dumps(manifesto, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def escolher(artigos: dict[str, dict], obrigatorios: set[str], cotas: dict[str, int], semente: int = 42) -> list[str]:
    """Até `cotas[tema]` artigos de cada tema: primeiro os marcados no gabarito, depois um sorteio com semente fixa."""
    saida = []
    for tema in sorted(cotas):
        do_tema = sorted(a for a, v in artigos.items() if v["tema"] == tema)
        marcados = [a for a in do_tema if a in obrigatorios]
        if len(marcados) > cotas[tema]:
            raise SystemExit(f"a cota de {tema!r} ({cotas[tema]}) não cabe os {len(marcados)} artigos marcados")
        outros = [a for a in do_tema if a not in obrigatorios]
        random.Random(f"{semente}:{tema}").shuffle(outros)
        saida += marcados + outros[:cotas[tema] - len(marcados)]
    return sorted(saida)


def marcados_no_gabarito(artigos: dict[str, dict]) -> set[str]:
    from metricas.gold.metricas import carregar_perguntas

    curtos = {p["artigo_esperado"] for p in carregar_perguntas() if p.get("artigo_esperado")}
    return {a for a in artigos if f"artigo_{a[:12]}" in curtos}


def equilibrar(origem: str, nome: str, por_tema: int, cotas: dict[str, int], tau: float) -> dict:
    """Cria o corpus `nome` com um subconjunto de `origem`, copiando os mesmos trechos e vetores."""
    caminho, copia = _novo(nome)
    base = carregar(origem)
    temas = {v["tema"] for v in base["artigos"].values()}
    if estranhos := cotas.keys() - temas:
        raise SystemExit(f"tema desconhecido em --cota: {sorted(estranhos)}")
    cotas = {t: cotas.get(t, por_tema) for t in temas}
    ficam = set(escolher(base["artigos"], marcados_no_gabarito(base["artigos"]), cotas))
    i_sha = base["colunas"].split(", ").index("content_sha256")
    with gzip.open(COPIAS / f"{origem}.copy.gz", "rb") as entrada, gzip.open(copia, "wb") as saida:
        for linha in entrada:
            if linha.split(b"\t", i_sha + 1)[i_sha].decode() in ficam:
                saida.write(linha)
    artigos = {a: v for a, v in base["artigos"].items() if a in ficam}
    trechos = sum(v["trechos"] for v in artigos.values())
    manifesto = {**base, "nome": nome, "origem": origem, "cotas": cotas, "tau": tau,
                 "publicacao": {**base["publicacao"], "tau": tau, "total_docs": len(artigos), "total_chunks": trechos},
                 "total_artigos": len(artigos), "total_trechos": trechos, "artigos": artigos}
    _gravar(caminho, manifesto)
    return manifesto


def comparar(esperado: dict, artigos: dict[str, dict], tau: float) -> list[str]:
    """Diferenças entre o padrão e o que está no banco; lista vazia quando são iguais."""
    padrao = esperado["artigos"]
    faltam, sobram = padrao.keys() - artigos.keys(), artigos.keys() - padrao.keys()
    mudaram = [a for a in padrao.keys() & artigos.keys() if padrao[a]["hash"] != artigos[a]["hash"]]
    difs = [f"{len(l)} artigo(s) {rotulo}" for l, rotulo in
            ((faltam, "faltando"), (sobram, "a mais"), (mudaram, "com texto diferente")) if l]
    if abs(tau - esperado["tau"]) > 1e-6:
        difs.append(f"tau {tau} em vez de {esperado['tau']}")
    return difs


def _ler_banco(conexao) -> tuple[str, float, dict[str, dict]]:
    ativa = conexao.execute("SELECT versao_publicacao, tau FROM rag.publicacao_ativa").fetchone()
    if ativa is None:
        raise CorpusDiferente("nenhuma versão ativa em rag.publicacao_ativa")
    artigos = {sha: {"tema": tema, "trechos": n, "hash": h}
               for sha, tema, n, h in conexao.execute(SQL_ARTIGOS, (ativa[0],))}
    return ativa[0], float(ativa[1]), artigos


def conferir(conexao) -> str:
    """Devolve o nome do corpus padrão ou levanta `CorpusDiferente`."""
    esperado = carregar()
    versao, tau, artigos = _ler_banco(conexao)
    if difs := comparar(esperado, artigos, tau):
        raise CorpusDiferente(f"a versão ativa {versao!r} não é o corpus padrão {esperado['nome']!r}: {'; '.join(difs)}")
    return esperado["nome"]


def _colunas(conexao) -> str:
    return ", ".join(c for (c,) in conexao.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'rag' AND table_name = 'chunks' "
        "ORDER BY ordinal_position"))


def congelar(conexao, nome: str) -> dict:
    """Grava o manifesto e a cópia da versão ativa."""
    caminho, copia = _novo(nome)
    versao, tau, artigos = _ler_banco(conexao)
    colunas = _colunas(conexao)
    with gzip.open(copia, "wb") as f, conexao.cursor().copy(
            f"COPY (SELECT {colunas} FROM rag.chunks WHERE versao_publicacao = '{versao}' ORDER BY chunk_id) "
            "TO STDOUT") as saida:
        for bloco in saida:
            f.write(bloco)
    publicacao = conexao.execute(f"SELECT {', '.join(PUBLICACAO)} FROM rag.publicacao_ativa").fetchone()
    manifesto = {"nome": nome, "versao_ouro": versao, "tau": tau, "publicacao": dict(zip(PUBLICACAO, publicacao)), "total_artigos": len(artigos),
                 "total_trechos": sum(a["trechos"] for a in artigos.values()), "colunas": colunas, "artigos": artigos}
    _gravar(caminho, manifesto)
    return manifesto


def montar(conexao) -> str:
    """Troca a versão ativa de um banco de teste pelo corpus padrão. Recusa qualquer outro banco."""
    banco = conexao.info.dbname
    if not re.search(r"_teste?$", banco):
        raise SystemExit(f"{banco!r} não é um banco de teste (o nome precisa terminar em _test ou _teste)")
    esperado = carregar()
    copia = COPIAS / f"{esperado['nome']}.copy.gz"
    if not copia.exists():
        raise SystemExit(f"falta a cópia {copia}: ela não vai para o Git, peça a quem congelou o corpus")
    with conexao.transaction():
        conexao.execute("DELETE FROM rag.chunks WHERE versao_publicacao = %s", (esperado["versao_ouro"],))
        with gzip.open(copia, "rb") as f, conexao.cursor().copy(
                f"COPY rag.chunks ({esperado['colunas']}) FROM STDIN") as entrada:
            while bloco := f.read(1 << 20):
                entrada.write(bloco)
        conexao.execute("DELETE FROM rag.publicacao_ativa")
        conexao.execute(f"INSERT INTO rag.publicacao_ativa ({', '.join(PUBLICACAO)}) "
                        f"VALUES ({', '.join(['%s'] * len(PUBLICACAO))})", [esperado["publicacao"][c] for c in PUBLICACAO])
        return conferir(conexao)


def main() -> None:
    import psycopg

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("acao", choices=["conferir", "montar", "congelar", "equilibrar"])
    ap.add_argument("--nome", help="nome do corpus novo (congelar e equilibrar)")
    ap.add_argument("--origem", help="corpus a cortar (equilibrar)")
    ap.add_argument("--por-tema", type=int, default=20, help="máximo de artigos por tema (equilibrar)")
    ap.add_argument("--cota", action="append", default=[], metavar="TEMA=N", help="cota própria de um tema")
    ap.add_argument("--tau", type=float, help="corte do porteiro medido para o corpus novo (equilibrar)")
    args = ap.parse_args()
    if args.acao == "equilibrar":
        if not (args.nome and args.origem and args.tau):
            ap.error("equilibrar precisa de --origem, --nome e --tau (veja experimentos.corpus.cotas)")
        cotas = {t: int(n) for t, n in (c.split("=") for c in args.cota)}
        m = equilibrar(args.origem, args.nome, args.por_tema, cotas, args.tau)
        print(f"{m['nome']}: {m['total_artigos']} artigos, {m['total_trechos']} trechos, tau={m['tau']}")
        return
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conexao:
        if args.acao == "congelar":
            if not args.nome:
                ap.error("congelar precisa de --nome")
            m = congelar(conexao, args.nome)
            print(f"{m['nome']}: {m['total_artigos']} artigos, {m['total_trechos']} trechos, tau={m['tau']}")
            return
        try:
            print("corpus padrão:", (montar if args.acao == "montar" else conferir)(conexao))
        except CorpusDiferente as erro:
            raise SystemExit(f"erro: {erro}") from erro


if __name__ == "__main__":
    main()
