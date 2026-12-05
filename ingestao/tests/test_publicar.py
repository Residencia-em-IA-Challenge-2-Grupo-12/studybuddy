import json

import httpx
import pytest

from ingestao import publicar
from ingestao.databricks import Databricks

SHA_1 = "e5bf26a01a4f5418dbea141ea80803a342490adb0bf24812cbb802ee766a71f9"


class WarehouseOuroFalso:
    """Simula consultas SQL de studybuddy.gold.manifestos e studybuddy.gold.chunks."""

    def __init__(self, manifestos: list[list], chunks: list[list]):
        self.manifestos = manifestos
        self.chunks = chunks
        self.comandos: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/2.0/sql/statements":
            return httpx.Response(404)
        sql = json.loads(request.content)["statement"]
        self.comandos.append(sql)
        if "gold.manifestos" in sql:
            colunas = [
                "versao_publicacao", "embedding_model", "chunk_size", "chunk_overlap",
                "versao_chunker", "tau", "metricas_avaliacao_json", "aprovado_portao",
                "motivo_bloqueio", "total_docs_avaliados", "total_docs_publicados",
                "total_chunks_publicados", "publicado_em",
            ]
            linhas = self.manifestos
        else:
            colunas = [
                "chunk_id", "versao_publicacao", "content_sha256", "artigo_id", "secao_id",
                "secao", "pagina", "ordem_chunk", "texto", "licenca", "tema", "titulo",
                "ano", "doi", "versao_chunker", "embedding",
            ]
            linhas = self.chunks
        return httpx.Response(200, json={
            "statement_id": "s1",
            "status": {"state": "SUCCEEDED"},
            "manifest": {"schema": {"columns": [{"name": c} for c in colunas]}},
            "result": {"data_array": linhas},
        })


def _dbx(falso: WarehouseOuroFalso) -> Databricks:
    return Databricks(
        httpx.Client(transport=httpx.MockTransport(falso)),
        "https://dbc", "tok", "wh", "studybuddy", espera_base=0,
    )


def _linha_manifesto(versao="v2", aprovado="true", motivo=None):
    return [
        versao, "bge-m3", "1400", "200", "sentence-section-v2", "1.026",
        "{}", aprovado, motivo, "527", "512", "20715", "2026-12-05T18:00:00Z",
    ]


def _linha_chunk(versao="v2"):
    return [
        f"{versao}:{SHA_1}:0001", versao, SHA_1, f"artigo_{SHA_1[:12]}",
        f"{SHA_1}:p1:s1", "1. Introduction", "1", "1",
        "Active recall improves long-term memory consolidation in students.",
        "cc-by", "sono", "Sleep and active recall", "2024", "10.1/abc",
        "sentence-section-v2", None,
    ]


def test_publicar_bloqueia_versao_reprovada_no_portao(tmp_path):
    falso = WarehouseOuroFalso([_linha_manifesto("v9", aprovado="false", motivo="taxa_baixa")], [])
    with pytest.raises(publicar.ErroPublicacao, match="não passou no portão"):
        publicar.publicar(_dbx(falso), tmp_path, versao="v9", log=lambda *_: None)


def test_publicar_grava_em_colecao_nova_e_rollback_volta_sem_perder_dados(tmp_path):
    colecoes_memoria: dict[str, list[dict]] = {"artigos_v1": [{"id": "v1:old:0001"}]}
    publicar.gravar_ativa_atomica(tmp_path, {
        "colecao": "artigos_v1",
        "versao": "v1",
        "embedding_model": "bge-m3",
        "tau": 1.026,
        "publicado_em": "2026-12-04T10:00:00Z",
        "anterior": None,
        "historico": [],
    })

    def gravador_falso(chroma_dir, nome, chunks, embeddings, sobrescrever):
        assert nome not in colecoes_memoria  # nunca sobrescreve coleção ativa
        colecoes_memoria[nome] = chunks
        return len(chunks)

    falso = WarehouseOuroFalso([_linha_manifesto("v2")], [_linha_chunk("v2")])
    res = publicar.publicar(
        _dbx(falso),
        tmp_path,
        versao="v2",
        embedder=lambda textos, modelo: [[0.1, 0.2, 0.3] for _ in textos],
        gravador=gravador_falso,
        log=lambda *_: None,
    )

    assert res["colecao"] == "artigos_v2"
    assert res["chunks_gravados"] == 1
    assert res["ativada"] is True
    assert "artigos_v1" in colecoes_memoria and "artigos_v2" in colecoes_memoria

    ativa = publicar.ler_ativa(tmp_path)
    assert ativa["colecao"] == "artigos_v2"
    assert ativa["versao"] == "v2"
    assert ativa["anterior"]["colecao"] == "artigos_v1"

    # Rollback volta para artigos_v1 sem tocar nos dados das duas coleções
    estado_rb = publicar.rollback(tmp_path, verificar_colecao=lambda _d, nome: nome in colecoes_memoria)
    assert estado_rb["colecao"] == "artigos_v1"
    assert estado_rb["versao"] == "v1"
    assert publicar.ler_ativa(tmp_path)["colecao"] == "artigos_v1"
    assert "artigos_v2" in colecoes_memoria  # dados da v2 preservados


def test_rollback_sem_anterior_falha(tmp_path):
    with pytest.raises(publicar.ErroPublicacao, match="nenhuma publicação"):
        publicar.rollback(tmp_path, verificar_colecao=lambda *_: True)


def test_metadados_chroma_carrega_campos_obrigatorios():
    meta = publicar.metadados_chroma({
        "chunk_id": f"v2:{SHA_1}:0001",
        "versao_publicacao": "v2",
        "content_sha256": SHA_1,
        "artigo_id": f"artigo_{SHA_1[:12]}",
        "secao_id": f"{SHA_1}:p1:s1",
        "secao": "Methods",
        "pagina": 3,
        "licenca": "cc-by",
        "tema": "sono",
        "titulo": "Sleep Study",
    })
    assert meta["source"] == f"artigo_{SHA_1[:12]}"
    assert meta["artigo_id"] == f"artigo_{SHA_1[:12]}"
    assert meta["doc_id"] == SHA_1
    assert meta["secao"] == "Methods"
    assert meta["pagina"] == 3
    assert meta["licenca"] == "cc-by"
    assert meta["tema"] == "sono"
