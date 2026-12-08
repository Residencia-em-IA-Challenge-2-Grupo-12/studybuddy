"""Linha de comando da esteira: python -m ingestao <comando>.

- `rotina`: roda para sempre, buscando e baixando aos poucos (é o que o serviço do Docker executa);
- `buscar`: uma coleta de candidatos (APIs abertas + nota de relevância) para bronze.candidatos;
- `baixar`: baixa os candidatos pendentes mais relevantes para a bronze;
- `reconciliar`: tira da fila o que o Databricks já tem (coletado por outra máquina);
- `sincronizar`: envia ao Databricks (Volume + tabela Delta) o que ainda não foi;
- `relatorio`: acompanhamento por tema, rejeições, notas e execuções;
- `importar`: põe na fila uma lista de candidatos escrita à mão (JSONL);
- `publicar`: baixa a versão aprovada da ouro no Databricks e grava numa coleção nova do Chroma local;
- `rollback`: volta a coleção ativa do índice local para a versão anterior sem reiniciar os dados.

Os comandos da bronze aplicam as migrações antes de começar; `publicar` e `rollback` não usam Postgres.
"""

import argparse
import json
import signal
import sys
from functools import partial
from pathlib import Path

import httpx

from ingestao import bronze, config, dados, databricks
from ingestao import portao as modulo_portao
from ingestao import publicar as modulo_publicar

CONSULTAS = Path(__file__).resolve().parent / "consultas.yaml"
CHROMA_DIR_PADRAO = config.RAIZ / "api" / "chroma_db"


class Esteira:
    """Monta clientes, fontes e repositórios uma vez e expõe as duas etapas."""

    def __init__(self, cfg: config.Config, conexao, cliente: httpx.Client, temas: list, corte: float):
        from ingestao import db
        from ingestao.fontes import doaj, europepmc, openalex, semanticscholar, unpaywall
        from ingestao.fontes.base import ClienteFonte
        from ingestao.fontes.pagina import LeitorPaginas
        from ingestao.ritmo import Espacador

        self.cfg, self.conexao, self.temas, self.corte = cfg, conexao, temas, corte
        self.cliente = cliente
        self.fila = db.RepositorioCandidatos(conexao)
        self.bronze = db.RepositorioBronze(conexao)
        self.espacador = Espacador(cfg.intervalo)  # um só: busca, páginas e download dividem o intervalo por servidor
        self.http = ClienteFonte(cliente, intervalo=cfg.intervalo, espacador=self.espacador)
        self.leitor = LeitorPaginas(self.http)

        completar = partial(unpaywall.pdf_aberto, self.http, email=cfg.contato_email) if cfg.contato_email else None
        self.copia_pelo_doi = (lambda doi: (completar(doi) or (None,))[0]) if completar else None
        self.paginadores = {
            "openalex": partial(openalex.pagina, self.http, mailto=cfg.contato_email,
                                api_key=cfg.openalex_api_key, completar=completar),
            "europepmc": partial(europepmc.pagina, self.http),
            "doaj": partial(doaj.pagina, self.http, licenca_da_revista=doaj.LicencasRevistas(self.http)),
        }
        if cfg.s2_api_key:
            self.paginadores["semanticscholar"] = partial(semanticscholar.pagina, self.http, api_key=cfg.s2_api_key)
        for fonte in cfg.fontes_desativadas:
            if self.paginadores.pop(fonte, None):
                print(f"aviso: {fonte} desativada por INGESTAO_FONTES_DESATIVADAS")
        for aviso, falta in [
            ("INGESTAO_CONTATO_EMAIL vazio: Unpaywall não será consultado", not cfg.contato_email),
            ("INGESTAO_OPENALEX_API_KEY vazio: OpenAlex devolve só a primeira página de cada termo",
             not cfg.openalex_api_key and "openalex" not in cfg.fontes_desativadas),
            ("INGESTAO_S2_API_KEY vazio: Semantic Scholar não será consultado", not cfg.s2_api_key),
        ]:
            if falta:
                print("aviso:", aviso)

    def avaliador(self):
        from ingestao.relevancia import AvaliadorOllama, ErroRelevancia

        avaliador = AvaliadorOllama(self.cliente, self.cfg.ollama_base_url, self.cfg.ollama_embedding_model)
        try:
            avaliador.verificar()
        except ErroRelevancia as erro:
            print(f"aviso: {erro}. Os candidatos ficam sem nota (e sem download) até o Ollama voltar; "
                  "no Docker, confira se ele escuta em 0.0.0.0 (OLLAMA_HOST) e se OLLAMA_BASE_URL aponta para o host.")
            return None
        return avaliador

    def coletar(self, max_paginas: int | None) -> dict:
        from ingestao import busca, db

        with db.Execucao(self.conexao, "buscar") as execucao:
            execucao.resumo = busca.coletar(
                self.temas, self.paginadores, self.fila, self.avaliador(), self.corte,
                max_paginas=max_paginas, run_id=execucao.run_id,
            )
        self.reconciliar()  # o que as outras máquinas já baixaram sai da fila antes do download
        return execucao.resumo

    def reconciliar(self) -> dict | None:
        """Sem Databricks configurado, ou com ele fora do ar, segue sem reconciliar (a bronze dedup pelo hash)."""
        if not self.cfg.databricks_ativo:
            return None
        try:
            with dados.conectar(self.cfg) as dbx:
                return dados.reconciliar(self.fila, dbx)
        except databricks.ErroDatabricks as erro:
            print(f"aviso: não reconciliei com o Databricks ({erro})")
            return None

    def baixar(self, limite: int | None) -> dict:
        from ingestao import db

        if not db.obter_trava_download(self.conexao):
            print("  outro download já está rodando neste banco (a rotina ou um `baixar` manual); pulando")
            return {"contagens": {}, "rejeicoes": {}}
        try:
            return self._baixar_fila(limite)
        finally:
            db.soltar_trava_download(self.conexao)

    def _baixar_fila(self, limite: int | None) -> dict:
        from ingestao import db, download
        from ingestao.armazem import ArmazemPdf

        with db.Execucao(self.conexao, "baixar") as execucao:
            resumo = download.baixar_fila(
                self.fila, self.bronze, ArmazemPdf(self.cfg.pdf_dir), self.cliente, execucao.run_id,
                corte=self.corte, max_bytes=self.cfg.max_bytes, espacador=self.espacador,
                pdf_da_pagina=self.leitor.pdf_da_pagina, copia_pelo_doi=self.copia_pelo_doi,
                limite=limite, threads=self.cfg.threads,
            )
            execucao.resumo = resumo.como_dict()
        print("  download:", json.dumps(execucao.resumo, ensure_ascii=False))
        return execucao.resumo

    def sincronizar(self) -> dict:
        from ingestao import db
        from ingestao.armazem import ArmazemPdf

        dbx = databricks.Databricks(self.cliente, self.cfg.databricks_host, self.cfg.databricks_token,
                                    self.cfg.databricks_warehouse_id, self.cfg.databricks_catalogo)
        with db.Execucao(self.conexao, "sincronizar") as execucao:
            execucao.resumo = databricks.sincronizar(self.conexao, ArmazemPdf(self.cfg.pdf_dir), dbx)
        return execucao.resumo


def _abrir(args: argparse.Namespace, cfg: config.Config):
    from ingestao import busca, db

    conexao = db.conectar(cfg.database_url)
    db.migrar(conexao)
    temas = busca.carregar_consultas(getattr(args, "consultas", CONSULTAS))
    if getattr(args, "tema", None):
        temas = [t for t in temas if t.id == args.tema]
        if not temas:
            raise SystemExit(f"tema desconhecido: {args.tema}")
    corte = cfg.corte_relevancia if getattr(args, "corte", None) is None else args.corte
    cliente = httpx.Client(timeout=cfg.timeout, headers={"User-Agent": cfg.user_agent})
    return conexao, cliente, Esteira(cfg, conexao, cliente, temas, corte)


def _buscar(args, cfg) -> int:
    conexao, cliente, esteira = _abrir(args, cfg)
    with conexao, cliente:
        print(json.dumps(esteira.coletar(args.max_paginas), ensure_ascii=False, indent=2))
    return 0


def _baixar(args, cfg) -> int:
    conexao, cliente, esteira = _abrir(args, cfg)
    with conexao, cliente:
        esteira.reconciliar()
        esteira.baixar(args.limite)
    return 0


def _reconciliar(args, cfg) -> int:
    if not cfg.databricks_ativo:
        raise SystemExit("configure DATABRICKS_HOST, DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID no .env")
    conexao, cliente, esteira = _abrir(args, cfg)
    with conexao, cliente:
        with dados.conectar(cfg) as dbx:
            print(json.dumps(dados.reconciliar(esteira.fila, dbx), ensure_ascii=False))
    return 0


def _rotina(args, cfg) -> int:
    import psycopg
    from ingestao import rotina

    conexao, cliente, esteira = _abrir(args, cfg)
    with conexao, cliente:
        if not cfg.databricks_ativo:
            print("aviso: DATABRICKS_HOST/TOKEN/WAREHOUSE_ID vazios: a bronze fica só local")
        rotina.rodar(cfg.ritmo, esteira.coletar, esteira.baixar, esteira.bronze.baixados_hoje, rodadas=args.rodadas,
                     sincronizar=esteira.sincronizar if cfg.databricks_ativo else None,
                     fatais=(psycopg.OperationalError, psycopg.InterfaceError))
    return 0


def _sincronizar(args, cfg) -> int:
    if not cfg.databricks_ativo:
        raise SystemExit("configure DATABRICKS_HOST, DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID no .env")
    conexao, cliente, esteira = _abrir(args, cfg)
    with conexao, cliente:
        print(json.dumps(esteira.sincronizar(), ensure_ascii=False))
    return 0


def _relatorio(args, cfg) -> int:
    from ingestao import db

    corte = cfg.corte_relevancia if args.corte is None else args.corte
    with db.conectar(cfg.database_url) as conexao:
        db.migrar(conexao)
        print(json.dumps(db.relatorio(conexao, corte), ensure_ascii=False, indent=2))
    return 0


def _importar(args, cfg) -> int:
    from ingestao import db

    with db.conectar(cfg.database_url) as conexao:
        db.migrar(conexao)
        candidatos = list(bronze.ler_candidatos(args.arquivo))
        novos = db.RepositorioCandidatos(conexao).inserir(candidatos, args.tema)
        print(f"{novos} de {len(candidatos)} candidatos novos na fila (tema {args.tema})")
    return 0


def _embutir(args, cfg) -> int:
    if not cfg.databricks_ativo:
        raise SystemExit("configure DATABRICKS_HOST, DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID no .env")
    try:
        with dados.conectar(cfg) as dbx:
            resumo = modulo_publicar.embutir_ouro(
                dbx,
                versao=args.versao,
                modelo=args.modelo or cfg.ollama_embedding_model,
                lote_ollama=args.lote_ollama,
                lote_merge=args.lote,
                recalcular=args.recalcular,
                limite=args.limite,
                ollama_base_url=cfg.ollama_base_url,
            )
    except (databricks.ErroDatabricks, modulo_publicar.ErroPublicacao) as erro:
        raise SystemExit(f"erro ao gerar embeddings da ouro: {erro}") from erro
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    return 0


def _publicar(args, cfg) -> int:
    if not cfg.databricks_ativo:
        raise SystemExit("configure DATABRICKS_HOST, DATABRICKS_TOKEN e DATABRICKS_WAREHOUSE_ID no .env")
    try:
        with dados.conectar(cfg) as dbx:
            if args.destino == "pgvector":
                from ingestao import db

                database_url = args.database_url or cfg.database_url
                with db.conectar(database_url) as conexao:
                    resumo = modulo_publicar.publicar_pg(
                        dbx,
                        conexao,
                        versao=args.versao,
                        colecao=args.colecao,
                        limite=args.limite,
                        ativar=not args.nao_ativar,
                        sobrescrever=args.sobrescrever,
                        ollama_base_url=cfg.ollama_base_url,
                        portao=not args.sem_portao,
                        tolerancia=args.tolerancia,
                        experimento_mlflow=None if args.sem_mlflow else cfg.databricks_mlflow_experimento,
                    )
            else:
                resumo = modulo_publicar.publicar(
                    dbx,
                    args.chroma_dir,
                    versao=args.versao,
                    colecao=args.colecao,
                    limite=args.limite,
                    ativar=not args.nao_ativar,
                    sobrescrever=args.sobrescrever,
                    ollama_base_url=cfg.ollama_base_url,
                    portao=not args.sem_portao,
                    tolerancia=args.tolerancia,
                    experimento_mlflow=None if args.sem_mlflow else cfg.databricks_mlflow_experimento,
                )
    except (databricks.ErroDatabricks, modulo_publicar.ErroPublicacao) as erro:
        raise SystemExit(f"erro ao publicar: {erro}") from erro
    print(json.dumps(resumo, ensure_ascii=False, indent=2))
    barrada = not args.nao_ativar and not resumo["ativada"]
    return 1 if barrada else 0


def _qualidade(args, cfg) -> int:
    from ingestao import busca, qualidade

    relevancia = json.loads(args.relevancia.read_text(encoding="utf-8")) if args.relevancia else None
    try:
        with dados.conectar(cfg) as dbx:
            resultado = qualidade.avaliar(dbx, busca.carregar_consultas(args.consultas), relevancia)
    except databricks.ErroDatabricks as erro:
        raise SystemExit(f"erro ao consultar o Databricks: {erro}") from erro
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0 if resultado["ok"] else 1


def _dashboard(args, cfg) -> int:
    from ingestao import busca, dashboard

    try:
        with dados.conectar(cfg) as dbx:
            resultado = dashboard.publicar(dbx, busca.carregar_consultas(args.consultas), log=lambda m: print(m, file=sys.stderr))
    except databricks.ErroDatabricks as erro:
        raise SystemExit(f"erro ao montar o dashboard: {erro}") from erro
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


def _rollback(args, cfg) -> int:
    try:
        if args.destino == "pgvector":
            from ingestao import db, rag_pg

            database_url = args.database_url or cfg.database_url
            with db.conectar(database_url) as conexao:
                estado = rag_pg.rollback_pg(conexao)
        else:
            estado = modulo_publicar.rollback(args.chroma_dir)
    except Exception as erro:
        raise SystemExit(f"erro no rollback: {erro}") from erro
    print(json.dumps(estado, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    # docker stop manda SIGTERM: vira KeyboardInterrupt para a execução ser registrada como interrompida
    signal.signal(signal.SIGTERM, signal.default_int_handler)

    parser = argparse.ArgumentParser(prog="python -m ingestao")
    sub = parser.add_subparsers(dest="comando", required=True)

    def comuns(p):
        p.add_argument("--consultas", type=Path, default=CONSULTAS, help="arquivo de temas (YAML)")
        p.add_argument("--tema", help="só este tema (id do consultas.yaml)")
        p.add_argument("--corte", type=float, help="nota mínima de relevância (padrão: INGESTAO_CORTE_RELEVANCIA)")

    p = sub.add_parser("rotina", help="busca e baixa aos poucos, com pausas, para sempre")
    comuns(p)
    p.add_argument("--rodadas", type=int, help="para depois de N rodadas (padrão: nunca)")
    p.set_defaults(func=_rotina)

    p = sub.add_parser("buscar", help="coleta candidatos e dá a nota de relevância")
    comuns(p)
    p.add_argument("--max-paginas", type=int, help="máximo de páginas de API nesta execução")
    p.set_defaults(func=_buscar)

    p = sub.add_parser("baixar", help="baixa os candidatos pendentes mais relevantes")
    comuns(p)
    p.add_argument("--limite", type=int, help="máximo de candidatos nesta execução")
    p.set_defaults(func=_baixar)

    p = sub.add_parser("reconciliar", help="marca como baixado o que o Databricks já tem")
    p.set_defaults(func=_reconciliar)

    p = sub.add_parser("sincronizar", help="envia ao Databricks a bronze que ainda não foi")
    p.set_defaults(func=_sincronizar)

    p = sub.add_parser("relatorio", help="acompanhamento da coleta")
    p.add_argument("--corte", type=float)
    p.set_defaults(func=_relatorio)

    p = sub.add_parser("importar", help="põe na fila uma lista de candidatos (JSONL)")
    p.add_argument("arquivo", type=Path)
    p.add_argument("--tema", required=True)
    p.set_defaults(func=_importar)

    p = sub.add_parser("embutir", help="gera embeddings bge-m3 no Ollama e grava em studybuddy.gold.chunks em lote")
    p.add_argument("--versao", help="versão em studybuddy.gold.manifestos (padrão: última publicada)")
    p.add_argument("--modelo", help="modelo de embedding no Ollama (padrão: OLLAMA_EMBEDDING_MODEL / manifesto)")
    p.add_argument("--lote", type=int, default=500, help="chunks por MERGE no Databricks (padrão: %(default)s)")
    p.add_argument("--lote-ollama", type=int, default=32, help="textos por chamada /api/embed no Ollama (padrão: %(default)s)")
    p.add_argument("--limite", type=int, help="limita a quantidade de chunks nesta execução (resumível)")
    p.add_argument("--recalcular", action="store_true", help="recalcula mesmo os chunks que já possuem embedding")
    p.set_defaults(func=_embutir)

    p = sub.add_parser("publicar", help="baixa a versão aprovada da ouro e grava em rag.chunks (pgvector) ou Chroma")
    p.add_argument("--versao", help="versão em studybuddy.gold.manifestos (padrão: última publicada)")
    p.add_argument("--colecao", help="nome da coleção/identificador (padrão: artigos_<versao>)")
    p.add_argument("--destino", choices=("pgvector", "chroma"), default="pgvector",
                   help="banco de destino da publicação (padrão: %(default)s)")
    p.add_argument("--database-url", help="URL do Postgres (padrão: INGESTAO_DATABASE_URL)")
    p.add_argument("--chroma-dir", type=Path, default=CHROMA_DIR_PADRAO, help="diretório do ChromaDB local (legado)")
    p.add_argument("--limite", type=int, help="limita a quantidade de chunks (útil para teste local)")
    p.add_argument("--nao-ativar", action="store_true", help="grava a nova versão sem trocar a versão ativa")
    p.add_argument("--sobrescrever", action="store_true", help="recria a versão de destino se ela já existir (nunca se for a ativa)")
    p.add_argument("--tolerancia", type=float, default=modulo_portao.TOLERANCIA_PADRAO,
                   help="queda máxima aceita em cada métrica do portão de regressão (padrão: %(default)s)")
    p.add_argument("--sem-portao", action="store_true",
                   help="ativa sem comparar com a versão ativa (só para recuperar um índice quebrado)")
    p.add_argument("--sem-mlflow", action="store_true",
                   help="não registra o portão no MLflow do Databricks (DATABRICKS_MLFLOW_EXPERIMENTO)")
    p.set_defaults(func=_publicar)

    p = sub.add_parser("qualidade", help="checagens e metas da bronze no Databricks (sai com 1 se houver problema)")
    p.add_argument("--consultas", type=Path, default=CONSULTAS, help="arquivo de temas (YAML)")
    p.add_argument("--relevancia", type=Path,
                   help="JSON de pesquisa/metricas/relevancia/analisar.py, para a precisão estimada por tema")
    p.set_defaults(func=_qualidade)

    p = sub.add_parser("dashboard", help="cria ou atualiza o dashboard da base no Databricks SQL e compartilha com a equipe")
    p.add_argument("--consultas", type=Path, default=CONSULTAS, help="arquivo de temas (YAML)")
    p.set_defaults(func=_dashboard)

    p = sub.add_parser("rollback", help="volta rag.publicacao_ativa (pgvector) ou ativa.json (Chroma) para a versão anterior")
    p.add_argument("--destino", choices=("pgvector", "chroma"), default="pgvector",
                   help="banco do rollback (padrão: %(default)s)")
    p.add_argument("--database-url", help="URL do Postgres (padrão: INGESTAO_DATABASE_URL)")
    p.add_argument("--chroma-dir", type=Path, default=CHROMA_DIR_PADRAO, help="diretório do ChromaDB local (legado)")
    p.set_defaults(func=_rollback)

    args = parser.parse_args(argv)
    try:
        return args.func(args, config.carregar())
    except KeyboardInterrupt:
        print("interrompido")
        return 130
