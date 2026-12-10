"""Testes de compromissos fixos recorrentes (CRUD + bloqueio no Analysis) e ordenação de prazos."""

from __future__ import annotations

from datetime import date, time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.agentes.analysis import AgenteAnalysis
from app.modules.agentes.contratos import ContextoEstudante
from app.modules.estudante.modelos import expandir_compromissos_em_janelas, MetaEstudo
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.agentes.research.circadiano import dias_da_semana
from app.modules.agentes.validation import validar
from app.dependencias import get_repositorio_estudante


@pytest.fixture
def cliente():
    repo = RepositorioEstudanteMemoria()
    app.dependency_overrides[get_repositorio_estudante] = lambda: repo
    try:
        yield TestClient(app), repo
    finally:
        app.dependency_overrides.pop(get_repositorio_estudante, None)


# ---------------------------------------------------------------- CRUD de compromissos fixos
def test_crud_compromissos_fixos_e_validacoes(cliente):
    client, _ = cliente
    assert client.get("/fluxo/compromissos").json() == []

    # Criação com dias por nome (normaliza para 0..6 ordenado sem duplicatas)
    r_cria = client.post(
        "/fluxo/compromissos",
        json={
            "id": "comp-trabalho",
            "titulo": "Estágio",
            "dias_semana": ["sex", "seg", "qua", "seg"],
            "inicio": "08:00",
            "fim": "12:00",
        },
    )
    assert r_cria.status_code == 201
    dados = r_cria.json()
    assert dados["id"] == "comp-trabalho"
    assert dados["dias_semana"] == [0, 2, 4]
    assert dados["inicio"] == "08:00:00"
    assert dados["fim"] == "12:00:00"

    # ID duplicado -> 409
    assert (
        client.post(
            "/fluxo/compromissos",
            json={"id": "comp-trabalho", "titulo": "Outro", "dias_semana": [1], "inicio": "10:00", "fim": "11:00"},
        ).status_code
        == 409
    )

    # Horário inválido (inicio >= fim) ou dia inválido -> 422
    assert (
        client.post(
            "/fluxo/compromissos",
            json={"titulo": "Inválido", "dias_semana": [0], "inicio": "14:00", "fim": "13:00"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/fluxo/compromissos",
            json={"titulo": "Dia inválido", "dias_semana": [9], "inicio": "08:00", "fim": "09:00"},
        ).status_code
        == 422
    )

    # Atualização PUT -> 200 (e 404 para inexistente)
    r_put = client.put(
        "/fluxo/compromissos/comp-trabalho",
        json={"titulo": "Estágio Manhã", "dias_semana": [0, 1, 2, 3, 4], "inicio": "08:00", "fim": "12:00"},
    )
    assert r_put.status_code == 200
    assert r_put.json()["titulo"] == "Estágio Manhã"
    assert r_put.json()["dias_semana"] == [0, 1, 2, 3, 4]

    assert (
        client.put(
            "/fluxo/compromissos/nao-existe",
            json={"titulo": "X", "dias_semana": [0], "inicio": "08:00", "fim": "09:00"},
        ).status_code
        == 404
    )

    # Isolamento por estudante
    assert client.get("/fluxo/compromissos", headers={"X-Estudante-Id": "outro"}).json() == []

    # Remoção DELETE -> 204 e 404 na segunda tentativa
    assert client.delete("/fluxo/compromissos/comp-trabalho").status_code == 204
    assert client.delete("/fluxo/compromissos/comp-trabalho").status_code == 404
    assert client.get("/fluxo/compromissos").json() == []


# ---------------------------------------------------------------- Critério 1: compromisso fixo nunca recebe bloco por cima
def test_compromisso_fixo_nunca_recebe_bloco_de_estudo_por_cima_no_analysis(cliente):
    client, repo = cliente
    semana = date(2026, 12, 7)  # segunda-feira

    # 1) Cadastra compromissos fixos cobrindo inclusive o pico matutino (08:00-12:00) e tarde de quarta (14:00-17:00)
    assert (
        client.post(
            "/fluxo/compromissos",
            json={
                "id": "comp-manha",
                "titulo": "Trabalho Manhã",
                "dias_semana": ["seg", "ter", "qua", "qui", "sex"],
                "inicio": "08:00",
                "fim": "12:00",
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/fluxo/compromissos",
            json={
                "id": "comp-aula-qua",
                "titulo": "Aula Presencial",
                "dias_semana": ["qua"],
                "inicio": "14:00",
                "fim": "17:00",
            },
        ).status_code
        == 201
    )

    # 2) Cadastra materiais suficientes para preencher os horários livres da semana
    assert (
        client.post(
            "/fluxo/materiais",
            json={
                "materiais": [
                    {
                        "id": "m-alg",
                        "disciplina": "Algoritmos",
                        "titulo": "Grafos e Programação Dinâmica",
                        "carga": "alta",
                        "horas_estimadas": 6.0,
                        "dificuldade": 5,
                        "prazo": "2026-12-11",
                    },
                    {
                        "id": "m-eng",
                        "disciplina": "Engenharia de Software",
                        "titulo": "Arquitetura e Testes",
                        "carga": "baixa",
                        "horas_estimadas": 4.0,
                        "dificuldade": 3,
                        "prazo": "2026-12-14",
                    },
                ]
            },
        ).status_code
        == 200
    )

    # 3) Onboarding monta o ContextoEstudante com os compromissos fixos já em `ocupados` e fora de `livres`
    r_ctx = client.post(
        "/fluxo/contexto",
        json={
            "cronotipo": "matutino",
            "sono": {"inicio": "22:30", "fim": "06:30"},
            "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
            "agendaConectada": False,
            "semana_inicio": semana.isoformat(),
            "expediente_inicio": "07:00",
            "expediente_fim": "21:00",
        },
    )
    assert r_ctx.status_code == 200
    ctx = ContextoEstudante.model_validate(r_ctx.json())

    janelas_fixas = expandir_compromissos_em_janelas(
        repo.listar_compromissos("estudante_padrao"),
        dias_da_semana(semana, num_dias=5),
    )
    assert len(janelas_fixas) == 6  # 5 manhãs + 1 aula na quarta
    for fixa in janelas_fixas:
        assert fixa in ctx.ocupados

    # 4) Analysis gera a grade semanal e Validation audita
    proposta = AgenteAnalysis().propor(ctx)
    assert len(proposta.blocos) > 0, "Analysis deve alocar blocos nos horários livres restantes"

    for bloco in proposta.blocos:
        for fixa in janelas_fixas:
            if bloco.dia == fixa.dia:
                sobrepoe = bloco.inicio < fixa.fim and fixa.inicio < bloco.fim
                assert not sobrepoe, f"Bloco {bloco.id} ({bloco.inicio}-{bloco.fim}) sobrepôs {fixa}"

    resultado_validacao = validar(proposta, ctx)
    conflitos = [v for v in resultado_validacao.violacoes if v.regra == "CONFLITO_AGENDA"]
    assert conflitos == []
    assert resultado_validacao.status == "APROVADO"


# ---------------------------------------------------------------- Critério 2: ordenação dos prazos (hoje e próximos 7 dias)
def test_prazos_proximos_7_dias_e_do_dia_ordenados_do_mais_proximo_ao_mais_distante(cliente):
    client, repo = cliente
    hoje = date(2026, 12, 5)

    # Cadastra materiais propositalmente fora de ordem + casos de fronteira (ontem, +7d, +8d, sem prazo)
    assert (
        client.post(
            "/fluxo/materiais",
            json={
                "materiais": [
                    {
                        "id": "m-d6",
                        "disciplina": "Física",
                        "titulo": "Lista de Óptica",
                        "carga": "alta",
                        "horas_estimadas": 3.0,
                        "dificuldade": 3,
                        "prazo": "2026-12-11",  # +6 dias
                    },
                    {
                        "id": "m-passado",
                        "disciplina": "História",
                        "titulo": "Entrega vencida",
                        "carga": "baixa",
                        "horas_estimadas": 1.0,
                        "dificuldade": 2,
                        "prazo": "2026-12-04",  # -1 dia (fora)
                    },
                    {
                        "id": "m-hoje-facil",
                        "disciplina": "Ética",
                        "titulo": "Resumo curto",
                        "carga": "baixa",
                        "horas_estimadas": 1.0,
                        "dificuldade": 2,
                        "prazo": "2026-12-05",  # hoje (dificuldade 2)
                    },
                    {
                        "id": "m-d8",
                        "disciplina": "Redes",
                        "titulo": "Prova distante",
                        "carga": "alta",
                        "horas_estimadas": 4.0,
                        "dificuldade": 5,
                        "prazo": "2026-12-13",  # +8 dias (fora de 7 dias)
                    },
                    {
                        "id": "m-d2",
                        "disciplina": "Cálculo II",
                        "titulo": "Prova P2",
                        "carga": "alta",
                        "horas_estimadas": 5.0,
                        "dificuldade": 5,
                        "prazo": "2026-12-07",  # +2 dias
                    },
                    {
                        "id": "m-hoje-dificil",
                        "disciplina": "Banco de Dados",
                        "titulo": "Entrega SQL",
                        "carga": "alta",
                        "horas_estimadas": 4.0,
                        "dificuldade": 5,
                        "prazo": "2026-12-05",  # hoje (dificuldade 5 -> vem antes no empate!)
                    },
                    {
                        "id": "m-d7",
                        "disciplina": "Compiladores",
                        "titulo": "Analisador Sintático",
                        "carga": "alta",
                        "horas_estimadas": 4.0,
                        "dificuldade": 4,
                        "prazo": "2026-12-12",  # +7 dias (fronteira inclusa)
                    },
                    {
                        "id": "m-sem-prazo",
                        "disciplina": "Inglês",
                        "titulo": "Leitura livre",
                        "carga": "baixa",
                        "horas_estimadas": 2.0,
                        "dificuldade": 1,
                        "prazo": None,  # fora
                    },
                ]
            },
        ).status_code
        == 200
    )

    # Adiciona também 1 meta ativa (+4 dias) e 1 meta já concluída (deve ficar fora)
    repo.salvar_meta(
        MetaEstudo(
            id="meta-ativa",
            estudante_id="estudante_padrao",
            titulo="Revisar simulado geral",
            horas_semanais_meta=6.0,
            prazo_final=date(2026, 12, 9),  # +4 dias
            prioridade=4,
            concluida=False,
        )
    )
    repo.salvar_meta(
        MetaEstudo(
            id="meta-concluida",
            estudante_id="estudante_padrao",
            titulo="Meta já encerrada",
            horas_semanais_meta=2.0,
            prazo_final=date(2026, 12, 6),
            prioridade=5,
            concluida=True,
        )
    )

    # 1) Próximos 7 dias: ordem estritamente crescente de data (+ desempate por dificuldade DESC)
    r_prox = client.get("/fluxo/prazos/proximos", params={"data_referencia": hoje.isoformat()})
    assert r_prox.status_code == 200
    proximos = r_prox.json()

    assert [p["id"] for p in proximos] == [
        "m-hoje-dificil",
        "m-hoje-facil",
        "m-d2",
        "meta-ativa",
        "m-d6",
        "m-d7",
    ]
    assert [p["dias_restantes"] for p in proximos] == [0, 0, 2, 4, 6, 7]
    datas = [p["prazo"] for p in proximos]
    assert datas == sorted(datas)

    # 2) Prazos do dia: apenas os de hoje (dias_restantes == 0)
    r_hoje = client.get("/fluxo/prazos/hoje", params={"data_referencia": hoje.isoformat()})
    assert r_hoje.status_code == 200
    do_dia = r_hoje.json()
    assert [p["id"] for p in do_dia] == ["m-hoje-dificil", "m-hoje-facil"]
    assert all(p["dias_restantes"] == 0 for p in do_dia)
