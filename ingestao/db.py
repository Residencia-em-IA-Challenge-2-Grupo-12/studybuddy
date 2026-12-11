"""Acesso ao Postgres da esteira."""

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from ingestao.bronze import Candidato, PdfBaixado

SQL_DIR = Path(__file__).resolve().parents[1] / "scripts" / "sql" / "bronze"
TRAVA_MIGRACAO = 4_510_001  # pg_advisory_lock: duas execuções ao mesmo tempo não migram juntas
TRAVA_DOWNLOAD = 4_510_002  # um download por vez no banco: a fila não tem reserva por linha


def conectar(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, autocommit=True)


def migrar(conexao: psycopg.Connection, sql_dir: Path = SQL_DIR) -> None:
    """Aplica os scripts da bronze que ainda não foram, em ordem (bronze.migracoes guarda os já aplicados).

    Todos continuam idempotentes. Só o que é novo roda, então um `relatorio` não pega lock de DDL nas tabelas
    em uso; e `lock_timeout` impede esperar para sempre atrás de uma transação aberta de outra pessoa.
    """
    conexao.execute("SELECT pg_advisory_lock(%s)", (TRAVA_MIGRACAO,))
    try:
        conexao.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        conexao.execute("CREATE TABLE IF NOT EXISTS bronze.migracoes ("
                        "arquivo TEXT PRIMARY KEY, aplicada_em TIMESTAMPTZ NOT NULL DEFAULT now())")
        feitas = {arquivo for (arquivo,) in conexao.execute("SELECT arquivo FROM bronze.migracoes").fetchall()}
        conexao.execute("SET lock_timeout = '15s'")
        for arquivo in sorted(sql_dir.glob("*.sql")):
            if arquivo.name in feitas:
                continue
            conexao.execute(arquivo.read_text(encoding="utf-8"))
            conexao.execute("INSERT INTO bronze.migracoes (arquivo) VALUES (%s) ON CONFLICT DO NOTHING", (arquivo.name,))
    finally:
        conexao.execute("RESET lock_timeout")
        conexao.execute("SELECT pg_advisory_unlock(%s)", (TRAVA_MIGRACAO,))


def obter_trava_download(conexao: psycopg.Connection) -> bool:
    """False se outro processo (a rotina, um `baixar` manual) já está baixando neste banco."""
    return bool(conexao.execute("SELECT pg_try_advisory_lock(%s)", (TRAVA_DOWNLOAD,)).fetchone()[0])


def soltar_trava_download(conexao: psycopg.Connection) -> None:
    conexao.execute("SELECT pg_advisory_unlock(%s)", (TRAVA_DOWNLOAD,))


def _status(erro: BaseException | None) -> str:
    if erro is None:
        return "concluida"
    return "interrompida" if isinstance(erro, KeyboardInterrupt) else "falhou"


class Execucao:
    """Registra uma execução em bronze.execucoes e devolve o run_id que marca as linhas gravadas."""

    def __init__(self, conexao: psycopg.Connection, comando: str):
        self.conexao = conexao
        self.comando = comando
        self.run_id = str(uuid.uuid4())
        self.resumo: dict | None = None

    def __enter__(self) -> "Execucao":
        self.conexao.execute(
            "INSERT INTO bronze.execucoes (run_id, comando) VALUES (%s, %s)", (self.run_id, self.comando)
        )
        return self

    def __exit__(self, tipo, erro, rastro) -> None:
        self.conexao.execute(
            "UPDATE bronze.execucoes SET finalizada_em = now(), status = %s, resumo = %s WHERE run_id = %s",
            (_status(erro), json.dumps(self.resumo), self.run_id),
        )


@dataclass(frozen=True)
class Cursor:
    cursor: str | None = None
    esgotado: bool = False


class RepositorioCandidatos:
    """A fila: o que a busca achou, a nota de relevância e o status do download."""

    def __init__(self, conexao: psycopg.Connection):
        self.conexao = conexao

    def inserir(self, candidatos: list[Candidato], tema: str, run_id: str | None = None) -> int:
        """Insere os novos; URL ou DOI já conhecidos são ignorados. Devolve quantos entraram."""
        novos = 0
        for c in candidatos:
            linha = self.conexao.execute(
                """
                INSERT INTO bronze.candidatos
                    (source_url, fonte, doi, licenca, origem, tema, metadados, pdf_pendente, run_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT DO NOTHING
                RETURNING id
                """,
                (c.source_url, c.fonte, c.doi, c.licenca, c.origem, tema,
                 Jsonb(c.metadados) if c.metadados else None, c.pdf_pendente, run_id),
            ).fetchone()
            novos += linha is not None
            if linha is None and c.origem == "curada":
                # já estava na fila como automático: a curadoria não se perde (passa na fila sem nota de corte)
                self.conexao.execute(
                    "UPDATE bronze.candidatos SET origem = 'curada', atualizado_em = now()"
                    " WHERE status = 'pendente' AND origem <> 'curada' AND (source_url = %s OR doi = %s)",
                    (c.source_url, c.doi),
                )
        return novos

    def cursor(self, fonte: str, tema: str, termo: str) -> Cursor:
        linha = self.conexao.execute(
            "SELECT cursor, esgotado FROM bronze.cursores WHERE fonte = %s AND tema = %s AND termo = %s",
            (fonte, tema, termo),
        ).fetchone()
        return Cursor(*linha) if linha else Cursor()

    def salvar_cursor(self, fonte: str, tema: str, termo: str, proximo: str | None) -> None:
        self.conexao.execute(
            """
            INSERT INTO bronze.cursores (fonte, tema, termo, cursor, esgotado, paginas)
            VALUES (%(f)s, %(t)s, %(q)s, %(c)s, %(e)s, 1)
            ON CONFLICT (fonte, tema, termo) DO UPDATE
               SET cursor = %(c)s, esgotado = %(e)s, paginas = bronze.cursores.paginas + 1, atualizado_em = now()
            """,
            {"f": fonte, "t": tema, "q": termo, "c": proximo, "e": proximo is None},
        )

    def sem_nota(self, tema: str, limite: int = 512) -> list[tuple[int, Candidato]]:
        linhas = self.conexao.execute(
            """
            SELECT id, fonte, source_url, doi, licenca, origem, metadados
            FROM bronze.candidatos WHERE tema = %s AND relevancia IS NULL ORDER BY id LIMIT %s
            """,
            (tema, limite),
        ).fetchall()
        return [(i, Candidato(f, u, d, lic, o, m)) for i, f, u, d, lic, o, m in linhas]

    def salvar_notas(self, notas: list[tuple[int, float]]) -> None:
        with self.conexao.cursor() as cur:
            cur.executemany(
                "UPDATE bronze.candidatos SET relevancia = %s, atualizado_em = now() WHERE id = %s",
                [(nota, i) for i, nota in notas],
            )

    def contar(self, tema: str, corte: float) -> tuple[int, int]:
        """(total do tema, relevantes: nota >= corte e ainda não rejeitados no download).

        Rejeitado não conta para a meta: senão o tema "fecha" com menos PDFs do que o planejado."""
        return self.conexao.execute(
            "SELECT count(*), count(*) FILTER (WHERE relevancia >= %s AND status <> 'rejeitado')"
            " FROM bronze.candidatos WHERE tema = %s",
            (corte, tema),
        ).fetchone()

    def proximos(self, corte: float, limite: int | None, excluir_hosts: tuple[str, ...] = (),
                 tema: str | None = None) -> list[tuple[int, Candidato]]:
        """Pendentes acima do corte, alternando entre os temas (o 1º de cada tema, depois o 2º...),
        para um tema de notas altas não monopolizar o download. Com `tema`, só os dele."""
        linhas = self.conexao.execute(
            """
            SELECT id, fonte, source_url, doi, licenca, origem, metadados FROM (
                SELECT *, row_number() OVER (PARTITION BY tema ORDER BY relevancia DESC NULLS FIRST, id) AS posicao
                FROM bronze.candidatos
                WHERE status = 'pendente' AND (relevancia >= %s OR origem = 'curada')
                  AND NOT (split_part(source_url, '/', 3) = ANY(%s))
                  AND (%s::text IS NULL OR tema = %s)
            ) fila
            ORDER BY posicao, relevancia DESC NULLS FIRST, id
            LIMIT %s
            """,
            (corte, list(excluir_hosts), tema, tema, limite),
        ).fetchall()
        return [(i, Candidato(f, u, d, lic, o, m)) for i, f, u, d, lic, o, m in linhas]

    def marcar_ja_coletados(self, urls: list[str], dois: list[str]) -> int:
        """Pendentes cuja URL ou DOI já está na bronze do Databricks viram 'baixado' (não baixa de novo).
        Devolve quantos foram marcados."""
        return self.conexao.execute(
            """
            UPDATE bronze.candidatos
               SET status = 'baixado', motivo = 'ja_no_databricks', atualizado_em = now()
             WHERE status = 'pendente' AND (source_url = ANY(%s) OR doi = ANY(%s))
            """,
            (urls, dois),
        ).rowcount

    def marcar(self, candidato_id: int, status: str, motivo: str | None = None, max_tentativas: int = 3) -> None:
        """status 'baixado' ou 'rejeitado'; 'transitorio' volta para a fila até `max_tentativas`."""
        if status == "transitorio":
            self.conexao.execute(
                """
                UPDATE bronze.candidatos
                   SET tentativas = tentativas + 1, motivo = %s, atualizado_em = now(),
                       status = CASE WHEN tentativas + 1 >= %s THEN 'rejeitado' ELSE 'pendente' END
                 WHERE id = %s
                """,
                (motivo, max_tentativas, candidato_id),
            )
        else:
            self.conexao.execute(
                """
                UPDATE bronze.candidatos
                   SET status = %s, motivo = %s, tentativas = tentativas + 1, atualizado_em = now()
                 WHERE id = %s
                """,
                (status, motivo, candidato_id),
            )


class RepositorioBronze:
    def __init__(self, conexao: psycopg.Connection):
        self.conexao = conexao

    def gravar(
        self,
        candidato: Candidato,
        pdf: PdfBaixado,
        run_id: str,
        caminho: str | None = None,
        candidato_id: int | None = None,
    ) -> bool:
        """Grava o PDF (em disco: `caminho`; senão, no BYTEA). Devolve False quando (url, hash) já existia."""
        linha = self.conexao.execute(
            """
            INSERT INTO bronze.documentos_brutos
                (fonte, source_url, doi, licenca, origem, metadados, content_type, tamanho_bytes,
                 pdf, caminho, content_sha256, run_id, candidato_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_url, content_sha256) DO UPDATE SET last_seen_at = now()
            RETURNING (xmax = 0) AS inserido
            """,
            (
                candidato.fonte,
                pdf.url,
                candidato.doi,
                candidato.licenca,
                candidato.origem,
                Jsonb(candidato.metadados) if candidato.metadados else None,
                pdf.content_type,
                len(pdf.conteudo),
                None if caminho else pdf.conteudo,
                caminho,
                pdf.sha256,
                run_id,
                candidato_id,
            ),
        ).fetchone()
        return bool(linha[0])

    def baixados_hoje(self) -> int:
        return self.conexao.execute(
            "SELECT count(*) FROM bronze.documentos_brutos WHERE received_at >= current_date"
        ).fetchone()[0]

    def contagens(self) -> dict:
        total, distintos, tamanho = self.conexao.execute(
            "SELECT count(*), count(DISTINCT content_sha256), coalesce(sum(tamanho_bytes), 0)"
            " FROM bronze.documentos_brutos"
        ).fetchone()
        por_fonte = dict(
            self.conexao.execute(
                "SELECT fonte, count(*) FROM bronze.documentos_brutos GROUP BY fonte ORDER BY fonte"
            ).fetchall()
        )
        return {"linhas": total, "pdfs_distintos": distintos, "mb": round(tamanho / 1e6, 1), "por_fonte": por_fonte}


def relatorio(conexao: psycopg.Connection, corte: float) -> dict:
    """Visão geral para acompanhar a coleta em grande quantidade."""
    por_tema = {
        tema: {"candidatos": total, "avaliados": avaliados, "sem_nota": total - avaliados, "relevantes": relevantes,
               "baixados": baixados, "rejeitados": rejeitados, "na_fila": fila}
        for tema, total, avaliados, relevantes, baixados, rejeitados, fila in conexao.execute(
            """
            SELECT tema, count(*),
                   count(*) FILTER (WHERE relevancia IS NOT NULL),
                   count(*) FILTER (WHERE relevancia >= %(c)s),
                   count(*) FILTER (WHERE status = 'baixado'),
                   count(*) FILTER (WHERE status = 'rejeitado'),
                   count(*) FILTER (WHERE status = 'pendente' AND relevancia >= %(c)s)
            FROM bronze.candidatos GROUP BY tema ORDER BY tema
            """,
            {"c": corte},
        ).fetchall()
    }
    rejeicoes = dict(conexao.execute(
        """
        SELECT split_part(motivo, ':', 1), count(*) FROM bronze.candidatos
        WHERE status = 'rejeitado' GROUP BY 1 ORDER BY 2 DESC
        """
    ).fetchall())
    notas = dict(conexao.execute(
        """
        SELECT to_char(floor(round(relevancia::numeric, 4) * 10) / 10, 'FM0.0'), count(*) FROM bronze.candidatos
        WHERE relevancia IS NOT NULL GROUP BY 1 ORDER BY 1
        """
    ).fetchall())
    buscas = conexao.execute(
        "SELECT count(*), count(*) FILTER (WHERE esgotado), coalesce(sum(paginas), 0) FROM bronze.cursores"
    ).fetchone()
    execucoes = [
        {"inicio": f"{inicio:%Y-%m-%d %H:%M}", "comando": comando, "status": status}
        for inicio, comando, status in conexao.execute(
            "SELECT iniciada_em, comando, status FROM bronze.execucoes ORDER BY iniciada_em DESC LIMIT 5"
        ).fetchall()
    ]
    return {
        "corte": corte,
        "por_tema": por_tema,
        # candidatos sem nota não são baixados: número alto aqui costuma ser o Ollama fora do ar ou inacessível
        "sem_nota_total": sum(t["sem_nota"] for t in por_tema.values()),
        "rejeicoes_por_motivo": rejeicoes,
        "notas_de_relevancia": notas,
        "buscas": {"total": buscas[0], "esgotadas": buscas[1], "paginas": buscas[2]},
        "bronze": RepositorioBronze(conexao).contagens(),
        "baixados_hoje": RepositorioBronze(conexao).baixados_hoje(),
        "ultimas_execucoes": execucoes,
    }
