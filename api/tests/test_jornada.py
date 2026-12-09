"""Jornada inteira pela API ([8.12]), com a sessão obrigatória e sem Ollama.

cadastro -> onboarding -> check-in -> materiais -> compromisso -> upload (extrair e confirmar) -> plano pelo
Maestro -> confirmar -> pergunta ao assistente sobre o material enviado -> recálculo -> exclusão da conta.

O que é LLM vira fake: o extrator multimodal (`ExtratorFake`), os embeddings, o gerador do assistente e o
Communication. Guardrails (regras), Research, Analysis e Validation são os reais.
"""

from __future__ import annotations

import hashlib
from datetime import date

import chromadb
import pytest
from fakes import CommunicationFake
from fastapi.testclient import TestClient
from test_multimodal_rotas import _pdf_com_n_paginas

from app.core.config import settings
from app.main import app
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.maestro import GuardrailsReal, Maestro
from app.modules.agentes.research.banco import RepositorioEstudante
from app.modules.agentes.validation import AgenteValidation
from app.modules.assistente.router import get_corte_tau_material, get_gerador_material
from app.modules.conta.repositorio import RepositorioContas
from app.modules.conta.sessao import get_repositorio_contas
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.fluxo.router import get_maestro, get_repositorio
from app.modules.multimodal import ExtratorFake, RepositorioMateriaisChroma
from app.modules.multimodal.router import (
    get_cache_paginas,
    get_extrator_documentos,
    get_repositorio_vetorial,
)
from app.modules.multimodal.service import CachePaginasPendentes

SEMANA = date(2026, 11, 30)


class _Embeddings:
    def _v(self, texto):
        return [b / 255.0 for b in hashlib.sha256(texto.lower().encode()).digest()[:16]]

    def embed_documents(self, textos):
        return [self._v(t) for t in textos]

    def embed_query(self, texto):
        return self._v(texto)


def _gerador(contexto: str, pergunta: str) -> str:
    fonte = contexto.split("Fonte: ", 1)[1].split(" |", 1)[0].strip() if "Fonte: " in contexto else "?"
    return f"Segundo o seu material, a prova cobre derivadas parciais [Fonte: {fonte}]."


@pytest.fixture
def jornada(monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "arquivo_pdf_max_paginas", 50)
    chroma = chromadb.EphemeralClient()
    vetorial = RepositorioMateriaisChroma(client=chroma, embedding_function=_Embeddings())
    repo, contas, cache = RepositorioEstudante(":memory:"), RepositorioContas(":memory:"), CachePaginasPendentes()
    maestro = lambda: Maestro(guardrails=GuardrailsReal(usar_llm=False), research=None,  # noqa: E731
                              analysis=AgenteAnalysis(), validation=AgenteValidation(),
                              communication=CommunicationFake(), justificar=False)
    deps = {get_repositorio: lambda: repo, get_repositorio_contas: lambda: contas,
            get_repositorio_vetorial: lambda: vetorial, get_extrator_documentos: lambda: ExtratorFake(fallback_por_tipo=True),
            get_cache_paginas: lambda: cache, get_maestro: maestro, get_gerador_material: lambda: _gerador,
            get_corte_tau_material: lambda: 10.0}
    app.dependency_overrides.update(deps)
    try:
        with TestClient(app) as client:
            yield client, repo, contas
    finally:
        for dep in deps:
            app.dependency_overrides.pop(dep, None)
        for col in chroma.list_collections():
            chroma.delete_collection(col.name)


def test_jornada_completa_do_estudante(jornada):
    client, repo, contas = jornada

    # 1. cadastro com consentimento
    assert client.post("/fluxo/plano").status_code == 401
    r = client.post("/conta/cadastro", json={"email": "ana@exemplo.org", "senha": "senha-bem-longa-1", "nome": "Ana",
                                             "consentimento": True, "termo_versao": TERMO_VERSAO})
    assert r.status_code == 201, r.text
    est = r.json()["estudante_id"]
    h = {"Authorization": f"Bearer {r.json()['token']}"}

    # 2. onboarding, 3. check-in, 4. materiais, 5. compromisso fixo
    r = client.post("/fluxo/contexto", headers=h, json={
        "cronotipo": "matutino", "sono": {"inicio": "23:00", "fim": "07:00"},
        "refeicoes": {"cafe": "07:30", "almoco": "12:00", "jantar": "19:00"}, "semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200 and r.json()["estudante_id"] == est
    assert client.post("/fluxo/checkin", headers=h, json={
        "horas_sono": 7.5, "estresse": 2, "humor": 4, "qualidade_sono": 4, "fadiga": 2}).status_code == 200
    assert client.post("/fluxo/materiais", headers=h, json={"materiais": [
        {"id": "m-calc", "disciplina": "Cálculo", "titulo": "Integrais", "carga": "alta", "horas_estimadas": 3,
         "dificuldade": 4, "prazo": "2026-12-04"}]}).status_code == 200
    assert client.post("/fluxo/compromissos", headers=h, json={
        "titulo": "Estágio", "dias_semana": [0, 2], "inicio": "13:00", "fim": "17:00"}).status_code == 201

    # 6. upload: extrair e confirmar o que o estudante aprovou
    r = client.post("/multimodal/extrair", headers=h,
                    files={"arquivo": ("ementa.pdf", _pdf_com_n_paginas(2, "Derivadas Parciais"), "application/pdf")})
    assert r.status_code == 200, r.text
    ext = r.json()
    campos = ("id", "disciplina", "titulo", "carga", "horas_estimadas", "dificuldade", "prazo")
    r = client.post("/multimodal/confirmar", headers=h, json={
        "documento": ext["documento"], "materiais": [{k: m[k] for k in campos} for m in ext["materiais"]], "janelas": []})
    assert r.status_code == 200, r.text
    assert len(client.get("/fluxo/materiais", headers=h).json()) == 1 + len(ext["materiais"])

    # 7. plano pelo Maestro: respeita o compromisso fixo
    r = client.post("/fluxo/plano", headers=h, json={"semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200, r.text
    plano = r.json()
    assert plano["veredito"]["permitido"] and plano["proposta"]["estudante_id"] == est
    for b in plano["proposta"]["blocos"]:
        if date.fromisoformat(b["dia"]).weekday() in (0, 2):
            assert b["fim"] <= "13:00:00" or b["inicio"] >= "17:00:00", b

    # 8. confirmar (só no produto)
    assert plano["aprovado"], plano["validacao"]
    r = client.post("/fluxo/confirmar", headers=h, json={"proposta": plano["proposta"]})
    assert r.status_code == 200 and r.json()["escrito_no_google_calendar"] is False
    assert client.get("/fluxo/plano/confirmado", headers=h,
                      params={"semana_inicio": SEMANA.isoformat()}).status_code == 200

    # 9. pergunta ao assistente sobre o material enviado
    r = client.post("/assistente/perguntar", headers=h,
                    json={"pergunta": "O que cai na prova da minha ementa?", "pipeline": "classico"})
    assert r.status_code == 200, r.text
    assert r.json()["origem_fonte"] == "material_estudante" and "ementa.pdf" in r.json()["resposta"]

    # 10. recálculo com cansaço extremo: proposta mais leve, nada gravado
    client.post("/fluxo/checkin", headers=h, json={"horas_sono": 4, "estresse": 5, "humor": 2, "qualidade_sono": 1,
                                                  "fadiga": 5})
    r = client.post("/fluxo/plano/recalcular", headers=h, json={"semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200 and r.json()["plano"]["proposta"]["modo"] == "reducao_danos"

    # 11. exclusão da conta: nada do estudante fica para trás
    r = client.request("DELETE", "/conta", headers=h, json={"senha": "senha-bem-longa-1"})
    assert r.status_code == 200, r.text
    assert repo.contar_dados_do_estudante(est) == 0 and not contas.existe(est)
    assert client.get("/fluxo/materiais", headers=h).status_code == 401
