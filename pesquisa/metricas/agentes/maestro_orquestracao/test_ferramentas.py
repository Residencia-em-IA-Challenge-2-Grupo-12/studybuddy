import json
from datetime import date, time

import pytest
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.analysis.invariantes import todas
from app.modules.agentes.contratos import CheckIn, ContextoEstudante, DiretivaMaestro, Janela, Material
from app.modules.agentes.maestro import RestricoesPlanejamento
from app.modules.agentes.validation import AgenteValidation
from .ferramentas import criar_planejador, disponibilidade


@pytest.fixture
def entrada():
    dia = date(2026, 11, 30)
    ctx = ContextoEstudante(estudante_id="e", cronotipo="matutino", semana_inicio=dia,
        livres=[Janela(dia=dia, inicio=time(8), fim=time(10))],
        materiais=[Material(id="m", disciplina="D", titulo="T", carga="baixa", horas_estimadas=1, dificuldade=1)],
        checkin=CheckIn(energia=3, horas_sono=8, estresse=1), indice_capacidade=.5)
    return ctx, DiretivaMaestro(intencao="estudar", rota="planejar"), RestricoesPlanejamento()


class Provedor:
    def __init__(self, resposta):
        self.resposta = resposta
        self.dados = []

    def consultar(self, esquema, instrucao, dados):
        self.dados.append(dados)
        return self.resposta


def resposta(**alteracoes):
    bloco = dict(material_id="m", dia="2026-11-30", inicio="08:00", foco_min=25, pausa_min=5)
    bloco.update(alteracoes)
    return json.dumps({"blocos": [bloco]})


@pytest.fixture(autouse=True)
def proibir_heuristica(monkeypatch):
    def falha(*args, **kwargs):
        raise AssertionError("Analysis não deve ser chamado")
    monkeypatch.setattr(AgenteAnalysis, "propor", falha)


def test_nulo_abstem_e_reajusta(entrada):
    ctx, diretiva, restricoes = entrada
    f = criar_planejador("llm_nulo")
    p = f.propor(ctx, diretiva, restricoes=restricoes)
    assert not p.blocos and p.fora_da_grade == ["m"] and p.deficit_min == 60
    assert f.registros[-1]["aplicado"] == [] and f.registros[-1]["erro"] is None
    assert f.reajustar(p, [], ctx).iteracao == 1


def test_live_independente_e_limite(entrada):
    ctx, diretiva, restricoes = entrada
    provedor = Provedor(resposta())
    f = criar_planejador("llm_live", provedor)
    for _ in range(3):
        p = f.propor(ctx, diretiva, restricoes=restricoes)
        assert len(p.blocos) == 1 and p.deficit_min == 35
        assert not todas(p, ctx) and AgenteValidation().validar(p, ctx).status == "APROVADO"
        assert set(provedor.dados[-1]) == {"contexto", "diretiva", "restricoes", "ciclo"}
        assert f.registros[-1]["aplicado"][0]["material_id"] == "m"
    assert not f.propor(ctx, diretiva, restricoes=restricoes).blocos
    assert len(provedor.dados) == 3 and f.registros[-1]["erro"]


@pytest.mark.parametrize("bruto", [
    "invalido", '{"blocos":[],"extra":1}', resposta(material_id="outro"),
    resposta(dia="2026-12-07"), resposta(inicio="08:00:30"), resposta(inicio="09:50"),
    resposta(foco_min=26, pausa_min=0), resposta(foco_min="25"),
    json.dumps({"blocos": [json.loads(resposta())["blocos"][0]] * 2}),
])
def test_live_rejeita_sem_reparo(entrada, bruto):
    ctx, diretiva, restricoes = entrada
    f = criar_planejador("llm_live", Provedor(bruto))
    assert not f.propor(ctx, diretiva, restricoes=restricoes).blocos
    assert f.registros[-1]["bruto"] == bruto
    assert f.registros[-1]["aplicado"] is None and f.registros[-1]["erro"]


def test_reajuste_revalida_calendario(entrada):
    ctx, diretiva, restricoes = entrada
    f = criar_planejador("llm_live", Provedor(resposta()))
    p = f.propor(ctx, diretiva, restricoes=restricoes)
    atual = ctx.model_copy(update={"ocupados": [Janela(dia=ctx.semana_inicio, inicio=time(8), fim=time(9))]})
    assert not f.reajustar(p, [], atual).blocos
    assert f.registros[-1]["erro"]


def test_teto_inclui_pausa(entrada):
    ctx, diretiva, _ = entrada
    f = criar_planejador("llm_live", Provedor(resposta()))
    assert not f.propor(ctx, diretiva, restricoes=RestricoesPlanejamento(teto_semanal_min=20)).blocos


@pytest.mark.parametrize("nome", ["cp_sat_base", "cp_sat_priorizado"])
def test_cp_sat_restricoes_e_alternativas(entrada, nome):
    ctx, diretiva, _ = entrada
    outro = ctx.materiais[0].model_copy(update={"id": "outro", "horas_estimadas": 25 / 60})
    ctx = ctx.model_copy(update={"materiais": [outro], "ocupados": [Janela(dia=ctx.semana_inicio, inicio=time(8), fim=time(8, 30))]})
    f = criar_planejador(nome)
    p = f.propor(ctx, diretiva, restricoes=RestricoesPlanejamento(teto_semanal_min=30))
    assert len(p.blocos) == 1 and p.blocos[0].inicio >= time(8, 30)
    assert p.blocos[0].material_id == "outro" and p.deficit_min == 0
    assert f.registros[-1]["status_solver"] in ("OPTIMAL", "FEASIBLE")
    assert not todas(p, ctx) and AgenteValidation().validar(p, ctx).status == "APROVADO"


def test_disponibilidade():
    if disponibilidade("cp_sat_base"):
        with pytest.raises(RuntimeError, match="OR-Tools"):
            criar_planejador("cp_sat_base")
    with pytest.raises(ValueError):
        criar_planejador("llm_live")
    with pytest.raises(ValueError):
        disponibilidade("desconhecido")


def test_estimativa_de_demanda_e_metrica_comum_e_nao_veto_exclusivo_do_modelo(entrada):
    ctx, diretiva, restricoes = entrada
    ctx = ctx.model_copy(update={"materiais": [ctx.materiais[0].model_copy(update={"horas_estimadas": .25})]})
    f = criar_planejador("llm_live", Provedor(resposta()))
    p = f.propor(ctx, diretiva, restricoes=restricoes)
    assert p.blocos[0].foco_min == 25  # demanda de 15; só 15 receberão crédito


def test_cp_sat_priorizado_desempata_por_prazo_cobertura_e_pico(entrada):
    from datetime import timedelta

    ctx, diretiva, _ = entrada
    dia = ctx.semana_inicio
    urgente = dia + timedelta(days=1)
    referencia = ctx.materiais[0]
    ctx = ctx.model_copy(update={
        "livres": [Janela(dia=dia, inicio=time(6), fim=time(7)),
                   Janela(dia=dia, inicio=time(8), fim=time(9))],
        "picos": [Janela(dia=dia, inicio=time(8), fim=time(9))],
        "materiais": [
            referencia.model_copy(update={"id": "a", "carga": "alta", "horas_estimadas": 50 / 60, "prazo": urgente}),
            referencia.model_copy(update={"id": "b", "carga": "alta", "horas_estimadas": 25 / 60, "prazo": urgente}),
            referencia.model_copy(update={"id": "c", "carga": "alta", "horas_estimadas": 25 / 60,
                                          "prazo": urgente + timedelta(days=1)}),
        ],
    })
    restricoes = RestricoesPlanejamento(teto_semanal_min=60)
    p = criar_planejador("cp_sat_priorizado").propor(ctx, diretiva, restricoes=restricoes)
    assert sum(b.foco_min for b in p.blocos) == 50
    assert {b.material_id for b in p.blocos} == {"a", "b"}
    assert all(b.inicio.hour == 8 for b in p.blocos)


def test_esquema_pede_hora_local_sem_rfc3339():
    import re

    from .ferramentas import Atribuicao
    campo = Atribuicao.model_json_schema()["properties"]["inicio"]
    assert "format" not in campo
    assert re.fullmatch(campo["pattern"], "07:12")
    assert not re.fullmatch(campo["pattern"], "07:12:00Z")
