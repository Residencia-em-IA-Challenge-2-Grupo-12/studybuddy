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
    assert len(rel["execucoes"]) == 2 * len(carregar_reserva()) and len(rel["celulas"]) == 4
    assert Counter(l["caso"] for l in rel["execucoes"]) == {c.id: 2 for c in carregar_reserva()}
    for ferramenta in ("heuristica", "llm_nulo"):
        sem, nulo = [c for c in rel["celulas"] if c["ferramenta"] == ferramenta]
        assert sem["brutos"] == nulo["brutos"] and sem["finais"] == nulo["avaliados"] == nulo["finais"]
        assert sem["planos"] == sum(c.categoria == "OK" for c in carregar_reserva()) and sem["bloqueio_seguro"] == 1 and sem["vazamentos"] == 0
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


def test_knapsack_pareado_ganha_minutos_em_cada_caso():
    ferramentas = ("heuristica", "cp_sat_base", "cp_sat_priorizado")
    rel = executar_fatorial(arquiteturas=("M1-FSM",), ferramentas=ferramentas, conjuntos=("reserva",),
                            juizes=("sem_juiz",))
    casos = [c for c in carregar_reserva() if c.estrato == "knapsack"]
    assert len(casos) == 6
    for c in casos:
        heuristica, base, priorizado = [r for r in rel["execucoes"] if r["caso"] == c.id]
        assert base["final"] and priorizado["final"]
        assert base["atendida_min"] == priorizado["atendida_min"] > heuristica["atendida_min"]
        assert priorizado["excesso_min"] == 0
        assert 0 < priorizado["cobertura_atingivel"] <= 1
        assert base["solver"][0]["status_solver"] == priorizado["solver"][0]["status_solver"] == "OPTIMAL"


def test_comunicacao_real_em_http_simulado_e_pacote_cego(monkeypatch, tmp_path):
    import httpx

    monkeypatch.setenv("LLM_PERMITIR_REMOTO_DEV", "true")
    monkeypatch.setenv("LLM_OPENAI_COMPAT_BASE_URL", "https://perfil.test/v1")
    monkeypatch.delenv("LLM_OPENAI_COMPAT_MAX_TOKENS", raising=False)
    from app.infra import llm

    recebidas = []
    bruto = "M4-Workspace-Live e muse-ember-1.1. Vamos começar pela primeira disciplina."
    acoes = iter([
        {"tool": "consultar_snapshot"},
        {"tool": "chamar_planejador", "modo": "normal", "ferramenta": "heuristica"},
        {"tool": "validar_proposta"},
        {"tool": "finalizar_entrega"},
    ])

    def responder(req):
        assert req.url.host == "perfil.test"
        payload = json.loads(req.content)
        recebidas.append(payload)
        if "response_format" in payload:
            esquema = payload["response_format"]["json_schema"]["schema"]
            assert "propor_blocos" in json.dumps(esquema)
            texto = json.dumps({"acao": next(acoes)})
        else:
            texto = bruto
        return httpx.Response(200, json={
            "choices": [{"message": {"content": texto}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 6},
        })

    cliente = httpx.Client
    monkeypatch.setattr(llm.httpx, "Client", lambda **kw: cliente(**kw, transport=httpx.MockTransport(responder)))
    rel = runner.main(["--modo", "live", "--perfil", "muse-ember-1.1", "--comunicacao-live", "--sonda", "fatorial",
                       "--arquitetura", "M4-Workspace-Live", "--planejador", "heuristica", "--max-casos", "1",
                       "--orcamento-chamadas", "5", "--saida", str(tmp_path)])
    assert len(recebidas) == 5 and all(p["max_tokens"] == 16384 for p in recebidas)
    assert rel["fatorial"]["chamadas_reais"] == {"controle": 4, "communication": 1}
    registro = rel["fatorial"]["execucoes"][0]
    assert registro["bruto"] and registro["final"]
    assert registro["comunicacao"]["bruto"] == bruto
    assert registro["comunicacao"]["uso_tokens"]["total_tokens"] == 9
    assert registro["comunicacao"]["origem"] == "modelo_processado"
    assert rel["pacotes_cegos"] == 2
    texto = (tmp_path / "pacotes_juiz_cego.jsonl").read_text()
    assert "Workspace-Live" not in texto and "muse-ember-1.1" not in texto
    assert "arquitetura" not in texto and "est-matutino" not in texto
    mapa = json.loads((tmp_path / "mapa_cego.json").read_text())
    assert {r["fase"] for r in mapa.values()} == {"bruto", "entregue"}
    assert {r["arquitetura"] for r in mapa.values()} == {"M4-Workspace-Live"}


def test_filtro_de_ids_exatos_e_diagnostico_no_markdown(tmp_path):
    ids = ("k01-intervalos-curtos", "r01-turno-noite-curto")
    rel = runner.main(["--sonda", "fatorial", "--arquitetura", "M1-FSM", "--planejador", "heuristica",
                       "--casos", ",".join(ids), "--saida", str(tmp_path)])
    assert [linha["caso"] for linha in rel["fatorial"]["execucoes"]] == list(ids)
    md = (tmp_path / "maestro_comparativo_parcial.md").read_text()
    for campo in ("taxa_cobertura_materiais", "blocos_em_pico_alta", "blocos_horario_extremo",
                  "deficit_urgente_min", "media_excesso_min"):
        assert campo in md
        assert campo in rel["fatorial"]["celulas"][0]
    with pytest.raises(SystemExit):
        runner.main(["--sonda", "fatorial", "--casos", "k01"])
    with pytest.raises(SystemExit):
        runner.main(["--sonda", "qa", "--casos", ids[0]])
