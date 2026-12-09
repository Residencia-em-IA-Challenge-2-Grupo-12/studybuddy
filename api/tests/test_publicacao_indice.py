"""Testes ponta a ponta de publicação versionada no pgvector, rollback atômico e citação do novo artigo_id na API."""

import sys
from pathlib import Path

from fakes_pg import ConexaoRagPgFake
from fastapi.testclient import TestClient
from langchain_core.documents import Document

RAIZ_REPO = Path(__file__).resolve().parents[2]
if str(RAIZ_REPO) not in sys.path:
    sys.path.insert(0, str(RAIZ_REPO))

from app.core.config import settings
from app.main import app
from app.modules.rag import classico, repository, verificador
from ingestao import rag_pg

SHA_V1 = "1111111111112222222222223333333333334444444444445555555555556666"
SHA_V2 = "e5bf26a01a4f5418dbea141ea80803a342490adb0bf24812cbb802ee766a71f9"


def _chunk(versao: str, sha: str, texto: str, secao: str = "1. Introduction", pagina: int = 2) -> dict:
    return {
        "chunk_id": f"{versao}:{sha}:0001",
        "versao_publicacao": versao,
        "content_sha256": sha,
        "artigo_id": f"artigo_{sha[:12]}",
        "secao_id": f"{sha}:p{pagina}:s1",
        "secao": secao,
        "pagina": pagina,
        "ordem_chunk": 1,
        "texto": texto,
        "licenca": "cc-by",
        "tema": "sono",
        "titulo": f"Estudo {versao}",
        "ano": 2025,
        "doi": "10.1000/teste",
        "url": "https://revista.org/artigo.pdf",
        "autores": "Ana Souza; Bruno Lima",
        "revista": "Revista de Sono",
        "versao_chunker": "sentence-section-v2",
        "embedding": [0.1, 0.2, 0.3, 0.4],
    }


def test_verificador_aceita_novo_artigo_id_da_camada_ouro():
    artigo_id = f"artigo_{SHA_V2[:12]}"
    trechos = [
        Document(
            page_content="Dormir 7 a 9 horas consolida a memória declarativa.",
            metadata={"source": artigo_id, "artigo_id": artigo_id, "doc_id": SHA_V2, "pagina": 2},
        )
    ]
    resposta = f"O sono adequado consolida a memória declarativa [Fonte: {artigo_id}]."
    texto_final, verif = verificador.verificar(resposta, trechos)

    assert verif.citadas == [artigo_id]
    assert verif.fora_do_contexto == []
    assert verif.sem_citacao is False
    assert f"[Fonte: {artigo_id}]" in texto_final


def test_verificador_remove_novo_artigo_id_inventado():
    artigo_recebido = f"artigo_{SHA_V2[:12]}"
    artigo_inventado = "artigo_deadbeefcafe"
    trechos = [Document(page_content="Texto real.", metadata={"source": artigo_recebido})]
    resposta = f"Segundo [Fonte: {artigo_inventado}], isso ajuda."
    texto_final, verif = verificador.verificar(resposta, trechos)

    assert artigo_inventado in verif.fora_do_contexto
    assert artigo_inventado not in texto_final
    assert verif.sem_citacao is True
    assert artigo_recebido in texto_final


def test_publicar_nova_versao_e_rollback_no_pgvector_sem_reiniciar_dados(monkeypatch):
    fake = ConexaoRagPgFake()
    monkeypatch.setattr(settings, "porteiro_tau", "")
    monkeypatch.setattr(repository, "_conectar_pg", lambda _url=None: fake)
    repository.limpar_cache_vectorstore()

    # 1) Publica v1 no pgvector
    c1 = _chunk("v1", SHA_V1, "Versão 1 sobre sono.")
    rag_pg.copiar_chunks_pg(fake, "v1", [c1], [c1["embedding"]])
    rag_pg.ativar_publicacao_pg(
        fake,
        versao="v1",
        colecao="artigos_v1",
        manifesto={"embedding_model": "bge-m3", "chunk_size": 1000, "tau": 1.026, "total_docs_publicados": 1},
        total_chunks_gravados=1,
    )
    assert repository.colecao_ativa() == "artigos_v1"

    # 2) Publica v2 SEM tocar nos chunks de v1
    c2 = _chunk("v2", SHA_V2, "Versão 2 com chunking por sentença sobre sono e memória.")
    rag_pg.copiar_chunks_pg(fake, "v2", [c2], [c2["embedding"]])
    rag_pg.ativar_publicacao_pg(
        fake,
        versao="v2",
        colecao="artigos_v2",
        manifesto={"embedding_model": "bge-m3", "chunk_size": 1400, "tau": 1.026, "total_docs_publicados": 1},
        total_chunks_gravados=1,
    )

    # API enxerga artigos_v2 imediatamente sem reiniciar servidor nem dados
    info_v2 = TestClient(app).get("/assistente/info").json()
    assert info_v2["colecao"] == "artigos_v2"
    assert info_v2["versao_indice"] == "v2"
    assert info_v2["porteiro_tau"] == 1.026

    # Ambas as versões coexistem intactas em rag.chunks
    assert sum(1 for (v, _) in fake.chunks if v == "v1") == 1
    assert sum(1 for (v, _) in fake.chunks if v == "v2") == 1

    # 3) Rollback volta para artigos_v1 sem perder artigos_v2
    rag_pg.rollback_pg(fake)
    info_rb = TestClient(app).get("/assistente/info").json()
    assert info_rb["colecao"] == "artigos_v1"
    assert info_rb["versao_indice"] == "v1"
    assert sum(1 for (v, _) in fake.chunks if v == "v1") == 1
    assert sum(1 for (v, _) in fake.chunks if v == "v2") == 1


def test_api_responde_com_versao_nova_citando_novo_artigo_id(monkeypatch):
    fake = ConexaoRagPgFake()
    monkeypatch.setattr(settings, "porteiro_tau", "")
    monkeypatch.setattr(repository, "_conectar_pg", lambda _url=None: fake)
    repository.limpar_cache_vectorstore()

    c2 = _chunk("v2", SHA_V2, "A consolidação da memória depende de 7 a 9 horas de sono por noite.")
    artigo_id = c2["artigo_id"]
    rag_pg.copiar_chunks_pg(fake, "v2", [c2], [c2["embedding"]])
    rag_pg.ativar_publicacao_pg(
        fake,
        versao="v2",
        colecao="artigos_v2",
        manifesto={"embedding_model": "bge-m3", "chunk_size": 1400, "tau": 1.026, "total_docs_publicados": 1},
        total_chunks_gravados=1,
    )

    # Busca real pelo repository pgvector sobre a conexão fake + geração citando o novo artigo_id
    monkeypatch.setattr(repository, "_embutir_consulta", lambda _q, _m: [0.1, 0.2, 0.3, 0.4])
    monkeypatch.setattr(
        classico,
        "gerar",
        lambda system, user: f"Dormir de 7 a 9 horas favorece a consolidação da memória [Fonte: {artigo_id}].",
    )

    resp = TestClient(app).post("/assistente/perguntar", json={"pergunta": "Como o sono ajuda na memória?"})
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["barrada_pelo_porteiro"] is False
    assert artigo_id in corpo["fontes"]
    assert f"[Fonte: {artigo_id}]" in corpo["resposta"]
    assert corpo["verificacao"]["citadas"] == [artigo_id]
    assert corpo["verificacao"]["sem_citacao"] is False
    assert corpo["referencias"] == [{
        "fonte": artigo_id, "titulo": "Estudo v2", "autores": "Ana Souza; Bruno Lima", "ano": 2025,
        "revista": "Revista de Sono", "doi": "10.1000/teste", "url": "https://revista.org/artigo.pdf",
        "licenca": "cc-by",
    }]
