"""Testes de materiais do estudante no PostgreSQL + pgvector (`app.material_trechos` — [18.3]).

Cobre:
- DDL (`app.documentos`, `app.documento_materiais`, `app.material_trechos`, HNSW, `ON DELETE CASCADE`, trigger e RLS);
- Isolamento entre estudantes (filtro SQL + contexto `app.estudante_id` para RLS);
- Citação `[Fonte: arquivo.pdf, p. N]` no fluxo `responder_sobre_material`;
- Exclusão transacional em cascata ao remover material, documento ou conta;
- Teste de integração real contra `pgvector/pgvector:pg17` (CI) validando RLS com role sem `BYPASSRLS`.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from fakes_pg import ConexaoMateriaisPgFake
from fastapi.testclient import TestClient
import pytest

from app.core.config import API_DIR, settings
from app.main import app
from app.modules.agentes.research.banco import RepositorioEstudante
from app.modules.fluxo import router as fluxo_router
from app.modules.multimodal import (
    DocumentoEnviado,
    ExtratorFake,
    PaginaPDFExtraida,
    RepositorioMateriaisPgvector,
    criar_repositorio_materiais,
    responder_sobre_material,
)
from app.modules.multimodal import router as multimodal_router
from app.modules.multimodal.service import CachePaginasPendentes


class _EmbeddingsSemanticosFake:
    """Embeddings determinísticos por palavras-chave (1024 dims) para validar busca e porteiro offline."""

    _PALAVRAS = ("derivada", "integral", "calculo", "historia", "revolucao", "prova", "p1", "p2", "cronograma")

    def _vec(self, texto: str) -> list[float]:
        baixo = texto.lower()
        base = [1.0 if p in baixo else 0.0 for p in self._PALAVRAS]
        if not any(base):
            digest = hashlib.sha256(baixo.encode("utf-8")).digest()
            base = [b / 255.0 for b in digest[: len(self._PALAVRAS)]]
        return base + [0.0] * (1024 - len(base))

    def embed_documents(self, textos: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in textos]

    def embed_query(self, texto: str) -> list[float]:
        return self._vec(texto)


# ------------------------------------------------------------------ testes unitários

def test_ddl_app_material_trechos_define_cascade_hnsw_e_rls():
    sql = (API_DIR.parent / "scripts" / "sql" / "app" / "001_material_trechos.sql").read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "CREATE SCHEMA IF NOT EXISTS app" in sql
    assert "CREATE TABLE IF NOT EXISTS app.material_trechos" in sql
    assert "vector(1024)" in sql
    assert "ON DELETE CASCADE" in sql
    assert "USING hnsw (embedding vector_l2_ops)" in sql
    assert "trg_app_limpar_documento_sem_materiais" in sql
    assert "ENABLE ROW LEVEL SECURITY" in sql
    assert "FORCE ROW LEVEL SECURITY" in sql
    assert "current_setting('app.estudante_id', true)" in sql


def test_isolamento_entre_estudantes_e_rls_context():
    conn = ConexaoMateriaisPgFake()
    repo = RepositorioMateriaisPgvector(conexao=conn, embedding_function=_EmbeddingsSemanticosFake())

    repo.indexar_paginas(
        "est-alice",
        [PaginaPDFExtraida(numero=1, texto="Derivada e integral de Calculo 1; Prova P1 em 10/11.")],
        documento_id="doc-alice",
        nome_arquivo="calculo.pdf",
    )
    repo.indexar_paginas(
        "est-bruno",
        [PaginaPDFExtraida(numero=1, texto="Revolucao industrial em Historia Moderna.")],
        documento_id="doc-bruno",
        nome_arquivo="historia.pdf",
    )
    # IDs com slugs colidentes ("ana.silva" vs "ana_silva") continuam isolados pelo estudante_id exato
    repo.indexar_paginas(
        "ana.silva",
        [PaginaPDFExtraida(numero=1, texto="Cronograma exclusivo de ana ponto silva.")],
        documento_id="doc-1",
        nome_arquivo="a.pdf",
    )

    pares_alice = repo.buscar("est-alice", "prova p1 calculo")
    assert len(pares_alice) == 1
    assert pares_alice[0][0].metadata["estudante_id"] == "est-alice"
    assert pares_alice[0][0].metadata["arquivo"] == "calculo.pdf"

    assert repo.buscar("est-alice", "historia revolucao")[0][0].metadata["estudante_id"] == "est-alice"
    assert repo.apagar_documento("est-bruno", "doc-alice") == 0
    assert repo.contar_trechos("est-alice") == 1
    assert repo.apagar_documento("ana_silva", "doc-1") == 0
    assert repo.contar_trechos("ana.silva") == 1
    assert "est-alice" in conn.rls_historico and "est-bruno" in conn.rls_historico


def test_citacao_arquivo_pagina_com_repositorio_pgvector():
    conn = ConexaoMateriaisPgFake()
    repo = RepositorioMateriaisPgvector(conexao=conn, embedding_function=_EmbeddingsSemanticosFake())
    repo.indexar_paginas(
        "est-alice",
        [
            PaginaPDFExtraida(numero=1, texto="Ementa geral da disciplina de Calculo."),
            PaginaPDFExtraida(numero=2, texto="A Prova P1 de Calculo com derivada e integral sera em 14/11."),
        ],
        documento_id="doc-ementa",
        nome_arquivo="ementa_calculo.pdf",
    )

    res = responder_sobre_material(
        "est-alice",
        "Quando e a prova p1 de calculo com derivada e integral?",
        repositorio=repo,
        corte_tau=1.5,
        gerador=lambda _ctx, _q: (
            "A P1 sera em 14/11 [Fonte: ementa_calculo.pdf, p. 2]. "
            "Nota inventada [Fonte: ementa_calculo.pdf, p. 99]."
        ),
    )
    assert res.barrada_pelo_porteiro is False
    assert "[Fonte: ementa_calculo.pdf, p. 2]" in res.resposta
    assert "p. 99" not in res.resposta
    assert res.verificacao is not None
    assert res.verificacao["sem_citacao"] is False
    assert any("ementa_calculo.pdf" in c for c in res.verificacao["citadas"])


def test_excluir_ultimo_material_documento_ou_estudante_apaga_trechos_em_cascata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    repo_estudante = RepositorioEstudante(tmp_path / "estudantes.db")
    conn_pg = ConexaoMateriaisPgFake()
    repo_pg = RepositorioMateriaisPgvector(conexao=conn_pg, embedding_function=_EmbeddingsSemanticosFake())
    cache = CachePaginasPendentes()

    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    app.dependency_overrides[fluxo_router.get_repositorio] = lambda: repo_estudante
    app.dependency_overrides[fluxo_router.get_repositorio_vetorial] = lambda: repo_pg
    app.dependency_overrides[multimodal_router.get_extrator_documentos] = lambda: ExtratorFake()
    app.dependency_overrides[multimodal_router.get_cache_paginas] = lambda: cache

    try:
        client = TestClient(app)
        h_ana = {"X-Estudante-Id": "est-ana"}

        doc_ana = DocumentoEnviado(
            id="doc-ana-1", estudante_id="est-ana", tipo="pdf",
            nome_arquivo="apostila.pdf", hash="a" * 64, paginas=2,
        )
        m1 = {"id": "mat-1", "disciplina": "Calculo", "titulo": "Derivadas", "carga": "alta",
              "horas_estimadas": 3, "dificuldade": 4, "prazo": None}
        m2 = {"id": "mat-2", "disciplina": "Calculo", "titulo": "Integrais", "carga": "baixa",
              "horas_estimadas": 2, "dificuldade": 3, "prazo": None}

        resp_conf = client.post(
            "/multimodal/confirmar",
            json={"documento": doc_ana.model_dump(mode="json"), "materiais": [m1, m2], "janelas": []},
            headers=h_ana,
        )
        assert resp_conf.status_code == 200, resp_conf.text
        assert resp_conf.json()["colecao_vetorial"] == "app.material_trechos"
        assert repo_pg.contar_trechos("est-ana") > 0

        # Outra estudante tem seu próprio documento intacto
        repo_pg.indexar_paginas(
            "est-bia",
            [PaginaPDFExtraida(numero=1, texto="Material da Bia.")],
            documento_id="doc-bia-1",
            nome_arquivo="bia.pdf",
        )

        # Apagar o 1º material ainda preserva o documento e os trechos (mat-2 continua vinculado)
        assert client.delete("/fluxo/materiais/mat-1", headers=h_ana).status_code == 204
        assert repo_pg.contar_trechos("est-ana") > 0

        # Apagar o último material dispara trigger + ON DELETE CASCADE na mesma transação
        assert client.delete("/fluxo/materiais/mat-2", headers=h_ana).status_code == 204
        assert repo_pg.contar_trechos("est-ana") == 0
        assert repo_pg.listar_documentos("est-ana") == []
        assert repo_pg.contar_trechos("est-bia") == 1  # isolamento preservado

        # Excluir estudante remove tudo em cascata
        assert repo_pg.excluir_estudante("est-bia") is True
        assert repo_pg.contar_trechos("est-bia") == 0
    finally:
        app.dependency_overrides.clear()


def test_fabrica_escolhe_pgvector_quando_database_url_ativa(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "database_url", "postgresql://studybuddy:studybuddy@localhost:5433/studybuddy")
    assert isinstance(criar_repositorio_materiais(), RepositorioMateriaisPgvector)


# ------------------------------------------------------------------ integração real Postgres + pgvector (CI)

@pytest.mark.skipif(
    not os.environ.get("RAG_TEST_DATABASE_URL"),
    reason="requer Postgres com pgvector (RAG_TEST_DATABASE_URL)",
)
def test_integracao_pgvector_real_materiais_cascade_e_rls():
    import psycopg

    url = os.environ["RAG_TEST_DATABASE_URL"]
    emb = _EmbeddingsSemanticosFake()
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("TRUNCATE app.documentos CASCADE")

        repo = RepositorioMateriaisPgvector(conexao=conn, embedding_function=emb)
        repo.indexar_paginas(
            "est-alice",
            [
                PaginaPDFExtraida(numero=1, texto="Ementa de Calculo com derivada."),
                PaginaPDFExtraida(numero=2, texto="Prova P1 com integral definida."),
            ],
            documento_id="doc-alice-1",
            nome_arquivo="calculo.pdf",
            material_ids=["mat-a1", "mat-a2"],
        )
        repo.indexar_paginas(
            "est-bruno",
            [PaginaPDFExtraida(numero=1, texto="Historia e revolucao industrial.")],
            documento_id="doc-bruno-1",
            nome_arquivo="historia.pdf",
            material_ids=["mat-b1"],
        )

        # 1) Busca isolada + distância L2 ao quadrado via HNSW
        pares = repo.buscar("est-alice", "prova p1 integral", k=2)
        assert len(pares) == 2
        assert all(d.metadata["estudante_id"] == "est-alice" for d, _ in pares)
        assert pares[0][0].metadata["pagina"] == 2
        assert pares[0][0].metadata["source"] == "calculo.pdf"

        # 2) Validação real de Row-Level Security (segunda barreira) com role sem BYPASSRLS
        conn.execute(
            """
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'studybuddy_rls_test') THEN
                    CREATE ROLE studybuddy_rls_test NOLOGIN NOBYPASSRLS;
                END IF;
            END $$;
            """
        )
        conn.execute("GRANT USAGE ON SCHEMA app TO studybuddy_rls_test")
        conn.execute("GRANT SELECT ON app.material_trechos TO studybuddy_rls_test")
        with conn.transaction():
            conn.execute("SET LOCAL ROLE studybuddy_rls_test")
            conn.execute("SELECT set_config('app.estudante_id', 'est-alice', true)")
            # Consulta SEM cláusula WHERE: o RLS sozinho deve filtrar apenas 'est-alice'
            visiveis = {
                row[0] for row in conn.execute("SELECT estudante_id FROM app.material_trechos").fetchall()
            }
            assert visiveis == {"est-alice"}

        # 3) Remover penúltimo material mantém trechos; remover último dispara trigger + ON DELETE CASCADE
        repo.desvincular_material("est-alice", "mat-a1")
        assert repo.contar_trechos("est-alice") == 2
        repo.desvincular_material("est-alice", "mat-a2")
        assert repo.contar_trechos("est-alice") == 0
        assert repo.listar_documentos("est-alice") == []
        assert repo.contar_trechos("est-bruno") == 1

        # 4) Exclusão da conta/estudante apaga em cascata
        assert repo.excluir_estudante("est-bruno") is True
        assert repo.contar_trechos("est-bruno") == 0


def test_falha_ao_indexar_nao_grava_nada_e_a_nova_tentativa_ainda_tem_o_pdf(tmp_path: Path):
    from app.modules.multimodal import service as mm_service
    from app.modules.multimodal.schemas import ConfirmarExtracaoIn

    repo_estudante = RepositorioEstudante(tmp_path / "estudantes.db")
    cache = CachePaginasPendentes()
    paginas = tuple(PaginaPDFExtraida(numero=n, texto=f"Conteudo da pagina {n}.") for n in (1, 2, 3))
    cache.guardar("est-ana", mm_service.PaginasPendentes(
        documento_id="doc-1", nome_arquivo="apostila.pdf", sha256="a" * 64, paginas=paginas))
    dados = ConfirmarExtracaoIn.model_validate({
        "documento": {"id": "doc-1", "estudante_id": "est-ana", "tipo": "pdf", "nome_arquivo": "apostila.pdf",
                      "hash": "a" * 64, "paginas": 3},
        "materiais": [{"id": "mat-1", "disciplina": "Calculo", "titulo": "Derivadas", "carga": "alta",
                       "horas_estimadas": 3, "dificuldade": 4, "prazo": None}],
        "janelas": [],
    })

    class VetorialForaDoAr:
        def indexar_paginas(self, *_a, **_k):
            raise RuntimeError("Ollama fora do ar")

    with pytest.raises(RuntimeError, match="Ollama"):
        mm_service.confirmar_extracao(dados, estudante_id="est-ana", repo_estudante=repo_estudante,
                                      repo_vetorial=VetorialForaDoAr(), cache_paginas=cache)
    assert repo_estudante.listar_materiais("est-ana") == []  # nada gravado pela metade
    assert cache.ler("est-ana", "doc-1") is not None  # o PDF continua no cache

    indexadas: list[int] = []

    class VetorialOk:
        def indexar_paginas(self, _estudante, paginas_idx, **_k):
            indexadas.extend(p.numero for p in paginas_idx)
            return SimpleNamespace(colecao="app.material_trechos", trechos_indexados=len(paginas_idx))

    mm_service.confirmar_extracao(dados, estudante_id="est-ana", repo_estudante=repo_estudante,
                                  repo_vetorial=VetorialOk(), cache_paginas=cache)
    assert indexadas[:3] == [1, 2, 3]  # as páginas do PDF, não só o resumo
    assert [m.id for m in repo_estudante.listar_materiais("est-ana")] == ["mat-1"]
    assert cache.ler("est-ana", "doc-1") is None  # sai do cache só depois do sucesso


def test_material_que_muda_de_documento_nao_deixa_trechos_orfaos():
    conn_pg = ConexaoMateriaisPgFake()
    repo = RepositorioMateriaisPgvector(conexao=conn_pg, embedding_function=_EmbeddingsSemanticosFake())

    repo.indexar_paginas("est-ana", [PaginaPDFExtraida(numero=1, texto="Apostila antiga de calculo.")],
                         documento_id="doc-a", nome_arquivo="a.pdf", material_ids=["m1"])
    repo.indexar_paginas("est-ana", [PaginaPDFExtraida(numero=1, texto="Apostila nova de calculo.")],
                         documento_id="doc-b", nome_arquivo="b.pdf", material_ids=["m1"])
    assert repo.listar_documentos("est-ana") == ["doc-b"]  # doc-a ficou sem material e saiu com os trechos

    # Reindexar o mesmo documento com o mesmo material não apaga o próprio documento
    repo.indexar_paginas("est-ana", [PaginaPDFExtraida(numero=1, texto="Apostila nova revisada.")],
                         documento_id="doc-b", nome_arquivo="b.pdf", material_ids=["m1"])
    assert repo.listar_documentos("est-ana") == ["doc-b"] and repo.contar_trechos("est-ana") > 0


def test_documento_sem_material_pode_ser_listado_e_apagado_pela_rota(monkeypatch: pytest.MonkeyPatch):
    conn_pg = ConexaoMateriaisPgFake()
    repo_pg = RepositorioMateriaisPgvector(conexao=conn_pg, embedding_function=_EmbeddingsSemanticosFake())
    repo_pg.indexar_paginas("est-ana", [PaginaPDFExtraida(numero=1, texto="Calendario da faculdade.")],
                            documento_id="doc-sem-material", nome_arquivo="calendario.pdf")
    repo_pg.indexar_paginas("est-bia", [PaginaPDFExtraida(numero=1, texto="Material da Bia.")],
                            documento_id="doc-bia", nome_arquivo="bia.pdf")
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    app.dependency_overrides[fluxo_router.get_repositorio_vetorial] = lambda: repo_pg
    try:
        client = TestClient(app)
        h_ana = {"X-Estudante-Id": "est-ana"}
        assert client.get("/multimodal/documentos", headers=h_ana).json() == ["doc-sem-material"]
        # Documento de outra estudante: 404, e nada é apagado
        assert client.delete("/multimodal/documentos/doc-bia", headers=h_ana).status_code == 404
        assert client.delete("/multimodal/documentos/doc-sem-material", headers=h_ana).status_code == 204
        assert repo_pg.contar_trechos("est-ana") == 0 and repo_pg.contar_trechos("est-bia") == 1
    finally:
        app.dependency_overrides.clear()
