"""Postgres falso para os testes da base científica: simula `rag.chunks` e `rag.publicacao_ativa` offline."""

from __future__ import annotations

from contextlib import contextmanager
import json
import math


class _ResultadoFake:
    def __init__(self, linhas: list[tuple] | None = None, rowcount: int = 0):
        self._linhas = list(linhas or [])
        self.rowcount = rowcount

    def fetchone(self):
        return self._linhas[0] if self._linhas else None

    def fetchall(self):
        return list(self._linhas)


class _CopyFake:
    def __init__(self, destino: list[tuple]):
        self._destino = destino

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def write_row(self, linha: tuple) -> None:
        self._destino.append(linha)


class _CursorFake:
    def __init__(self, conn: "ConexaoPgFake"):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def copy(self, sql: str):
        self._conn.comandos.append(sql)
        return _CopyFake(self._conn.chunks_rows)


class ConexaoPgFake:
    """Simula `rag.chunks` e `rag.publicacao_ativa` (incluindo COPY e distância L2 ao quadrado)."""

    def __init__(self):
        self.chunks_rows: list[tuple] = []
        self.ativa: tuple | None = None
        self.comandos: list[str] = []

    @contextmanager
    def transaction(self):
        yield

    def cursor(self):
        return _CursorFake(self)

    def execute(self, sql: str, params=None):
        self.comandos.append(sql.strip())
        sql_norm = " ".join(sql.split())
        if "FROM rag.publicacao_ativa" in sql_norm:
            return _ResultadoFake([self.ativa] if self.ativa else [])
        if "SELECT EXISTS (SELECT 1 FROM rag.chunks" in sql_norm:
            versao = params[0]
            existe = any(r[0] == versao for r in self.chunks_rows)
            return _ResultadoFake([(existe,)])
        if "SELECT count(*) FROM rag.chunks" in sql_norm:
            versao = params[0]
            total = sum(1 for r in self.chunks_rows if r[0] == versao)
            return _ResultadoFake([(total,)])
        if sql_norm.startswith("DELETE FROM rag.chunks"):
            versao = params[0]
            antes = len(self.chunks_rows)
            self.chunks_rows = [r for r in self.chunks_rows if r[0] != versao]
            return _ResultadoFake(rowcount=antes - len(self.chunks_rows))
        if sql_norm.startswith("INSERT INTO rag.publicacao_ativa"):
            (
                versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                versao_chunker, total_docs, total_chunks, portao_j, ant_j, hist_j, pub_em, atu_em,
            ) = params
            self.ativa = (
                versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                versao_chunker, total_docs, total_chunks, portao_j, ant_j, hist_j, pub_em, atu_em,
            )
            return _ResultadoFake(rowcount=1)
        if sql_norm.startswith("UPDATE rag.publicacao_ativa"):
            (versao, colecao, modelo, tau, chunk_size, chunk_overlap, versao_chunker, total_docs,
             total_chunks, portao_j, pub_em, ant_j, hist_j, atu_em) = params
            assert self.ativa is not None
            self.ativa = (
                versao, colecao, modelo, self.ativa[3], tau, chunk_size, chunk_overlap,
                versao_chunker, total_docs, total_chunks, portao_j, ant_j, hist_j,
                pub_em, atu_em,
            )
            return _ResultadoFake(rowcount=1)
        if "power(embedding <-> %s::vector, 2)" in sql_norm:
            q_vec = json.loads(params[0])
            versao = params[1]
            k = int(params[3])
            pares: list[tuple[str | None, float]] = []
            for r in self.chunks_rows:
                if r[0] != versao:
                    continue
                v = json.loads(r[-1])
                dist_euclid = math.sqrt(sum((a - b) ** 2 for a, b in zip(q_vec, v)))
                pares.append((r[10] or None, dist_euclid ** 2))
            pares.sort(key=lambda item: item[1])
            return _ResultadoFake(pares[:k])
        return _ResultadoFake()
