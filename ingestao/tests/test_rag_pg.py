"""Testes unitários e de integração da base científica no PostgreSQL + pgvector ([18.2])."""

from __future__ import annotations

import json
import os

import httpx
import pytest

from ingestao import publicar, rag_pg
from ingestao.databricks import Databricks
from ingestao.tests.pg_falso import ConexaoPgFake

SHA_1 = "e5bf26a01a4f5418dbea141ea80803a342490adb0bf24812cbb802ee766a71f9"
SHA_2 = "1111111111112222222222223333333333334444444444445555555555556666"


def _dbx_falso(versao: str, chunks_linhas: list[list]) -> Databricks:
    def handler(request: httpx.Request) -> httpx.Response:
        sql = json.loads(request.content)["statement"]
        if "gold.manifestos" in sql:
            cols = [
                "versao_publicacao", "embedding_model", "chunk_size", "chunk_overlap",
                "versao_chunker", "tau", "metricas_avaliacao_json", "aprovado_portao",
                "motivo_bloqueio", "total_docs_avaliados", "total_docs_publicados",
                "total_chunks_publicados", "publicado_em",
            ]
            linhas = [[
                versao, "bge-m3", "1400", "200", "sentence-section-v2", "1.026",
                "{}", "true", None, "1", "1", str(len(chunks_linhas)), "2026-12-08T15:00:00Z",
            ]]
        elif "documentos_brutos" in sql:
            cols, linhas = ["content_sha256", "autores", "revista"], []
        else:
            cols = [
                "chunk_id", "versao_publicacao", "content_sha256", "artigo_id", "secao_id",
                "secao", "pagina", "ordem_chunk", "texto", "licenca", "tema", "titulo",
                "ano", "doi", "source_url", "idioma", "fonte", "versao_chunker", "embedding",
            ]
            linhas = chunks_linhas
        return httpx.Response(200, json={
            "statement_id": "s1",
            "status": {"state": "SUCCEEDED"},
            "manifest": {"schema": {"columns": [{"name": c} for c in cols]}},
            "result": {"data_array": linhas},
        })

    return Databricks(
        httpx.Client(transport=httpx.MockTransport(handler)),
        "https://dbc", "tok", "wh", "studybuddy", espera_base=0,
    )


def _linha_gold(versao: str, sha: str, tema: str, vetor: list[float]) -> list:
    return [
        f"{versao}:{sha}:0001", versao, sha, f"artigo_{sha[:12]}",
        f"{sha}:p1:s1", "1. Intro", "1", "1",
        f"Texto sobre {tema} ({versao}).", "cc-by", tema, f"Titulo {versao}",
        "2025", "10.1/x", "https://a.org/x.pdf", "en", "europepmc",
        "sentence-section-v2", json.dumps(vetor),
    ]


# ------------------------------------------------------------------ testes unitários

def test_ddl_rag_define_extensao_hnsw_e_publicacao_ativa():
    sql = (rag_pg.SQL_RAG_DIR / "001_schema_rag.sql").read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "CREATE TABLE IF NOT EXISTS rag.chunks" in sql
    assert "vector(1024)" in sql
    assert "USING hnsw (embedding vector_l2_ops)" in sql
    assert "CREATE TABLE IF NOT EXISTS rag.publicacao_ativa" in sql
    assert "CHECK (id = 1)" in sql


def test_formatar_vetor_e_tau_euclidiano():
    assert rag_pg.formatar_vetor([0.5, -1.25]) == "[0.5,-1.25]"
    assert rag_pg.tau_euclidiano(1.026) == 1.0129
    assert rag_pg.tau_euclidiano(None) is None
    with pytest.raises(rag_pg.ErroRagPg, match="vazio"):
        rag_pg.formatar_vetor([])
    with pytest.raises(rag_pg.ErroRagPg, match="não finito"):
        rag_pg.formatar_vetor([float("nan")])


def test_publicar_pg_usa_copy_sem_ollama_ativa_e_faz_rollback_por_update():
    conn = ConexaoPgFake()
    v1_chunk = _linha_gold("v1", SHA_1, "sono", [1.0, 0.0, 0.0])
    v2_chunk = _linha_gold("v2", SHA_2, "sono", [0.95, 0.05, 0.0])

    # Publica v1 sem chamar Ollama (embedding já veio do gold)
    def embedder_proibido(_textos, _modelo):
        raise AssertionError("não deve chamar Ollama quando embedding já está no gold")

    res_v1 = publicar.publicar_pg(
        _dbx_falso("v1", [v1_chunk]),
        conn,
        versao="v1",
        embedder=embedder_proibido,
        portao=False,
        migrar=False,
        experimento_mlflow=None,
        tabela_portao=None,
        log=lambda *_: None,
    )
    assert res_v1["destino"] == "pgvector"
    assert res_v1["chunks_gravados"] == 1
    assert res_v1["embeddings_do_gold"] == 1
    assert res_v1["embeddings_gerados_local"] == 0
    assert res_v1["metrica_distancia"] == "l2_quadrado"
    assert res_v1["tau_euclidiano"] == 1.0129
    assert any(c.startswith("COPY rag.chunks (") and c.endswith("FROM STDIN") for c in conn.comandos)

    # Publica v2 com portão [7.5] comparando contra v1
    res_v2 = publicar.publicar_pg(
        _dbx_falso("v2", [v2_chunk]),
        conn,
        versao="v2",
        embedder=embedder_proibido,
        avaliador=lambda _c, v: {
            "k": 5, "perguntas_em_escopo": 10, "perguntas_fora_de_escopo": 5,
            "acerto_tema_at_k": 0.9, "auc_separacao": 0.98, "recusa_sem_erro": 0.8,
            "tau_calibrado": 1.026, "d1_em_escopo_max": 0.95,
        },
        migrar=False,
        experimento_mlflow=None,
        tabela_portao=None,
        log=lambda *_: None,
    )
    assert res_v2["ativada"] is True
    ativa_v2 = rag_pg.ler_publicacao_ativa(conn)
    assert ativa_v2["versao"] == "v2"
    assert ativa_v2["anterior"]["versao"] == "v1"

    # Rollback vira UPDATE em rag.publicacao_ativa e preserva os chunks das duas versões
    rb = rag_pg.rollback_pg(conn)
    assert rb["versao"] == "v1"
    assert rb["anterior"]["versao"] == "v2"
    assert any(c.startswith("UPDATE rag.publicacao_ativa") for c in conn.comandos)
    assert rag_pg.versao_existe_pg(conn, "v1") and rag_pg.versao_existe_pg(conn, "v2")


# ------------------------------------------------------------------ integração real Postgres + pgvector (CI / compose)

@pytest.mark.skipif(
    not os.environ.get("INGESTAO_TEST_DATABASE_URL"),
    reason="requer Postgres com pgvector (INGESTAO_TEST_DATABASE_URL)",
)
def test_integracao_pgvector_real_copy_hnsw_e_rollback():
    import psycopg

    url = os.environ["INGESTAO_TEST_DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as conn:
        rag_pg.migrar_rag(conn)
        conn.execute("TRUNCATE rag.chunks, rag.publicacao_ativa")

        def vec_1024(v0: float, v1: float, v2: float = 0.0) -> list[float]:
            return [v0, v1, v2] + [0.0] * 1021

        c_v1 = {
            "chunk_id": "v1:doc1:0001", "content_sha256": SHA_1, "artigo_id": f"artigo_{SHA_1[:12]}",
            "texto": "Sono consolida memória.", "tema": "sono", "licenca": "cc-by",
            "titulo": "Sleep V1", "ano": 2024, "doi": "10.1/v1",
        }
        c_v2 = {
            "chunk_id": "v2:doc2:0001", "content_sha256": SHA_2, "artigo_id": f"artigo_{SHA_2[:12]}",
            "texto": "Procrastinação acadêmica.", "tema": "procrastinacao", "licenca": "cc-by",
            "titulo": "Procrastination V2", "ano": 2025, "doi": "10.1/v2",
        }

        assert rag_pg.copiar_chunks_pg(conn, "v1", [c_v1], [vec_1024(1.0, 0.0)]) == 1
        rag_pg.ativar_publicacao_pg(
            conn, versao="v1", colecao="artigos_v1",
            manifesto={"embedding_model": "bge-m3", "tau": 1.026, "total_docs_publicados": 1},
            total_chunks_gravados=1,
        )

        assert rag_pg.copiar_chunks_pg(conn, "v2", [c_v2], [vec_1024(0.0, 1.0)]) == 1
        rag_pg.ativar_publicacao_pg(
            conn, versao="v2", colecao="artigos_v2",
            manifesto={"embedding_model": "bge-m3", "tau": 1.026, "total_docs_publicados": 1},
            total_chunks_gravados=1,
        )

        # Busca HNSW retorna distância L2 ao quadrado exata: (0 - 0)^2 + (1 - 0.5)^2 = 0.25
        buscar = rag_pg.busca_pgvector(conn, "v2", lambda _qs: [vec_1024(0.0, 0.5)])
        (res_q,) = buscar(["teste"], 1)
        assert res_q[0][0] == "procrastinacao"
        assert res_q[0][1] == pytest.approx(0.25, abs=1e-5)

        # Rollback volta para v1 via UPDATE preservando v2
        estado_rb = rag_pg.rollback_pg(conn)
        assert estado_rb["versao"] == "v1"
        assert rag_pg.versao_existe_pg(conn, "v1") and rag_pg.versao_existe_pg(conn, "v2")


def test_rollback_restaura_os_metadados_da_versao_anterior():
    conn = ConexaoPgFake()
    chunk = {"chunk_id": "c1", "content_sha256": SHA_1, "artigo_id": "a1", "texto": "t", "tema": "sono"}
    for versao, tamanho, chunker, portao_v in (("v1", 500, "chunker-v1", None),
                                               ("v2", 800, "chunker-v2", {"aprovado": True, "contra": "v1"})):
        rag_pg.copiar_chunks_pg(conn, versao, [{**chunk, "chunk_id": f"{versao}:c1"}], [[1.0, 0.0, 0.0]])
        rag_pg.ativar_publicacao_pg(
            conn, versao=versao, colecao=f"artigos_{versao}", total_chunks_gravados=1, portao=portao_v,
            manifesto={"tau": "1.0", "chunk_size": tamanho, "chunk_overlap": tamanho // 10,
                       "versao_chunker": chunker, "total_docs_publicados": tamanho // 100},
        )
    assert rag_pg.ler_publicacao_ativa(conn)["chunk_size"] == 800

    estado = rag_pg.rollback_pg(conn)
    assert estado["versao"] == "v1"
    assert (estado["chunk_size"], estado["chunk_overlap"], estado["versao_chunker"], estado["total_docs"]) == (
        500, 50, "chunker-v1", 5)
    assert estado["portao"] is None  # o portão da v2 não fica atribuído à v1
    assert estado["anterior"]["versao"] == "v2" and estado["anterior"]["chunk_size"] == 800
