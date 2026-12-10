"""Testes com TestClient para as rotas de perfil/onboarding, check-in e CRUD de materiais (`/fluxo/*`)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.agentes.contratos import ContextoEstudante, Material
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.dependencias import get_repositorio_estudante


@pytest.fixture
def cliente():
    repo = RepositorioEstudanteMemoria()
    app.dependency_overrides[get_repositorio_estudante] = lambda: repo
    try:
        yield TestClient(app), repo
    finally:
        app.dependency_overrides.pop(get_repositorio_estudante, None)


# ---------------------------------------------------------------- Perfil e Onboarding
def test_onboarding_cria_perfil_e_devolve_contexto_estudante_valido(cliente):
    client, repo = cliente
    payload_front = {
        "cronotipo": "vespertino",
        "sono": {"inicio": "23:30", "fim": "07:30"},
        "refeicoes": {"cafe": "08:00", "almoco": "12:30", "jantar": "20:00"},
        "agendaConectada": True,
    }
    resp = client.post("/fluxo/contexto", json=payload_front)
    assert resp.status_code == 200

    ctx = ContextoEstudante.model_validate(resp.json())
    assert ctx.cronotipo == "vespertino"
    assert len(ctx.sono) > 0
    assert len(ctx.refeicoes) > 0
    assert len(ctx.picos) > 0
    assert len(ctx.livres) > 0

    perfil_salvo = repo.obter_perfil("estudante_padrao")
    assert perfil_salvo is not None
    assert perfil_salvo.cronotipo == "vespertino"
    assert perfil_salvo.sono.inicio.strftime("%H:%M") == "23:30"
    assert perfil_salvo.refeicoes.almoco.strftime("%H:%M") == "12:30"
    assert perfil_salvo.agenda_conectada is True


def test_onboarding_recusa_sono_com_inicio_igual_ao_fim(cliente):
    client, _ = cliente
    resp = client.post(
        "/fluxo/contexto",
        json={
            "cronotipo": "matutino",
            "sono": {"inicio": "22:00", "fim": "22:00"},
            "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
            "agendaConectada": False,
        },
    )
    assert resp.status_code == 422


def test_perfil_get_404_e_put_cria_e_atualiza(cliente):
    client, _ = cliente
    assert client.get("/fluxo/perfil").status_code == 404

    resp_put = client.put(
        "/fluxo/perfil",
        json={
            "nome": "Luisa",
            "cronotipo": "noturno",
            "sono": {"inicio": "01:00", "fim": "09:00"},
            "refeicoes": {"cafe": "09:30", "almoco": "13:00", "jantar": "20:30", "incluir_cafe": True},
            "expediente_inicio": "09:00",
            "expediente_fim": "18:00",
            "agendaConectada": True,
        },
    )
    assert resp_put.status_code == 200
    assert resp_put.json()["nome"] == "Luisa"
    assert resp_put.json()["cronotipo"] == "noturno"

    resp_get = client.get("/fluxo/perfil")
    assert resp_get.status_code == 200
    assert resp_get.json()["nome"] == "Luisa"
    assert resp_get.json()["sono"] == {"inicio": "01:00:00", "fim": "09:00:00"}
    assert resp_get.json()["refeicoes"]["incluir_cafe"] is True


# ---------------------------------------------------------------- Check-in
def test_checkin_com_contrato_e_escalas_de_humor_e_energia(cliente):
    client, _ = cliente
    assert client.get("/fluxo/checkin/ultimo").status_code == 404

    resp = client.post(
        "/fluxo/checkin",
        json={
            "energia": 4,
            "horas_sono": 7.5,
            "estresse": 2,
            "humor": 4,
            "qualidade_sono": 4,
            "fadiga": 2,
            "data_referencia": "2026-12-05",
        },
    )
    assert resp.status_code == 200
    corpo = resp.json()
    assert corpo["energia"] == 4
    assert corpo["horas_sono"] == 7.5
    assert corpo["estresse"] == 2
    assert corpo["humor"] == 4
    assert corpo["qualidade_sono"] == 4
    assert corpo["fadiga"] == 2
    assert 0.0 <= corpo["indice_capacidade"] <= 1.0

    ultimo = client.get("/fluxo/checkin/ultimo")
    assert ultimo.status_code == 200
    assert ultimo.json()["humor"] == 4
    assert ultimo.json()["checkin"]["energia"] == 4


def test_checkin_deriva_energia_da_fadiga_e_lista_historico(cliente):
    client, _ = cliente
    r1 = client.post(
        "/fluxo/checkin",
        json={"humor": 2, "estresse": 5, "sono": 2, "fadiga": 5, "horas_sono": 4.5, "data_referencia": "2026-12-04"},
    )
    assert r1.status_code == 200
    assert r1.json()["energia"] == 1  # 6 - fadiga(5)
    assert r1.json()["indice_capacidade"] < 0.4

    r2 = client.post(
        "/fluxo/checkin",
        json={"energia": 5, "horas_sono": 8.0, "estresse": 1, "humor": 5, "data_referencia": "2026-12-05"},
    )
    assert r2.status_code == 200
    assert r2.json()["indice_capacidade"] == 0.9

    hist = client.get("/fluxo/checkins")
    assert hist.status_code == 200
    itens = hist.json()
    assert len(itens) == 2
    assert itens[0]["data_referencia"] == "2026-12-05"
    assert itens[1]["data_referencia"] == "2026-12-04"


def test_checkin_invalido_retorna_422(cliente):
    client, _ = cliente
    # Sem energia e sem fadiga
    assert client.post("/fluxo/checkin", json={"horas_sono": 7, "estresse": 2}).status_code == 422
    # Humor fora de 1..5
    assert client.post("/fluxo/checkin", json={"energia": 3, "horas_sono": 7, "estresse": 2, "humor": 9}).status_code == 422


# ---------------------------------------------------------------- CRUD de Materiais
def test_materiais_lote_e_crud_completo(cliente):
    client, _ = cliente
    assert client.get("/fluxo/materiais").json() == []

    # 1) POST /fluxo/materiais (lote da tela /materiais)
    lote = [
        {
            "id": "m-calc",
            "disciplina": "Cálculo II",
            "titulo": "Integrais múltiplas",
            "carga": "alta",
            "horas_estimadas": 5.0,
            "dificuldade": 4,
            "prazo": "2026-12-12",
        },
        {
            "id": "m-etica",
            "disciplina": "Ética",
            "titulo": "Leitura dirigida",
            "carga": "baixa",
            "horas_estimadas": 1.5,
            "dificuldade": 2,
            "prazo": None,
        },
    ]
    r_lote = client.post("/fluxo/materiais", json={"materiais": lote})
    assert r_lote.status_code == 200
    assert [m["id"] for m in r_lote.json()] == ["m-calc", "m-etica"]

    # 2) POST /fluxo/materiais/itens (criação individual com id automático + conflito 409)
    r_novo = client.post(
        "/fluxo/materiais/itens",
        json={
            "disciplina": "Redes",
            "titulo": "Camada de transporte",
            "carga": "alta",
            "horas_estimadas": 3.0,
            "dificuldade": 3,
            "prazo": "2026-12-15",
        },
    )
    assert r_novo.status_code == 201
    mat_novo = Material.model_validate(r_novo.json())
    assert mat_novo.id.startswith("mat-")

    r_dup = client.post(
        "/fluxo/materiais/itens",
        json={
            "id": "m-calc",
            "disciplina": "Cálculo II",
            "titulo": "Duplicado",
            "carga": "alta",
            "horas_estimadas": 2.0,
            "dificuldade": 3,
        },
    )
    assert r_dup.status_code == 409

    # 3) PUT /fluxo/materiais/{id} (atualiza mantendo ordem + 404 para inexistente)
    r_put = client.put(
        "/fluxo/materiais/m-calc",
        json={
            "disciplina": "Cálculo II",
            "titulo": "Integrais triplas e séries",
            "carga": "alta",
            "horas_estimadas": 6.5,
            "dificuldade": 5,
            "prazo": "2026-12-10",
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["titulo"] == "Integrais triplas e séries"
    assert r_put.json()["dificuldade"] == 5

    assert (
        client.put(
            "/fluxo/materiais/inexistente",
            json={
                "disciplina": "X",
                "titulo": "Y",
                "carga": "baixa",
                "horas_estimadas": 1.0,
                "dificuldade": 1,
            },
        ).status_code
        == 404
    )

    # 4) GET confirma persistência e ordem
    lista = client.get("/fluxo/materiais").json()
    assert [m["id"] for m in lista] == ["m-calc", "m-etica", mat_novo.id]

    # 5) DELETE remove + 404 na segunda tentativa
    assert client.delete("/fluxo/materiais/m-etica").status_code == 204
    assert client.delete("/fluxo/materiais/m-etica").status_code == 404
    assert [m["id"] for m in client.get("/fluxo/materiais").json()] == ["m-calc", mat_novo.id]


# ---------------------------------------------------------------- Fluxo E2E e Isolamento
def test_fluxo_onboarding_checkin_materiais_e_isolamento_por_estudante(cliente):
    client, _ = cliente
    h_ana = {"X-Estudante-Id": "ana"}
    h_bruno = {"X-Estudante-Id": "bruno"}

    # Ana faz onboarding, check-in e salva materiais
    assert (
        client.post(
            "/fluxo/contexto",
            headers=h_ana,
            json={
                "cronotipo": "matutino",
                "sono": {"inicio": "22:00", "fim": "06:00"},
                "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
                "agendaConectada": False,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/fluxo/checkin",
            headers=h_ana,
            json={"energia": 5, "horas_sono": 8, "estresse": 1, "humor": 5},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/fluxo/materiais",
            headers=h_ana,
            json={
                "materiais": [
                    {
                        "id": "ana-1",
                        "disciplina": "Banco de Dados",
                        "titulo": "Normalização",
                        "carga": "alta",
                        "horas_estimadas": 4.0,
                        "dificuldade": 4,
                        "prazo": "2026-12-18",
                    }
                ]
            },
        ).status_code
        == 200
    )

    # Bruno não vê dados da Ana
    assert client.get("/fluxo/perfil", headers=h_bruno).status_code == 404
    assert client.get("/fluxo/materiais", headers=h_bruno).json() == []

    # Reabrir onboarding da Ana já traz o check-in e os materiais persistidos no ContextoEstudante
    re_ctx = client.post(
        "/fluxo/contexto",
        headers=h_ana,
        json={
            "cronotipo": "matutino",
            "sono": {"inicio": "22:00", "fim": "06:00"},
            "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
            "agendaConectada": False,
        },
    )
    assert re_ctx.status_code == 200
    ctx_dados = re_ctx.json()
    assert ctx_dados["estudante_id"] == "ana"
    assert ctx_dados["checkin"]["energia"] == 5
    assert [m["id"] for m in ctx_dados["materiais"]] == ["ana-1"]


def test_modulo_fluxo_nao_acessa_sql_direto():
    pasta_fluxo = Path(__file__).resolve().parents[1] / "app" / "modules" / "fluxo"
    for arq in pasta_fluxo.glob("*.py"):
        conteudo = arq.read_text(encoding="utf-8")
        assert "sqlite3" not in conteudo
        assert "SELECT " not in conteudo.upper()
        assert "INSERT INTO" not in conteudo.upper()
