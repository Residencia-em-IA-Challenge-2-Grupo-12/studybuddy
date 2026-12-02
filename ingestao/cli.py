"""Linha de comando da esteira: python -m ingestao <comando>.

- `buscar`: consulta as APIs abertas e grava a lista de candidatos (JSONL);
- `baixar`: lê a lista e grava os PDFs na bronze;
- `tudo`: buscar + baixar;
- `relatorio`: contagens da bronze.
"""

import argparse
import json
from functools import partial
from pathlib import Path

import httpx

from ingestao import bronze, busca, config, db
from ingestao.fontes import europepmc, openalex, unpaywall
from ingestao.fontes.base import ClienteFonte
from ingestao.ritmo import Espacador

PASTA = Path(__file__).resolve().parent
CONSULTAS = PASTA / "consultas.yaml"
CANDIDATOS = PASTA / "candidatos.jsonl"


def _cliente(cfg: config.Config) -> httpx.Client:
    return httpx.Client(timeout=cfg.timeout, headers={"User-Agent": cfg.user_agent})


def _buscar(args: argparse.Namespace) -> int:
    cfg = config.carregar()
    temas = busca.carregar_consultas(args.consultas)
    if args.tema:
        temas = [t for t in temas if t.id == args.tema]
        if not temas:
            raise SystemExit(f"tema desconhecido: {args.tema}")
    if not cfg.contato_email:
        print("aviso: INGESTAO_CONTATO_EMAIL vazio; Unpaywall não será consultado")
    if not cfg.openalex_api_key:
        print("aviso: INGESTAO_OPENALEX_API_KEY vazio; OpenAlex devolve só uma página por termo")

    with _cliente(cfg) as cliente:
        http = ClienteFonte(cliente, intervalo=cfg.intervalo)
        completar = partial(unpaywall.pdf_aberto, http, email=cfg.contato_email) if cfg.contato_email else None
        buscadores = {
            "openalex": partial(
                openalex.buscar, http, mailto=cfg.contato_email, api_key=cfg.openalex_api_key, completar=completar
            ),
            "europepmc": partial(europepmc.buscar, http),
        }
        print(f"buscando {len(temas)} temas")
        candidatos = busca.buscar(temas, buscadores, limite=args.limite)
    total = busca.gravar_jsonl(candidatos, args.saida)
    print(f"{total} candidatos em {args.saida}")
    return 0


def _baixar(args: argparse.Namespace) -> int:
    cfg = config.carregar()
    candidatos = list(bronze.ler_candidatos(args.candidatos))  # valida o arquivo inteiro antes de começar
    with db.conectar(cfg.database_url) as conexao:
        repo = db.RepositorioBronze(conexao)
        with db.Execucao(conexao, f"baixar {args.candidatos.name}") as execucao, _cliente(cfg) as cliente:
            print(f"run_id {execucao.run_id}: {len(candidatos)} candidatos")
            resumo = bronze.ingerir(
                candidatos,
                repo,
                cliente,
                execucao.run_id,
                max_bytes=cfg.max_bytes,
                limite=args.limite,
                espacador=Espacador(cfg.intervalo),
                revisitar=args.revisitar,
            )
            execucao.resumo = resumo.como_dict()
        print("execução:", json.dumps(resumo.como_dict(), ensure_ascii=False))
        print("bronze:", json.dumps(repo.contagens(), ensure_ascii=False))
    return 0


def _tudo(args: argparse.Namespace) -> int:
    _buscar(argparse.Namespace(consultas=args.consultas, saida=args.saida, tema=args.tema, limite=None))
    return _baixar(argparse.Namespace(candidatos=args.saida, limite=args.limite, revisitar=False))


def _relatorio(args: argparse.Namespace) -> int:
    cfg = config.carregar()
    with db.conectar(cfg.database_url) as conexao:
        print(json.dumps(db.RepositorioBronze(conexao).contagens(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ingestao")
    sub = parser.add_subparsers(dest="comando", required=True)

    def opcoes_busca(p: argparse.ArgumentParser) -> None:
        p.add_argument("--consultas", type=Path, default=CONSULTAS, help="arquivo de temas (YAML)")
        p.add_argument("--saida", type=Path, default=CANDIDATOS, help="lista de candidatos gerada (JSONL)")
        p.add_argument("--tema", help="busca só este tema (id do consultas.yaml)")

    p_buscar = sub.add_parser("buscar", help="consulta as fontes e grava a lista de candidatos")
    opcoes_busca(p_buscar)
    p_buscar.add_argument("--limite", type=int, help="máximo de candidatos no total")
    p_buscar.set_defaults(func=_buscar)

    p_baixar = sub.add_parser("baixar", help="baixa os PDFs da lista de candidatos para a bronze")
    p_baixar.add_argument("candidatos", type=Path, nargs="?", default=CANDIDATOS, help="arquivo JSONL de candidatos")
    p_baixar.add_argument("--limite", type=int, help="processa só os N primeiros candidatos da lista")
    p_baixar.add_argument(
        "--revisitar", action="store_true", help="baixa de novo URLs já gravadas (detecta conteúdo alterado)"
    )
    p_baixar.set_defaults(func=_baixar)

    p_tudo = sub.add_parser("tudo", help="buscar + baixar")
    opcoes_busca(p_tudo)
    p_tudo.add_argument("--limite", type=int, help="processa só os N primeiros candidatos da lista")
    p_tudo.set_defaults(func=_tudo)

    p_rel = sub.add_parser("relatorio", help="contagens da bronze")
    p_rel.set_defaults(func=_relatorio)

    args = parser.parse_args(argv)
    return args.func(args)
