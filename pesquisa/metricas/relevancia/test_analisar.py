from metricas.relevancia.analisar import analisar, consenso, kappa, melhor_corte


def test_kappa():
    assert kappa([("util", "util"), ("inutil", "inutil")]) == 1.0
    assert kappa([("util", "inutil"), ("inutil", "util")]) < 0
    assert kappa([]) is None


def test_consenso_empate_fica_de_fora():
    assert consenso(["util", "util", "inutil"]) == "util"
    assert consenso(["util", "inutil"]) is None
    assert consenso(["parcial"]) == "parcial"


def test_melhor_corte():
    itens = [{"relevancia": n, "rotulo": r} for n, r in [(0.4, "inutil"), (0.55, "inutil"), (0.62, "util"), (0.7, "util")]]
    assert melhor_corte(itens) == (0.62, 1.0)


def test_analisar_pondera_pelos_estratos():
    amostra = {
        "estratos": [{"tema": "sono", "faixa": "alta", "populacao": 100, "amostra": 2},
                     {"tema": "sono", "faixa": "baixa", "populacao": 900, "amostra": 2}],
        "itens": [{"id": "1", "tema": "sono", "faixa": "alta", "relevancia": 0.7},
                  {"id": "2", "tema": "sono", "faixa": "alta", "relevancia": 0.65},
                  {"id": "3", "tema": "sono", "faixa": "baixa", "relevancia": 0.4},
                  {"id": "4", "tema": "sono", "faixa": "baixa", "relevancia": 0.45}],
    }
    rotulos = {"a": {"1": "util", "2": "parcial", "3": "inutil", "4": "util"},
               "b": {"1": "util", "2": "parcial", "3": "inutil", "4": "util"}}
    r = analisar(amostra, rotulos, corte=0.6)
    assert r["por_tema"]["sono"]["precisao_acima_do_corte"] == 0.75
    assert r["por_tema"]["sono"]["util_abaixo_do_corte"] == 0.5
    assert r["concordancia"]["a x b"] == {"itens": 4, "kappa": 1.0}
