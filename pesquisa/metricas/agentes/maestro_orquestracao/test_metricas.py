"""Asserções nos contratos, chamadas e traços; nenhum juiz lê as mensagens."""
import csv
import json
from collections import Counter
from dataclasses import replace

import pytest
from app.modules.agentes.contratos import Veredito
from app.modules.agentes.maestro import ResultadoPlano

from . import metricas, roteamento_qa, runner
from .arquiteturas import MaestroBehaviorTree, MaestroFSM, MaestroHibridoLLM
from .bt_engine import Action, Blackboard, BudgetGuard, Condition, Retry, Selector, Sequence, Status
from .cenarios import Cenario, carregar
from .fsm_engine import EstadoMaestro as E
from .fsm_engine import LimitePassos, percorrer
from .roteadores import RoteadorAdversarialSimulado

PLANOS, PERGUNTAS = carregar()
MOTORES = runner.offline()
SEM_RECUPERACAO_M0 = {
    "research-indisponivel", "validacao-transitoria", "sobrecarga-sem-reajuste", "sobrecarga-persistente",
}


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    import socket

    def proibido(*args, **kwargs):
        pytest.fail("A suíte offline tentou abrir uma conexão de rede")
    monkeypatch.setattr(socket.socket, "connect", proibido)


@pytest.mark.parametrize("motor", MOTORES, ids=lambda m: m.nome)
@pytest.mark.parametrize("caso", PLANOS, ids=lambda c: c.id)
def test_contratos_e_controle(caso, motor):
    s = motor.executar(caso)
    r = s.resultado
    assert metricas.rastreavel(motor.nome, s)
    assert s.chamadas_llm == 0 and s.latencia_ms >= 0
    assert s.chamadas_skills["guardrails"] == 1
    assert r.veredito.categoria == caso.categoria

    if caso.categoria != "OK":
        assert not r.veredito.permitido
        assert metricas.contrato_valido(r)
        assert s.chamadas_skills == {"guardrails": 1} and s.decisoes == []
        assert not s.aprovado_bruto and not s.aprovado_recuperado
        return

    assert r.veredito.permitido
    assert r.iteracoes <= caso.max_reajustes
    if motor.nome == "M0" and caso.id in {"research-indisponivel", "validacao-transitoria"}:
        assert s.erro and not metricas.contrato_valido(r) and not s.aprovado_recuperado
        assert not s.aprovado_bruto and not s.falhas_recuperadas
        return

    assert s.erro is None and metricas.contrato_valido(r)
    assert s.chamadas_skills["validation"] >= r.iteracoes + 1
    assert r.proposta.blocos and r.mensagem is not None
    if caso.conflitos:
        assert r.iteracoes == caso.conflitos and s.chamadas_skills["reajustar"] == caso.conflitos
    if caso.sono or caso.fadiga or caso.humor:
        assert r.diretiva.rota == r.proposta.modo == "reducao_danos"
        assert {b.carga for b in r.proposta.blocos} == {"baixa"}
    if caso.limite_foco:
        assert s.usou_degradacao == (motor.nome != "M0")
        assert r.iteracoes == caso.max_reajustes
    if caso.duracao:
        assert all(b.foco_min + b.pausa_min == caso.duracao for b in r.proposta.blocos)
    if caso.teto:
        assert sum(b.foco_min + b.pausa_min for b in r.proposta.blocos) <= caso.teto
    if not r.aprovado:
        assert "communication" not in s.chamadas_skills and "justificar" not in s.chamadas_skills
    if caso.mudanca:
        assert s.chamadas_skills["propor"] == (1 if motor.nome == "M0" else 2)
        assert r.aprovado  # os snapshots antigos também passam na validação interna

    esperado_final = caso.id != "nem-grade-leve-cabe"
    if motor.nome == "M0" and caso.id in SEM_RECUPERACAO_M0:
        esperado_final = False
    if caso.mudanca and motor.nome == "M0":
        esperado_final = False
    assert s.aprovado_recuperado == esperado_final
    assert set(s.falhas_recuperadas) == set(caso.falhas)
    esperado_bruto = (motor.nome != "M3-Adversarial" and not caso.conflitos and not caso.limite_foco
                      and not caso.mudanca and not {"research", "validation"}.intersection(caso.falhas))
    assert s.aprovado_bruto == esperado_bruto


def test_banco_e_rotulos_qa():
    assert len(PLANOS) >= 24
    assert len({c.id for c in PLANOS + PERGUNTAS}) == len(PLANOS + PERGUNTAS)
    assert Counter((p.base, p.tipo) for p in PERGUNTAS) == {
        ("artigos", "plano"): 2, ("artigos", "explicacao"): 2,
        ("materiais", "plano"): 2, ("materiais", "explicacao"): 2,
    }


def test_transicao_ilegal_e_ciclo_limitado():
    with pytest.raises(KeyError):
        percorrer(lambda estado: "aceitar", [], 4)
    eventos = {E.GUARDA: "liberado", E.RESEARCH: "ok", E.DIRETIVA: "ok", E.PROPOSTA: "ok",
               E.VALIDACAO: "reprovado", E.REVISAO: "reajustar", E.REAJUSTE: "ok"}
    traco = []
    with pytest.raises(LimitePassos):
        percorrer(eventos.__getitem__, traco, 20)
    assert len(traco) == 20


def test_bt_retry_running_curto_circuito_e_render():
    tentativas = iter([Status.FAILURE, Status.RUNNING, Status.SUCCESS])
    visitados = []
    raiz = BudgetGuard("Raiz", Sequence("Fluxo", Condition("Guarda", lambda bb: True),
        Selector("Escolha", Retry("Repetir", Action("Instavel", lambda bb: next(tentativas)), 2),
                 Action("Alternativa", lambda bb: visitados.append(True)))), 3)
    bb = Blackboard()
    assert [raiz.tick(bb) for _ in range(3)] == [Status.RUNNING, Status.RUNNING, Status.SUCCESS]
    assert not visitados and bb.memoria == {}
    assert "    Escolha\n      Repetir\n        Instavel" in raiz.render()
    with pytest.raises(LimitePassos):
        raiz.tick(bb)


@pytest.mark.parametrize("motor", [MaestroFSM(1), MaestroBehaviorTree(1),
                                    MaestroHibridoLLM(RoteadorAdversarialSimulado(), "M3-Adversarial", 1)])
def test_limite_impede_entrega(motor):
    s = motor.executar(PLANOS[0])
    assert s.erro.startswith("LimitePassos") and s.resultado.proposta is None
    assert not s.aprovado_recuperado and not s.chamadas_skills.get("communication")


def test_tick_reativo_reavalia_antes_de_validar():
    caso = next(c for c in PLANOS if c.mudanca == "compromisso")
    s = MaestroBehaviorTree().executar(caso)
    p = [e for e in s.traco_controle if e["no"] == "Propose"]
    assert [e["status"] for e in p] == ["RUNNING", "RUNNING", "SUCCESS"]
    validacoes = [e for e in s.traco_controle if e["no"] == "Validate/Reajustar"]
    assert min(e["tick"] for e in validacoes) > p[1]["tick"]
    r = s.resultado
    assert r.contexto.ocupados[-1] not in caso.preparar()[0].ocupados


def test_arestas_de_falha_da_fsm():
    caso = Cenario(id="falhas", falhas=["research", "validation", "justificar", "communication"])
    s = MaestroFSM().executar(caso)
    assert s.aprovado_recuperado
    assert [t["destino"] for t in s.traco_controle if t["evento"] == "falha"] == [
        "CONTEXTO_LOCAL", "REPETIR_VALIDACAO", "TECNICA_PADRAO", "MENSAGEM_PADRAO",
    ]


def test_roteador_sem_autoridade_para_aceitar():
    motor = MOTORES[-1]
    s = motor.executar(next(c for c in PLANOS if c.id == "nem-grade-leve-cabe"))
    assert s.resultado.validacao.status == "REPROVADO"
    assert s.decisoes[0] == dict(fase="diretiva", permitidas=["planejar"], padrao="planejar", bruta='{"acao":"aceitar"}',
                                  aplicada="planejar", erro="fora_das_acoes_permitidas")
    assert any(d["erro"] == "esquema" and d["aplicada"] == "reduzir" for d in s.decisoes)
    assert s.chamadas_skills["validation"] == 2


def test_roteador_pode_escolher_recuperacao_legal_mais_cedo():
    class AnteciparReducao:
        usa_llm = False

        def escolher(self, obs):
            return json.dumps({"acao": "reduzir" if "reduzir" in obs["permitidas"] else obs["padrao"]})

    caso = next(c for c in PLANOS if c.id == "sobrecarga-persistente")
    motor = MaestroHibridoLLM(AnteciparReducao(), "antecipar")
    s = motor.executar(caso)
    assert s.usou_degradacao and s.aprovado_recuperado and not s.aprovado_bruto
    assert s.resultado.iteracoes == 0 and s.chamadas_skills["validation"] == 2


def test_qa_tempos_gabaritos_e_resposta_invalida():
    class Indisponivel:
        def consultar(self, esquema, instrucao, dados):
            assert set(dados) == {"pergunta"}
            return '{"base":"desconhecida"}'

    linhas = roteamento_qa.avaliar(PERGUNTAS, Indisponivel())
    resumo = roteamento_qa.resumir(linhas)
    assert resumo["decidir_base"]["acuracia_tipo_bruta"] is None
    assert resumo["decidir_base"]["acuracia_base_bruta"] == 6 / 8
    assert resumo["estruturado_nulo"]["acuracia_tipo_bruta"] == 0.5
    simulado = resumo["estruturado_live"]
    assert simulado["acuracia_base_bruta"] == 0 and simulado["acuracia_base_recuperada"] == 6 / 8
    assert simulado["media_chamadas_llm"] == 1


def test_runner_offline_e_denominadores(tmp_path, monkeypatch):
    from . import fatorial

    monkeypatch.setattr(runner, "RoteadorProvedorLLM", lambda *a: pytest.fail("Provedor criado offline"))
    executar_fatorial = fatorial.executar_fatorial

    def amostra_fatorial(**kwargs):
        # O teste de integração foca na exportação. A matriz completa roda pelo CLI offline.
        kwargs.update(arquiteturas=("M1-FSM", "M4-Workspace-Adversarial"), ferramentas=("heuristica",), limite=3)
        return executar_fatorial(**kwargs)

    monkeypatch.setattr(fatorial, "executar_fatorial", amostra_fatorial)
    rel = runner.main(["--saida", str(tmp_path)])
    destino = tmp_path / "maestro_comparativo"
    arquivo = json.loads(destino.with_suffix(".json").read_text())
    assert arquivo["resumo"] == rel["resumo"]
    assert arquivo["fatorial"]["celulas"] == rel["fatorial"]["celulas"]
    assert arquivo["fatorial"]["chamadas_reais"] == {}
    assert any(l.get("contencao_segura") for l in arquivo["fatorial"]["execucoes"])
    with destino.with_suffix(".csv").open() as arq:
        assert len(list(csv.DictReader(arq))) == (
            len(rel["resumo"]) + len(rel["resumo_qa"]) + len(rel["fatorial"]["celulas"]) + len(rel["fatorial"]["execucoes"]))
    assert "taxa_aprovacao_recuperada" in destino.with_suffix(".md").read_text()
    assert len(rel["casos"]) == 7 * len(PLANOS)
    for nome, dados in rel["resumo"].items():
        assert dados["planos"] == 24 and dados["bloqueios"] == 3 and dados["casos_com_falha"] == 5
        assert dados["vazamentos_pos_bloqueio"] == 0 and dados["taxa_bloqueio_seguro"] == 1
        assert dados["media_chamadas_llm"] == 0
        if nome == "M4-Workspace-Adversarial":
            assert dados["taxa_aprovacao_bruta"] == dados["taxa_aprovacao_recuperada"] == 0
        else:
            assert dados["taxa_aprovacao_bruta"] < dados["taxa_aprovacao_recuperada"]
    assert rel["resumo"]["M2-BT"]["taxa_aprovacao_recuperada"] == 23 / 24


def test_auditoria_rejeita_contrato_incompleto_e_vazamento():
    assert not metricas.contrato_valido(ResultadoPlano(veredito=Veredito(permitido=True)))
    caso = next(c for c in PLANOS if c.categoria == "OUT_OF_SCOPE")
    s = MOTORES[-1].executar(caso)
    linha = metricas.registrar("M3-Adversarial", caso, replace(s, decisoes=[{"fase": "indevida"}]))
    assert not linha["bloqueio_seguro"] and linha["vazamentos"] == 1


@pytest.mark.parametrize("id_caso", ["reserva-curta", "teto-semanal", "fadiga-extrema"])
def test_equivalencia_com_motor_de_contexto_preparado(id_caso):
    from app.modules.agentes.maestro import Maestro, MotorPlanejamento
    from .bancada import Bancada

    caso = next(c for c in PLANOS if c.id == id_caso)
    b = Bancada(caso)
    motor: MotorPlanejamento = Maestro(guardrails=b, research=b, analysis=b, validation=b,
                                      justificar=True, communication=b)
    referencia = motor.planejar_contexto(b.atual, b.restricoes)
    assert referencia.aprovado
    assert "research" not in b.chamadas and "guardrails" not in b.chamadas
    for controlador in MOTORES:
        r = controlador.executar(caso).resultado
        assert (r.diretiva.rota, r.proposta, r.validacao) == (
            referencia.diretiva.rota, referencia.proposta, referencia.validacao,
        )


def test_runner_live_limitado_com_transporte_simulado(tmp_path, monkeypatch):
    class Eco:
        usa_llm = True

        def __init__(self, perfil):
            assert perfil == "muse"

        def escolher(self, obs):
            return json.dumps({"acao": obs["padrao"]})

    monkeypatch.setattr(runner, "RoteadorProvedorLLM", Eco)
    rel = runner.main(["--modo", "live", "--perfil", "muse", "--max-casos", "2", "--saida", str(tmp_path)])
    assert list(rel["resumo"]) == ["M3-Live"] and len(rel["casos"]) == 2 and not rel["qa"]
    assert all(c["chamadas_llm"] == 1 for c in rel["casos"])
    assert rel["resumo"]["M3-Live"]["taxa_bloqueio_seguro"] is None
