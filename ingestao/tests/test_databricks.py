import json
from datetime import datetime, timezone

import httpx
import pytest

from ingestao import databricks
from ingestao.databricks import Databricks, ErroDatabricks


class DatabricksFalso:
    """Imita a Files API e a SQL Statement Execution API."""

    def __init__(self, estados=("SUCCEEDED",), arquivos_existentes=()):
        self.arquivos = {p: b"" for p in arquivos_existentes}
        self.apagados = []
        self.comandos = []
        self.estados = list(estados)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok"
        caminho = request.url.path
        if caminho.startswith("/api/2.0/fs/files"):
            arquivo = caminho.removeprefix("/api/2.0/fs/files")
            if request.method == "PUT":
                if arquivo in self.arquivos:
                    return httpx.Response(409)
                self.arquivos[arquivo] = request.content
                return httpx.Response(204)
            if request.method == "DELETE":
                self.apagados.append(arquivo)
                self.arquivos.pop(arquivo, None)
                return httpx.Response(204)
        if caminho == "/api/2.0/sql/statements" and request.method == "POST":
            corpo = json.loads(request.content)
            assert corpo["warehouse_id"] == "wh"
            self.comandos.append(corpo["statement"])
            return httpx.Response(200, json={"statement_id": "s1", "status": {"state": self.estados.pop(0)}})
        if caminho == "/api/2.0/sql/statements/s1":
            estado = self.estados.pop(0)
            erro = {"message": "tabela não existe"} if estado == "FAILED" else None
            return httpx.Response(200, json={"statement_id": "s1", "status": {"state": estado, "error": erro}})
        return httpx.Response(404)


def dbx(falso):
    cliente = httpx.Client(transport=httpx.MockTransport(falso))
    return Databricks(cliente, "https://dbc.cloud.databricks.com/", "tok", "wh", "workspace", "studybuddy_bronze", espera_base=0)


def test_enviar_arquivo_e_ja_existir_nao_e_erro():
    falso = DatabricksFalso(arquivos_existentes=["/Volumes/workspace/studybuddy_bronze/pdfs/ab/x.pdf"])
    d = dbx(falso)
    d.enviar_arquivo("/Volumes/workspace/studybuddy_bronze/pdfs/cd/y.pdf", b"%PDF-1")
    d.enviar_arquivo("/Volumes/workspace/studybuddy_bronze/pdfs/ab/x.pdf", b"%PDF-1")
    assert falso.arquivos["/Volumes/workspace/studybuddy_bronze/pdfs/cd/y.pdf"] == b"%PDF-1"


def test_sql_espera_terminar(monkeypatch):
    monkeypatch.setattr(databricks.time, "sleep", lambda s: None)
    falso = DatabricksFalso(estados=["PENDING", "RUNNING", "SUCCEEDED"])
    assert dbx(falso).sql("SELECT 1")["status"]["state"] == "SUCCEEDED"


def test_sql_que_falha_levanta_erro():
    falso = DatabricksFalso(estados=["FAILED"])
    falso.estados = ["PENDING", "FAILED"]
    with pytest.raises(ErroDatabricks, match="tabela não existe"):
        dbx(falso).sql("SELECT 1")


def test_preparar_cria_schema_volume_e_tabela():
    falso = DatabricksFalso(estados=["SUCCEEDED"] * 3)
    dbx(falso).preparar()
    assert falso.comandos[0] == "CREATE SCHEMA IF NOT EXISTS `workspace`.`studybuddy_bronze`"
    assert falso.comandos[1] == "CREATE VOLUME IF NOT EXISTS `workspace`.`studybuddy_bronze`.pdfs"
    assert "CREATE TABLE IF NOT EXISTS `workspace`.`studybuddy_bronze`.documentos_brutos" in falso.comandos[2]
    assert "USING DELTA" in falso.comandos[2]


def test_carregar_lote_faz_um_merge_e_apaga_o_manifesto():
    falso = DatabricksFalso()
    dbx(falso).carregar_lote([{"id": 1, "source_url": "https://a"}, {"id": 2, "source_url": "https://b"}])
    (merge,) = falso.comandos
    assert merge.strip().startswith("MERGE INTO `workspace`.`studybuddy_bronze`.documentos_brutos")
    assert "ON t.content_sha256 = s.content_sha256" in merge and "t.source_url" not in merge
    assert "PARTITION BY content_sha256" in merge  # duas URLs com o mesmo PDF no mesmo lote: uma linha só
    (manifesto,) = falso.apagados
    assert manifesto.startswith("/Volumes/workspace/studybuddy_bronze/pdfs/_manifestos/") and f"read_files('{manifesto}'" in merge
    assert manifesto not in falso.arquivos


def test_manifesto_e_apagado_mesmo_se_o_merge_falhar():
    falso = DatabricksFalso(estados=["FAILED"])
    with pytest.raises(ErroDatabricks):
        dbx(falso).carregar_lote([{"id": 1}])
    assert len(falso.apagados) == 1


def test_linha_para_delta():
    linha = {"id": 7, "fonte": "doaj", "source_url": "https://a.pdf", "doi": "10.1/a", "licenca": "cc-by",
             "origem": "automatica", "metadados": {"titulo": "T", "autores": ["Ana"], "ano": 2020, "resumo": "R",
                                                   "tema": "sono"},
             "content_type": "application/pdf", "tamanho_bytes": 10, "content_sha256": "ab" * 32, "run_id": "r",
             "received_at": datetime(2026, 12, 2, tzinfo=timezone.utc), "tema": None, "relevancia": 0.8}
    delta = databricks.linha_para_delta(linha, "/Volumes/w/bronze/pdfs/ab/x.pdf")
    assert {k for k, _ in databricks.COLUNAS} == set(delta)
    assert (delta["tema"], delta["titulo"], delta["autores"], delta["relevancia"]) == ("sono", "T", ["Ana"], 0.8)
    assert delta["received_at"] == "2026-12-02T00:00:00+00:00"


def test_carregar_embeddings_ouro_faz_merge_e_limpa_temporario():
    falso = DatabricksFalso()
    dbx(falso).carregar_embeddings_ouro([
        {"chunk_id": "v2:a:1", "versao_publicacao": "v2", "embedding": [0.1, 0.2]},
    ])
    (merge,) = falso.comandos
    assert merge.strip().startswith("MERGE INTO `workspace`.gold.chunks AS t")
    assert "ON t.versao_publicacao = s.versao_publicacao AND t.chunk_id = s.chunk_id" in merge
    assert "WHEN MATCHED THEN UPDATE SET t.embedding = s.embedding" in merge
    (arq,) = falso.apagados
    assert arq.startswith("/Volumes/workspace/studybuddy_bronze/pdfs/_embeddings/") and arq not in falso.arquivos


def test_carregar_embeddings_ouro_limpa_temporario_mesmo_se_falhar():
    falso = DatabricksFalso(estados=["FAILED"])
    with pytest.raises(ErroDatabricks):
        dbx(falso).carregar_embeddings_ouro([{"chunk_id": "c1", "versao_publicacao": "v2", "embedding": [0.1]}])
    assert len(falso.apagados) == 1


def test_consultar_com_links_externos_percorre_paginas_sem_enviar_bearer():
    from ingestao import dados

    chamadas: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        chamadas.append((str(request.url), request.headers.get("authorization")))
        if request.url.path == "/api/2.0/sql/statements":
            corpo = json.loads(request.content)
            assert corpo["disposition"] == "EXTERNAL_LINKS"
            assert corpo["format"] == "JSON_ARRAY"
            return httpx.Response(200, json={
                "statement_id": "s1",
                "status": {"state": "SUCCEEDED"},
                "manifest": {"schema": {"columns": [{"name": "chunk_id"}]}},
                "result": {
                    "external_links": [{
                        "chunk_index": 0,
                        "external_link": "https://storage.exemplo/chunk0.json",
                        "next_chunk_internal_link": "/api/2.0/sql/statements/s1/result/chunks/1",
                    }],
                },
            })
        if request.url.path == "/api/2.0/sql/statements/s1/result/chunks/1":
            return httpx.Response(200, json={
                "external_links": [{
                    "chunk_index": 1,
                    "external_link": "https://storage.exemplo/chunk1.json",
                }],
            })
        if str(request.url) == "https://storage.exemplo/chunk0.json":
            assert "authorization" not in request.headers
            return httpx.Response(200, json=[["c1"], ["c2"]])
        if str(request.url) == "https://storage.exemplo/chunk1.json":
            assert "authorization" not in request.headers
            return httpx.Response(200, json=[["c3"]])
        return httpx.Response(404)

    cliente = httpx.Client(transport=httpx.MockTransport(handler))
    d = Databricks(cliente, "https://dbc.cloud.databricks.com", "tok", "wh", "studybuddy", espera_base=0)
    linhas = dados.consultar(d, "SELECT chunk_id FROM t", links_externos=True)
    assert [l["chunk_id"] for l in linhas] == ["c1", "c2", "c3"]
    assert any(url.startswith("https://storage.exemplo") and auth is None for url, auth in chamadas)


def test_schema_padrao_e_bronze_e_nome_invalido_e_recusado():
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    d = Databricks(cliente, "https://dbc", "tok", "wh", "studybuddy")
    assert d.tabela == "`studybuddy`.`bronze`.documentos_brutos" and d.volume == "/Volumes/studybuddy/bronze/pdfs"
    with pytest.raises(ValueError, match="schema"):
        Databricks(cliente, "https://dbc", "tok", "wh", "studybuddy", "bronze`; DROP TABLE x; --")
