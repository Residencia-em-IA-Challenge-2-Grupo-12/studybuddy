import json
from collections import Counter

import pytest

from . import runner
from .arquiteturas import MaestroBehaviorTree, MaestroFSM
from .cenarios import carregar, carregar_reserva
from .fatorial import executar_fatorial


@pytest.mark.parametrize("caso", carregar()[0] + carregar_reserva(), ids=lambda c: c.id)
def test_fsm_e_bt_mesmo_resultado_e_mesmo_trabalho(caso):
    fsm, bt = [m.executar(caso) for m in (MaestroFSM(), MaestroBehaviorTree())]
    assert (fsm.aprovado_bruto, fsm.aprovado_recuperado, fsm.chamadas_skills, fsm.erro) == (
        bt.aprovado_bruto, bt.aprovado_recuperado, bt.chamadas_skills, bt.erro)
    assert fsm.resultado.proposta == bt.resultado.proposta
    if caso.repeticoes_falha > 1:
        assert fsm.erro and fsm.chamadas_skills["validation"] == 2 and fsm.resultado.proposta is None


def test_matriz_pareada_e_exclusao_do_juiz():
    rel = executar_fatorial(arquiteturas=("M1-FSM",), ferramentas=("heuristica", "llm_nulo"), conjuntos=("reserva",))
    assert len(rel["execucoes"]) == 20 and len(rel["celulas"]) == 4
    assert Counter(l["caso"] for l in rel["execucoes"]) == {c.id: 2 for c in carregar_reserva()}
    for ferramenta in ("heuristica", "llm_nulo"):
        sem, nulo = [c for c in rel["celulas"] if c["ferramenta"] == ferramenta]
        assert sem["brutos"] == nulo["brutos"] and sem["finais"] == nulo["avaliados"] == nulo["finais"]
        assert sem["planos"] == 9 and sem["bloqueio_seguro"] == 1 and sem["vazamentos"] == 0
    for l in rel["execucoes"]:
        if l["ferramenta"] == "llm_nulo" or l["erro"]:
            assert not l["final"] and not l["notas"]["juiz_nulo"]["elegivel"]


def test_orcamento_do_fatorial_inclui_calibracao(monkeypatch, tmp_path):
    enviadas = []
    class Transporte:
        def __init__(self, perfil):
            self.perfil = perfil

        def consultar(self, esquema, instrucao, dados):
            enviadas.append(self.perfil)
            if self.perfil == "muse":
                return '{"blocos":[]}'
            return json.dumps(dict(clareza=3, empatia=4, fidelidade=None, estado_justificativa="ausente"))

    monkeypatch.setattr(runner, "RoteadorProvedorLLM", Transporte)
    rel = runner.main(["--modo", "live", "--perfil", "muse", "--sonda", "fatorial", "--arquitetura", "M1-FSM",
        "--planejador", "llm_live", "--juiz", "juiz_live", "--perfil-juiz", "ollama",
        "--max-casos", "2", "--orcamento-chamadas", "5", "--saida", str(tmp_path)])["fatorial"]
    assert enviadas == ["ollama"] * 4 + ["muse"]
    assert rel["chamadas_reais"] == {"juiz": 4, "planejador": 1} and rel["tentativas_negadas"] > 0
    assert rel["execucoes"][0]["saida_planejador"][0]["bruto"] == '{"blocos":[]}'
    assert all(not l["notas"]["juiz_live"]["elegivel"] for l in rel["execucoes"])


def test_perfil_do_juiz_independente(monkeypatch):
    monkeypatch.setattr(runner, "RoteadorProvedorLLM", lambda perfil: object())
    with pytest.raises(SystemExit):
        runner.main(["--modo", "live", "--perfil", "muse", "--sonda", "fatorial", "--juiz", "juiz_live"])


def test_juiz_avalia_mesma_grade_depois_do_verificador():
    class JuizSimulado:
        def consultar(self, esquema, instrucao, dados):
            return json.dumps({"clareza": 5, "empatia": 2, "fidelidade": None, "estado_justificativa": "ausente"})

    rel = executar_fatorial(arquiteturas=("M1-FSM",), ferramentas=("heuristica",), juizes=("sem_juiz", "juiz_live"),
                           conjuntos=("principal",), limite=1, provedor_juiz=JuizSimulado(), max_chamadas=5)
    assert rel["chamadas_reais"] == {"juiz": 5}
    assert rel["celulas"][0]["finais"] == rel["celulas"][1]["finais"] == 1
    assert rel["execucoes"][0]["notas"]["juiz_live"]["notas"]["clareza"] == 5
    assert rel["execucoes"][0]["chamadas_reais"] == {"juiz": 1}
