"""Linha de comando da esteira: python -m ingestao <comando>.

Por enquanto só a bronze: `baixar` lê uma lista de candidatos (JSONL) e grava os PDFs.
"""

import argparse
import json
from pathlib import Path

import httpx

from ingestao import bronze, config, db


def _baixar(args: argparse.Namespace) -> int:
    cfg = config.carregar()
    candidatos = list(bronze.ler_candidatos(args.candidatos))  # valida o arquivo inteiro antes de começar
    with db.conectar(cfg.database_url) as conexao:
        repo = db.RepositorioBronze(conexao)
        with db.Execucao(conexao, f"baixar {args.candidatos.name}") as execucao, httpx.Client(
            timeout=cfg.timeout, headers={"User-Agent": cfg.user_agent}
        ) as cliente:
            print(f"run_id {execucao.run_id}: {len(candidatos)} candidatos")
            resumo = bronze.ingerir(
                candidatos,
                repo,
                cliente,
                execucao.run_id,
                max_bytes=cfg.max_bytes,
                limite=args.limite,
                intervalo=cfg.intervalo,
                revisitar=args.revisitar,
            )
            execucao.resumo = resumo.como_dict()
        print("execução:", json.dumps(resumo.como_dict(), ensure_ascii=False))
        print("bronze:", json.dumps(repo.contagens(), ensure_ascii=False))
    return 0


def _relatorio(args: argparse.Namespace) -> int:
    cfg = config.carregar()
    with db.conectar(cfg.database_url) as conexao:
        print(json.dumps(db.RepositorioBronze(conexao).contagens(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestao")
    sub = parser.add_subparsers(dest="comando", required=True)

    p_baixar = sub.add_parser("baixar", help="baixa os PDFs da lista de candidatos para a bronze")
    p_baixar.add_argument("candidatos", type=Path, help="arquivo JSONL com um candidato por linha")
    p_baixar.add_argument("--limite", type=int, help="máximo de downloads nesta execução")
    p_baixar.add_argument(
        "--revisitar", action="store_true", help="baixa de novo URLs já gravadas (detecta conteúdo alterado)"
    )
    p_baixar.set_defaults(func=_baixar)

    p_rel = sub.add_parser("relatorio", help="contagens da bronze")
    p_rel.set_defaults(func=_relatorio)

    args = parser.parse_args(argv)
    return args.func(args)
