"""Testes do índice vetorial reproduzível (`make indice`) no pgvector, idempotência e `/health`."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fakes_pg import ConexaoRagPgFake
from fastapi.testclient import TestClient
import pytest

from app.core.config import API_DIR, settings
from app.infra import saude
from app.main import app
from app.modules.rag import indice, repository


class _EmbeddingsOffline:
    """Embeddings determinísticos locais para testar geração do índice pgvector sem Ollama."""

    def embed_documents(self, textos: list[str]) -> list[list[float]]:
        vetores: list[list[float]] = []
        for texto in textos:
            digest = hashlib.sha256(texto.encode("utf-8")).digest()
            vetores.append([b / 255.0 for b in digest[:16]])
        return vetores


def test_gerar_indice_a_partir_de_api_data_e_idempotente():
    fake = ConexaoRagPgFake()
    emb = _EmbeddingsOffline()

    # Primeira execução sobre os 20 resumos da demo (sem notebook)
    res1 = indice.gerar_indice(
        data_dir=indice.DEFAULT_DATA_DIR,
        colecao="residencia_ia_semana2",
        embedding_function=emb,
        conexao=fake,
    )
    assert res1.destino == "pgvector"
    assert res1.arquivos_lidos == 20
    assert res1.trechos_gravados >= 20
    assert res1.total_na_colecao == res1.trechos_gravados
    assert res1.trechos_removidos == 0

    ids_1 = sorted(cid for (v, cid) in fake.chunks if v == "residencia_ia_semana2")
    assert len(ids_1) == res1.total_na_colecao
    assert all(
        chunk["artigo_id"].startswith("artigo_")
        for (v, _), chunk in fake.chunks.items()
        if v == "residencia_ia_semana2"
    )

    # Segunda execução: idempotente — não duplica chunks
    res2 = indice.gerar_indice(
        data_dir=indice.DEFAULT_DATA_DIR,
        colecao="residencia_ia_semana2",
        embedding_function=emb,
        conexao=fake,
    )
    assert res2.total_na_colecao == res1.total_na_colecao
    assert res2.trechos_gravados == res1.trechos_gravados
    assert res2.trechos_removidos == 0

    ids_2 = sorted(cid for (v, cid) in fake.chunks if v == "residencia_ia_semana2")
    assert ids_2 == ids_1


def test_gerar_indice_remove_orfaos_quando_arquivo_sai_de_data(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    arq_a = data_dir / "artigo_01_teste.txt"
    arq_b = data_dir / "artigo_02_temporario.txt"
    arq_a.write_text("Active recall melhora a retenção de longo prazo.", encoding="utf-8")
    arq_b.write_text("Conteúdo temporário que será removido depois.", encoding="utf-8")

    fake = ConexaoRagPgFake()
    emb = _EmbeddingsOffline()

    res1 = indice.gerar_indice(data_dir=data_dir, colecao="col_teste", embedding_function=emb, conexao=fake)
    assert res1.total_na_colecao == 2

    arq_b.unlink()
    res2 = indice.gerar_indice(data_dir=data_dir, colecao="col_teste", embedding_function=emb, conexao=fake)
    assert res2.arquivos_lidos == 1
    assert res2.trechos_removidos == 1
    assert res2.total_na_colecao == 1


def test_health_avisa_quando_indice_nao_existe_e_fica_ok_apos_gerar(
    monkeypatch: pytest.MonkeyPatch,
):
    fake = ConexaoRagPgFake()
    monkeypatch.setattr(settings, "database_url", "postgresql://fake/studybuddy")
    monkeypatch.setattr(settings, "rag_versao_padrao", "residencia_ia_semana2")
    monkeypatch.setattr(repository, "_conectar_pg", lambda _url=None: fake)
    repository.limpar_cache_vectorstore()
    # O teste é sobre o índice: Postgres e Ollama de verdade ficam fora ([11.2] checa os dois no /health)
    monkeypatch.setattr(saude, "postgres", lambda: "ok")
    monkeypatch.setattr(saude, "ollama", lambda: "ok")

    with TestClient(app) as client:
        resp_sem = client.get("/health")
        assert resp_sem.status_code == 200
        dados_sem = resp_sem.json()
        assert dados_sem["status"] == "degraded"
        assert dados_sem["indice"]["existe"] is False
        assert dados_sem["indice"]["trechos"] == 0
        assert dados_sem["indice"]["caminho"] == "pgvector"
        assert "make indice" in dados_sem["indice"]["aviso"]

        # Gera o índice sem notebook e valida novamente /health
        resumo = indice.gerar_indice(
            data_dir=indice.DEFAULT_DATA_DIR,
            colecao="residencia_ia_semana2",
            embedding_function=_EmbeddingsOffline(),
            conexao=fake,
        )

        resp_com = client.get("/health")
        assert resp_com.status_code == 200
        dados_com = resp_com.json()
        assert dados_com["status"] == "ok"
        assert dados_com["indice"]["existe"] is True
        assert dados_com["indice"]["trechos"] == resumo.total_na_colecao
        assert dados_com["indice"]["aviso"] is None


def test_makefile_expoe_alvo_indice():
    makefile = (API_DIR.parent / "Makefile").read_text(encoding="utf-8")
    assert "indice:" in makefile
    assert "app.modules.rag.indice" in makefile
