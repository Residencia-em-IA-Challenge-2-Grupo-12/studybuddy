"""Testes de materiais do estudante no PostgreSQL + pgvector (`app.material_trechos` — [18.3]).

Cobre:
- DDL (`app.documentos`, `app.documento_materiais`, `app.material_trechos`, HNSW, `ON DELETE CASCADE`, trigger e RLS);
- Isolamento entre estudantes (filtro SQL + contexto `app.estudante_id` para RLS);
- Citação `[Fonte: arquivo.pdf, p. N]` no fluxo `responder_sobre_material`;
- Exclusão transacional em cascata ao remover material, documento ou conta;
- Teste de integração real contra `pgvector/pgvector:pg17` (CI) validando RLS com role sem `BYPASSRLS`.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path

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


class _ResultadoPgFake:
    def __init__(self, linhas: list[tuple] | None = None, rowcount: int = 0):
        self._linhas = list(linhas or [])
        self.rowcount = rowcount

    def fetchone(self):
        return self._linhas[0] if self._linhas else None

    def fetchall(self):
        return list(self._linhas)


class ConexaoMateriaisPgFake:
    """Simula `app.documentos`, `app.documento_materiais`, `app.material_trechos`, trigger, CASCADE e RLS."""

    def __init__(self):
        self.documentos: dict[tuple[str, str], dict] = {}
        self.vinculos: dict[tuple[str, str], str] = {}  # (estudante_id, material_id) -> documento_id
        self.trechos: dict[tuple[str, str, int, int], dict] = {}
        self.rls_atual: str | None = None
        self.rls_historico: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    @contextmanager
    def transaction(self):
        try:
            yield
        finally:
            self.rls_atual = None

    def _exigir_rls(self, estudante_id: str) -> None:
        assert self.rls_atual == estudante_id, f"RLS não configurado para {estudante_id!r} (atual={self.rls_atual!r})"

    def _apagar_documento_cascata(self, estudante_id: str, documento_id: str) -> int:
        chave = (estudante_id, documento_id)
        if chave not in self.documentos:
            return 0
        del self.documentos[chave]
        for k in [k for k in self.trechos if k[0] == estudante_id and k[1] == documento_id]:
            del self.trechos[k]
        for k in [k for k, d in self.vinculos.items() if k[0] == estudante_id and d == documento_id]:
            del self.vinculos[k]
        return 1

    def _disparar_trigger_orfaos(self, estudante_id: str, docs_afetados: set[str]) -> None:
        for doc_id in docs_afetados:
            ainda_tem = any(
                est == estudante_id and d == doc_id for (est, _), d in self.vinculos.items()
            )
            if not ainda_tem:
                self._apagar_documento_cascata(estudante_id, doc_id)

    def execute(self, sql: str, params=None):
        norm = " ".join(sql.split())
        if "set_config('app.estudante_id'" in norm:
            self.rls_atual = params[0]
            self.rls_historico.append(params[0])
            return _ResultadoPgFake([(params[0],)])

        if norm.startswith("INSERT INTO app.documentos"):
            est, doc_id, arq, sha = params
            self._exigir_rls(est)
            self.documentos[(est, doc_id)] = {"arquivo": arq, "sha256": sha}
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("DELETE FROM app.material_trechos"):
            est, doc_id = params
            self._exigir_rls(est)
            chaves = [k for k in self.trechos if k[0] == est and k[1] == doc_id]
            for k in chaves:
                del self.trechos[k]
            return _ResultadoPgFake(rowcount=len(chaves))

        if norm.startswith("INSERT INTO app.material_trechos"):
            est, doc_id, pag, cid, arq, texto, vec_lit = params
            self._exigir_rls(est)
            assert (est, doc_id) in self.documentos  # integridade referencial FK
            self.trechos[(est, doc_id, int(pag), int(cid))] = {
                "estudante_id": est, "documento_id": doc_id, "pagina": int(pag),
                "chunk_id": int(cid), "arquivo": arq, "texto": texto,
                "embedding": json.loads(vec_lit),
            }
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("INSERT INTO app.documento_materiais"):
            est, mid, doc_id = params
            self._exigir_rls(est)
            assert (est, doc_id) in self.documentos
            self.vinculos[(est, mid)] = doc_id
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("DELETE FROM app.documento_materiais"):
            est = params[0]
            self._exigir_rls(est)
            if "AND material_id = %s" in norm:
                mid = params[1]
                doc = self.vinculos.pop((est, mid), None)
                if doc is not None:
                    self._disparar_trigger_orfaos(est, {doc})
                    return _ResultadoPgFake(rowcount=1)
                return _ResultadoPgFake(rowcount=0)
            if "AND NOT (material_id = ANY(%s))" in norm:
                manter = set(params[1])
                remover = [k for k in self.vinculos if k[0] == est and k[1] not in manter]
            else:
                remover = [k for k in self.vinculos if k[0] == est]
            docs = {self.vinculos.pop(k) for k in remover}
            self._disparar_trigger_orfaos(est, docs)
            return _ResultadoPgFake(rowcount=len(remover))

        if norm.startswith("DELETE FROM app.documentos"):
            est = params[0]
            self._exigir_rls(est)
            if "AND documento_id = %s" in norm:
                apagados = self._apagar_documento_cascata(est, params[1])
            else:
                docs = [d for (e, d) in list(self.documentos) if e == est]
                apagados = sum(self._apagar_documento_cascata(est, d) for d in docs)
            return _ResultadoPgFake(rowcount=apagados)

        if norm.startswith("SELECT count(*) FROM app.material_trechos"):
            est = params[0]
            self._exigir_rls(est)
            if "AND documento_id = %s" in norm:
                doc_id = params[1]
                total = sum(1 for k in self.trechos if k[0] == est and k[1] == doc_id)
            else:
                total = sum(1 for k in self.trechos if k[0] == est)
            return _ResultadoPgFake([(total,)])

        if norm.startswith("SELECT documento_id FROM app.documentos"):
            est = params[0]
            self._exigir_rls(est)
            docs = sorted(d for (e, d) in self.documentos if e == est)
            return _ResultadoPgFake([(d,) for d in docs])

        if "power(embedding <-> %s::vector, 2)" in norm:
            q_vec = json.loads(params[0])
            est = params[1]
            k = int(params[3])
            self._exigir_rls(est)
            linhas = []
            for item in self.trechos.values():
                if item["estudante_id"] != est:
                    continue
                d_euclid = math.sqrt(sum((a - b) ** 2 for a, b in zip(q_vec, item["embedding"])))
                linhas.append((
                    item["documento_id"], item["pagina"], item["chunk_id"],
                    item["arquivo"], item["texto"], d_euclid ** 2,
                ))
            linhas.sort(key=lambda r: r[-1])
            return _ResultadoPgFake(linhas[:k])

        return _ResultadoPgFake()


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
    monkeypatch.setattr(settings, "rag_backend", "auto")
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
