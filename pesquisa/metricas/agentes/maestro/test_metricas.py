"""Métricas do Maestro ([1.6]): fórmulas e coerência do conjunto, sem Ollama e sem banco.
Rodar a partir de pesquisa/: python -m pytest -q metricas/agentes/maestro"""

from .cenarios import carregar  # primeiro: põe api/ no sys.path

from app.modules.agentes.intencao import ROTAS_DA_INTENCAO, PROMPT_INTENCAO  # noqa: E402

from . import metricas as mt  # noqa: E402
from .runner import montar_md, rodar  # noqa: E402


def _linha(esperada, prevista, rota_esperada="explicar", rota="explicar", **kw):
    return {"intencao_esperada": esperada, "intencao": prevista, "rota_esperada": rota_esperada, "rota": rota,
            "tentou_llm": True, "usou_llm": True, "segundos": 1.0, **kw}


def test_conjunto_tem_tamanho_rotulos_validos_e_ids_unicos():
    d = carregar()
    todos = d["mensagens"] + d["loop"] + d["fluxo"]
    assert len(d["mensagens"]) >= 20 and len({c["id"] for c in todos}) == len(todos)
    assert all(m["rota"] in ROTAS_DA_INTENCAO[m["intencao"]] for m in d["mensagens"])
    assert {m["intencao"] for m in d["mensagens"]} == set(mt.INTENCOES)
    assert set(d["pedidos_comparacao"]) <= {m["id"] for m in d["mensagens"]}


def test_mensagens_de_avaliacao_nao_estao_nos_exemplos_do_prompt():
    assert not [m["id"] for m in carregar()["mensagens"] if m["mensagem"].lower() in PROMPT_INTENCAO.lower()]


def test_formulas_de_classificacao():
    linhas = [_linha("tirar_duvida", "tirar_duvida"),
              _linha("check-in", "tirar_duvida", "reducao_danos", "explicar", usou_llm=False, segundos=9.0),
              _linha("check-in", "check-in", "reajustar", "reducao_danos")]
    r = mt.classificacao(linhas)
    assert round(r["acuracia_intencao"], 3) == 0.667 and round(r["acuracia_rota"], 3) == 0.333
    assert r["recall_exaustao"] == 0 and r["falso_alarme_exaustao"] == 0.5
    assert round(r["fallback"], 3) == 0.333 and r["latencia_p95_s"] == 9.0
    c = mt.por_classe(linhas)["tirar_duvida"]
    assert (c["precisao"], c["recall"]) == (0.5, 1.0)


def test_plano_vazio_ou_reprovado_nao_conta_como_tarefa_concluida():
    base = {"aprovado": True, "iteracoes": 0, "blocos": 3, "tem_mensagem": True, "rota": "planejar",
            "rota_esperada": "planejar"}
    r = mt.fluxo([base, {**base, "blocos": 0}, {**base, "aprovado": False, "iteracoes": 3}])
    assert round(r["conclusao"], 3) == 0.333 and r["iteracoes_media"] == 0


def test_metas_nos_dois_sentidos():
    assert mt.atingiu("acuracia_rota", 0.9) and not mt.atingiu("latencia_p95_s", 2.1)
    assert mt.atingiu("fallback", None) is None


def test_rodada_sem_modelo_gera_o_relatorio_e_o_loop_se_comporta():
    d = rodar()
    assert d["resumo"]["loop_correto"] == 1.0 and d["resumo"]["fallback"] is None
    assert "| Métrica | Meta |" in montar_md(d)
