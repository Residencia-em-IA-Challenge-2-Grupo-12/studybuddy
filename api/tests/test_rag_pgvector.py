"""Testes do RAG da API sobre PostgreSQL + pgvector (`repository.py` e `indice.py` — [18.2])."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.infra import saude
from app.main import app
from app.modules.rag import indice, repository


class _ResultadoPgFake:
    def __init__(self, linhas: list[tuple] | None = None, rowcount: int = 0):
        self._linhas = list(linhas or [])
        self.rowcount = rowcount

    def fetchone(self):
        return self._linhas[0] if self._linhas else None

    def fetchall(self):
        return list(self._linhas)


class _ConexaoRagFake:
    """Conexão fake em memória para validar `repository.py` e `indice.py` no modo pgvector sem Docker."""

    def __init__(self):
        self.chunks: dict[tuple[str, str], dict] = {}
        self.ativa: tuple | None = None
        self.comandos: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    @contextmanager
    def transaction(self):
        yield

    def execute(self, sql: str, params=None):
        self.comandos.append(sql.strip())
        norm = " ".join(sql.split())
        if "SELECT versao_publicacao FROM rag.publicacao_ativa" in norm:
            return _ResultadoPgFake([(self.ativa[0],)] if self.ativa else [])
        if "FROM rag.publicacao_ativa" in norm:
            return _ResultadoPgFake([self.ativa] if self.ativa else [])
        if norm.startswith("INSERT INTO rag.publicacao_ativa"):
            (
                versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                versao_chunker, total_docs, total_chunks, pub_em, _atu_em,
            ) = params
            self.ativa = (
                versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                versao_chunker, total_docs, total_chunks, None, None, "[]", pub_em,
            )
            return _ResultadoPgFake(rowcount=1)
        if norm.startswith("DELETE FROM rag.chunks"):
            versao, ids_validos = params[0], set(params[1])
            remover = [k for k in self.chunks if k[0] == versao and k[1] not in ids_validos]
            for k in remover:
                del self.chunks[k]
            return _ResultadoPgFake(rowcount=len(remover))
        if norm.startswith("INSERT INTO rag.chunks"):
            versao, chunk_id, sha, artigo_id, ordem, texto, meta_j, vec_j = params
            self.chunks[(versao, chunk_id)] = {
                "versao_publicacao": versao, "chunk_id": chunk_id, "content_sha256": sha,
                "artigo_id": artigo_id, "secao_id": "", "secao": "", "pagina": 0,
                "ordem_chunk": ordem, "texto": texto, "licenca": "", "tema": "",
                "titulo": "", "ano": 0, "doi": "", "url": "", "idioma": "", "fonte": "",
                "autores": "", "revista": "", "versao_chunker": "", "metadados": meta_j,
                "embedding": json.loads(vec_j),
            }
            return _ResultadoPgFake(rowcount=1)
        if "SELECT count(*) FROM rag.chunks" in norm:
            versao = params[0]
            total = sum(1 for k in self.chunks if k[0] == versao)
            return _ResultadoPgFake([(total,)])
        if "power(embedding <-> %s::vector, 2)" in norm:
            q_vec = json.loads(params[0])
            versao = params[1]
            k = int(params[3])
            linhas = []
            for item in self.chunks.values():
                if item["versao_publicacao"] != versao:
                    continue
                d_euclid = math.sqrt(sum((a - b) ** 2 for a, b in zip(q_vec, item["embedding"])))
                dist_sq = d_euclid ** 2
                linhas.append((
                    item["chunk_id"], item["versao_publicacao"], item["content_sha256"],
                    item["artigo_id"], item["secao_id"], item["secao"], item["pagina"],
                    item["ordem_chunk"], item["texto"], item["licenca"], item["tema"],
                    item["titulo"], item["ano"], item["doi"], item["url"], item["idioma"],
                    item["fonte"], item["autores"], item["revista"], item["versao_chunker"],
                    item["metadados"], dist_sq,
                ))
            linhas.sort(key=lambda row: row[-1])
            return _ResultadoPgFake(linhas[:k])
        return _ResultadoPgFake()


class _Embeddings1024Offline:
    """Embeddings determinísticos de 1024 dimensões (unitários por hash) para testes sem Ollama."""

    def embed_documents(self, textos: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in textos]

    def embed_query(self, texto: str) -> list[float]:
        digest = hashlib.sha256(texto.encode("utf-8")).digest()
        base = [b / 255.0 for b in digest]
        return (base * 32)[:1024]


# ------------------------------------------------------------------ testes unitários (offline)

def test_repository_pgvector_buscar_status_e_porteiro(monkeypatch: pytest.MonkeyPatch):
    fake = _ConexaoRagFake()
    fake.ativa = (
        "v2", "artigos_v2", "bge-m3", "l2_quadrado", 1.026,
        1400, 200, "sentence-section-v2", 1, 2, None, None, "[]", None,
    )
    fake.chunks[("v2", "v2:a:1")] = {
        "versao_publicacao": "v2", "chunk_id": "v2:a:1", "content_sha256": "a" * 64,
        "artigo_id": "artigo_aaaaaaaaaaaa", "secao_id": "s1", "secao": "Results",
        "pagina": 4, "ordem_chunk": 1, "texto": "Active recall melhora retenção.",
        "licenca": "cc-by", "tema": "repeticao_espacada", "titulo": "Active Recall Study",
        "ano": 2025, "doi": "10.1/ar", "url": "https://ex.org/ar.pdf", "idioma": "en",
        "fonte": "openalex", "autores": "Ana; Bruno", "revista": "Ed Psych",
        "versao_chunker": "sentence-section-v2", "metadados": "{}", "embedding": [1.0, 0.0],
    }
    fake.chunks[("v2", "v2:b:1")] = {
        "versao_publicacao": "v2", "chunk_id": "v2:b:1", "content_sha256": "b" * 64,
        "artigo_id": "artigo_bbbbbbbbbbbb", "secao_id": "s2", "secao": "Intro",
        "pagina": 1, "ordem_chunk": 1, "texto": "Distante da consulta.",
        "licenca": "cc-by", "tema": "sono", "titulo": "Outro",
        "ano": 2024, "doi": "", "url": "", "idioma": "en", "fonte": "doaj",
        "autores": "", "revista": "", "versao_chunker": "sentence-section-v2",
        "metadados": "{}", "embedding": [0.0, 2.0],
    }

    monkeypatch.setattr(settings, "database_url", "postgresql://fake/studybuddy")
    monkeypatch.setattr(settings, "porteiro_tau", "")
    monkeypatch.setattr(repository, "_conectar_pg", lambda _url=None: fake)
    monkeypatch.setattr(repository, "_embutir_consulta", lambda _q, _m: [0.5, 0.0])

    assert repository.colecao_ativa() == "artigos_v2"
    assert repository.corte_porteiro() == 1.026
    assert repository.barrada(0.25) is False
    assert repository.barrada(1.20) is True

    st = repository.status_indice()
    assert st["existe"] is True
    assert st["trechos"] == 2
    assert st["caminho"] == "pgvector"
    assert st["aviso"] is None

    pares = repository.buscar("active recall", k=2)
    assert len(pares) == 2
    doc0, d0 = pares[0]
    assert doc0.page_content == "Active recall melhora retenção."
    assert doc0.metadata["source"] == "artigo_aaaaaaaaaaaa"
    assert doc0.metadata["doi"] == "10.1/ar"
    assert doc0.metadata["autores"] == "Ana; Bruno"
    assert d0 == pytest.approx(0.25, abs=1e-6)  # (1.0 - 0.5)^2 = 0.25


def test_indice_pg_idempotente_remove_orfaos_e_atualiza_health(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    data_dir = tmp_path / "base"
    data_dir.mkdir()
    (data_dir / "artigo_01_sono.txt").write_text("Dormir 8 horas melhora a memória.", encoding="utf-8")
    arq2 = data_dir / "artigo_02_temp.txt"
    arq2.write_text("Arquivo temporário para testar remoção de órfãos.", encoding="utf-8")

    fake = _ConexaoRagFake()
    monkeypatch.setattr(settings, "database_url", "postgresql://fake/studybuddy")
    monkeypatch.setattr(settings, "rag_versao_padrao", "residencia_ia_semana2")
    monkeypatch.setattr(repository, "_conectar_pg", lambda _url=None: fake)
    # O teste é sobre o índice: o Postgres e o Ollama de verdade ficam fora da checagem do /health
    monkeypatch.setattr(saude, "postgres", lambda: "ok")
    monkeypatch.setattr(saude, "ollama", lambda: "ok")

    # Antes de indexar: /health avisa degraded
    resp_sem = TestClient(app).get("/health")
    assert resp_sem.status_code == 200
    assert resp_sem.json()["status"] == "degraded"
    assert resp_sem.json()["indice"]["existe"] is False
    assert resp_sem.json()["indice"]["caminho"] == "pgvector"

    emb = _Embeddings1024Offline()
    r1 = indice.gerar_indice_pg(data_dir=data_dir, embedding_function=emb, conexao=fake)
    assert r1.arquivos_lidos == 2 and r1.total_na_colecao == 2 and r1.trechos_removidos == 0

    # Rodar de novo é idempotente (não duplica)
    r2 = indice.gerar_indice_pg(data_dir=data_dir, embedding_function=emb, conexao=fake)
    assert r2.total_na_colecao == 2 and r2.trechos_removidos == 0

    # /health passa a ok
    resp_com = TestClient(app).get("/health")
    assert resp_com.status_code == 200
    assert resp_com.json()["status"] == "ok"
    assert resp_com.json()["indice"]["existe"] is True
    assert resp_com.json()["indice"]["trechos"] == 2

    # Remover arquivo apaga órfão
    arq2.unlink()
    r3 = indice.gerar_indice_pg(data_dir=data_dir, embedding_function=emb, conexao=fake)
    assert r3.arquivos_lidos == 1 and r3.trechos_removidos == 1 and r3.total_na_colecao == 1


# ------------------------------------------------------------------ integração real Postgres + pgvector (CI / compose)

@pytest.mark.skipif(
    not os.environ.get("RAG_TEST_DATABASE_URL"),
    reason="requer Postgres com pgvector (RAG_TEST_DATABASE_URL)",
)
def test_integracao_rag_pgvector_real_indice_buscar_e_health(monkeypatch: pytest.MonkeyPatch):
    import psycopg

    url = os.environ["RAG_TEST_DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("TRUNCATE rag.chunks, rag.publicacao_ativa")

    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "rag_versao_padrao", "residencia_ia_semana2")
    monkeypatch.setattr(settings, "porteiro_tau", "")
    repository.limpar_cache_vectorstore()

    emb = _Embeddings1024Offline()
    r1 = indice.gerar_indice(data_dir=indice.DEFAULT_DATA_DIR, embedding_function=emb)
    assert r1.destino == "pgvector"
    assert r1.arquivos_lidos == 20
    assert r1.total_na_colecao >= 20

    # Idempotência no Postgres real
    r2 = indice.gerar_indice(data_dir=indice.DEFAULT_DATA_DIR, embedding_function=emb)
    assert r2.total_na_colecao == r1.total_na_colecao

    st = repository.status_indice()
    assert st["existe"] is True and st["caminho"] == "pgvector" and st["trechos"] == r1.total_na_colecao
    assert repository.corte_porteiro() == 1.026

    monkeypatch.setattr(repository, "_embutir_consulta", lambda q, _m: emb.embed_query(q))
    pares = repository.buscar("active recall spaced repetition", k=3)
    assert len(pares) == 3
    assert pares[0][1] <= pares[1][1] <= pares[2][1]
    assert pares[0][0].metadata["source"].startswith("artigo_")
