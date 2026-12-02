"""Acesso ao Postgres da esteira."""

import json
import uuid

import psycopg
from psycopg.types.json import Jsonb

from ingestao.bronze import Candidato, PdfBaixado


def conectar(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, autocommit=True)


class Execucao:
    """Registra uma execução em bronze.execucoes e devolve o run_id que marca as linhas gravadas."""

    def __init__(self, conexao: psycopg.Connection, comando: str):
        self.conexao = conexao
        self.comando = comando
        self.run_id = str(uuid.uuid4())

    def __enter__(self) -> "Execucao":
        self.conexao.execute(
            "INSERT INTO bronze.execucoes (run_id, comando) VALUES (%s, %s)", (self.run_id, self.comando)
        )
        self.resumo: dict | None = None
        return self

    def __exit__(self, tipo, erro, rastro) -> None:
        self.conexao.execute(
            "UPDATE bronze.execucoes SET finalizada_em = now(), status = %s, resumo = %s WHERE run_id = %s",
            ("falhou" if erro else "concluida", json.dumps(self.resumo), self.run_id),
        )


class RepositorioBronze:
    def __init__(self, conexao: psycopg.Connection):
        self.conexao = conexao

    def url_conhecida(self, source_url: str) -> bool:
        linha = self.conexao.execute(
            "SELECT 1 FROM bronze.documentos_brutos WHERE source_url = %s LIMIT 1", (source_url,)
        ).fetchone()
        return linha is not None

    def tocar_url(self, source_url: str) -> None:
        self.conexao.execute(
            "UPDATE bronze.documentos_brutos SET last_seen_at = now() WHERE source_url = %s", (source_url,)
        )

    def gravar(self, candidato: Candidato, pdf: PdfBaixado, run_id: str) -> bool:
        """Grava o PDF. Devolve False quando (source_url, hash) já existia e só last_seen_at mudou."""
        linha = self.conexao.execute(
            """
            INSERT INTO bronze.documentos_brutos
                (fonte, source_url, doi, licenca, origem, metadados, content_type, tamanho_bytes, pdf, content_sha256, run_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_url, content_sha256) DO UPDATE SET last_seen_at = now()
            RETURNING (xmax = 0) AS inserido
            """,
            (
                candidato.fonte,
                candidato.source_url,
                candidato.doi,
                candidato.licenca,
                candidato.origem,
                Jsonb(candidato.metadados) if candidato.metadados else None,
                pdf.content_type,
                len(pdf.conteudo),
                pdf.conteudo,
                pdf.sha256,
                run_id,
            ),
        ).fetchone()
        return bool(linha[0])

    def contagens(self) -> dict:
        total, distintos = self.conexao.execute(
            "SELECT count(*), count(DISTINCT content_sha256) FROM bronze.documentos_brutos"
        ).fetchone()
        por_fonte = dict(
            self.conexao.execute(
                "SELECT fonte, count(*) FROM bronze.documentos_brutos GROUP BY fonte ORDER BY fonte"
            ).fetchall()
        )
        return {"linhas": total, "pdfs_distintos": distintos, "por_fonte": por_fonte}
