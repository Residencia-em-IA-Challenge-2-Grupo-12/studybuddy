"""Testes da integração do assistente com os materiais do estudante (RF03, RNF04).

Critérios de aceite cobertos:
  1. Pergunta sobre o material enviado cita o material e informa `origem_fonte == "material_estudante"`.
  2. Um estudante nunca recebe trecho nem fonte do material de outro estudante.
  3. Pergunta sobre técnica de estudo usa a base científica e informa `origem_fonte == "base_artigos"`.
"""

from __future__ import annotations

import hashlib

import chromadb
import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document

from app.main import app
from app.modules.assistente.router import get_corte_tau_material, get_gerador_material
from app.modules.multimodal.leitor_pdf import PaginaPDFExtraida
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma
from app.modules.multimodal.router import get_repositorio_vetorial
from app.modules.rag import classico, repository


class _EmbeddingsFake:
    """Embedding determinístico local (sem Ollama) com distância pequena para textos próximos."""

    def _vetor(self, texto: str) -> list[float]:
        digest = hashlib.sha256(texto.lower().encode("utf-8")).digest()
        return [b / 255.0 for b in digest[:16]]

    def embed_documents(self, textos: list[str]) -> list[list[float]]:
        return [self._vetor(t) for t in textos]

    def embed_query(self, texto: str) -> list[float]:
        return self._vetor(texto)


@pytest.fixture
def ambiente_assistente():
    chroma_client = chromadb.EphemeralClient()
    repo_vetorial = RepositorioMateriaisChroma(
        client=chroma_client,
        embedding_function=_EmbeddingsFake(),
    )
    contextos_vistos: list[str] = []

    def gerador_fake(contexto: str, pergunta: str) -> str:
        contextos_vistos.append(contexto)
        # Cita o primeiro arquivo encontrado no contexto recuperado
        marcador = "Fonte: "
        if marcador in contexto:
            parte = contexto.split(marcador, 1)[1]
            fonte_pag = parte.split(" |", 1)[0].strip()
            return f"De acordo com o material enviado, o conteúdo previsto está registrado [Fonte: {fonte_pag}]."
        return "Sem trechos disponíveis."

    app.dependency_overrides[get_repositorio_vetorial] = lambda: repo_vetorial
    app.dependency_overrides[get_gerador_material] = lambda: gerador_fake
    app.dependency_overrides[get_corte_tau_material] = lambda: 10.0

    try:
        with TestClient(app) as client:
            yield client, repo_vetorial, contextos_vistos
    finally:
        for dep in (get_repositorio_vetorial, get_gerador_material, get_corte_tau_material):
            app.dependency_overrides.pop(dep, None)
        for col in chroma_client.list_collections():
            chroma_client.delete_collection(col.name)


# ==============================================================================
# 1. Pergunta sobre o material enviado cita o material (agentes e clássico)
# ==============================================================================
@pytest.mark.parametrize("pipeline", ["agentes", "classico"])
def test_pergunta_sobre_material_enviado_cita_material(ambiente_assistente, pipeline: str):
    client, repo_vetorial, _ = ambiente_assistente
    repo_vetorial.indexar_paginas(
        "est-ana",
        [
            PaginaPDFExtraida(
                numero=1,
                texto="Cálculo II — Prova P2 em 03/12/2026: Integrais Múltiplas, Teorema de Green e Séries de Fourier.",
            )
        ],
        documento_id="doc-ementa-calc",
        nome_arquivo="ementa_calculo.pdf",
    )

    resp = client.post(
        "/assistente/perguntar",
        json={"pergunta": "O que cai na prova P2 da minha ementa?", "pipeline": pipeline},
        headers={"X-Estudante-Id": "est-ana"},
    )
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["pipeline"] == pipeline
    assert corpo["origem_fonte"] == "material_estudante"
    assert corpo["barrada_pelo_porteiro"] is False
    assert "ementa_calculo.pdf" in corpo["fontes"]
    assert "[Fonte: ementa_calculo.pdf, p. 1]" in corpo["resposta"]
    assert corpo["verificacao"]["sem_citacao"] is False
    assert any("materiais do estudante" in ev["acao"] for ev in corpo["rastro"])


# ==============================================================================
# 2. Isolamento entre estudantes (RNF04): nunca recebe trecho de outro
# ==============================================================================
def test_estudante_nunca_recebe_trecho_do_material_de_outro(
    ambiente_assistente,
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo_vetorial, contextos_vistos = ambiente_assistente

    repo_vetorial.indexar_paginas(
        "est-ana",
        [
            PaginaPDFExtraida(
                numero=1,
                texto="ALGORITMO_SECRETO_ANA_42: Prova P2 de Cálculo II aborda Equações Diferenciais.",
            )
        ],
        documento_id="doc-ana",
        nome_arquivo="segredo_ana.pdf",
    )
    repo_vetorial.indexar_paginas(
        "est-bruno",
        [
            PaginaPDFExtraida(
                numero=1,
                texto="Redes de Computadores — Prova P2 cobre TCP/IP, roteamento BGP e DNS.",
            )
        ],
        documento_id="doc-bruno",
        nome_arquivo="apostila_bruno.pdf",
    )

    # Estudante Bruno pergunta sobre prova P2: só recebe trechos de apostila_bruno.pdf
    resp_bruno = client.post(
        "/assistente/perguntar",
        json={"pergunta": "O que cai na prova P2 da minha ementa?", "pipeline": "agentes"},
        headers={"X-Estudante-Id": "est-bruno"},
    )
    assert resp_bruno.status_code == 200
    dados_bruno = resp_bruno.json()
    assert dados_bruno["origem_fonte"] == "material_estudante"
    assert dados_bruno["fontes"] == ["apostila_bruno.pdf"]
    assert "segredo_ana.pdf" not in dados_bruno["resposta"]
    assert "ALGORITMO_SECRETO_ANA_42" not in dados_bruno["resposta"]
    assert all("ALGORITMO_SECRETO_ANA_42" not in ctx for ctx in contextos_vistos)
    assert all("segredo_ana.pdf" not in ctx for ctx in contextos_vistos)

    # Estudante Carla (sem nenhum material) nunca acessa a coleção da Ana nem do Bruno
    monkeypatch.setattr(
        repository,
        "buscar",
        lambda consulta, k=None: [
            (
                Document(
                    page_content="A prática distribuída melhora a retenção em longo prazo.",
                    metadata={"source": "artigo_01_espacamento.txt"},
                ),
                0.35,
            )
        ],
    )
    monkeypatch.setattr(repository, "corte_porteiro", lambda: 1.2)
    monkeypatch.setattr(
        classico,
        "gerar",
        lambda system, user: "Use revisão espaçada para consolidar a matéria [Fonte: artigo_01].",
    )

    resp_carla = client.post(
        "/assistente/perguntar",
        json={"pergunta": "O que cai na prova P2 da minha ementa?", "pipeline": "classico"},
        headers={"X-Estudante-Id": "est-carla"},
    )
    assert resp_carla.status_code == 200
    dados_carla = resp_carla.json()
    assert dados_carla["origem_fonte"] == "base_artigos"
    assert "segredo_ana.pdf" not in dados_carla["fontes"]
    assert "apostila_bruno.pdf" not in dados_carla["fontes"]
    assert "ALGORITMO_SECRETO_ANA_42" not in dados_carla["resposta"]


# ==============================================================================
# 3. Pergunta sobre técnica de estudo usa a base de artigos (`base_artigos`)
# ==============================================================================
def test_pergunta_sobre_tecnica_usa_base_de_artigos_mesmo_com_material_enviado(
    ambiente_assistente,
    monkeypatch: pytest.MonkeyPatch,
):
    client, repo_vetorial, _ = ambiente_assistente
    repo_vetorial.indexar_paginas(
        "est-ana",
        [PaginaPDFExtraida(numero=1, texto="Ementa de Física I — Cinemática e Dinâmica.")],
        documento_id="doc-fis",
        nome_arquivo="ementa_fisica.pdf",
    )

    monkeypatch.setattr(
        repository,
        "buscar",
        lambda consulta, k=None: [
            (
                Document(
                    page_content="Higiene do sono e blocos Pomodoro reduzem a fadiga cognitiva.",
                    metadata={"source": "artigo_02_sono_pomodoro.txt"},
                ),
                0.31,
            )
        ],
    )
    monkeypatch.setattr(repository, "corte_porteiro", lambda: 1.2)
    monkeypatch.setattr(
        classico,
        "gerar",
        lambda system, user: "Intercale blocos Pomodoro com pausas curtas e proteja o sono [Fonte: artigo_02].",
    )

    resp = client.post(
        "/assistente/perguntar",
        json={
            "pergunta": "Como usar a técnica Pomodoro e higiene do sono para estudar melhor?",
            "pipeline": "classico",
        },
        headers={"X-Estudante-Id": "est-ana"},
    )
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["origem_fonte"] == "base_artigos"
    assert corpo["fontes"] == ["artigo_02_sono_pomodoro.txt"]
    assert "ementa_fisica.pdf" not in corpo["fontes"]
