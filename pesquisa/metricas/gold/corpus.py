"""Corpus padrão de teste: os mesmos artigos, com os mesmos trechos e o mesmo tau, em toda avaliação contra a ouro.

A ouro cresce e pode reprocessar um artigo. Sem um corpus fixo, duas medições em dias diferentes não são comparáveis.
`dataset/corpus_ouro.json` guarda a lista dos artigos e o resumo (hash) do texto de cada um; a cópia dos trechos com os
vetores fica fora do Git, em `dados/corpus/`.

    DATABASE_URL=... python -m metricas.gold.corpus conferir            # o banco tem exatamente o corpus padrão?
    DATABASE_URL=... python -m metricas.gold.corpus montar              # carrega a cópia em um banco de teste
    DATABASE_URL=... python -m metricas.gold.corpus congelar --nome X   # cria um padrão novo a partir da versão ativa
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
from pathlib import Path

PESQUISA = Path(__file__).resolve().parents[2]
MANIFESTO = PESQUISA / "metricas" / "dataset" / "corpus_ouro.json"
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


def carregar() -> dict:
    return json.loads(MANIFESTO.read_text(encoding="utf-8"))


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
    """Grava o manifesto e a cópia da versão ativa. Não sobrescreve um padrão com o mesmo nome."""
    copia = COPIAS / f"{nome}.copy.gz"
    if copia.exists() or (MANIFESTO.exists() and carregar()["nome"] == nome):
        raise SystemExit(f"o corpus {nome!r} já existe: escolha outro nome")
    versao, tau, artigos = _ler_banco(conexao)
    colunas = _colunas(conexao)
    COPIAS.mkdir(parents=True, exist_ok=True)
    with gzip.open(copia, "wb") as f, conexao.cursor().copy(
            f"COPY (SELECT {colunas} FROM rag.chunks WHERE versao_publicacao = '{versao}' ORDER BY chunk_id) "
            "TO STDOUT") as saida:
        for bloco in saida:
            f.write(bloco)
    publicacao = conexao.execute(f"SELECT {', '.join(PUBLICACAO)} FROM rag.publicacao_ativa").fetchone()
    manifesto = {"nome": nome, "versao_ouro": versao, "tau": tau, "publicacao": dict(zip(PUBLICACAO, publicacao)), "total_artigos": len(artigos),
                 "total_trechos": sum(a["trechos"] for a in artigos.values()), "colunas": colunas, "artigos": artigos}
    MANIFESTO.write_text(json.dumps(manifesto, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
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
    ap.add_argument("acao", choices=["conferir", "montar", "congelar"])
    ap.add_argument("--nome", help="nome do padrão novo (só em congelar)")
    args = ap.parse_args()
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
