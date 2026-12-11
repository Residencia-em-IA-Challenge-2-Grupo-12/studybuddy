import json
from dataclasses import replace

import pytest

from . import juiz, runner
from .cenarios import carregar


class Transporte:
    def __init__(self, respostas):
        self.respostas = iter(respostas)
        self.pedidos = []

    def consultar(self, esquema, instrucao, dados):
        self.pedidos.append(dados)
        resposta = next(self.respostas)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def plano():
    return runner.offline()[0].executar(next(c for c in carregar()[0] if c.categoria == "OK"))


def test_calibracao_com_stub_deterministico_e_abla():
    fake = Transporte([json.dumps(a["esperado"]) for a in juiz.ANCORAS])
    rel = juiz.calibrar("juiz_live", fake)
    assert rel["chamadas"] == rel["max_chamadas"] == len(fake.pedidos) == 4
    assert all(d["taxa_acordo"] == 1 for d in rel["dimensoes"].values())
    nulo = juiz.calibrar("juiz_nulo")
    assert nulo["chamadas"] == 0
    assert nulo["dimensoes"]["clareza"]["taxa_acordo"] == 0
    assert juiz.calibrar("sem_juiz")["dimensoes"]["clareza"]["taxa_acordo"] is None


def test_elegibilidade_origem_e_pacote_cego():
    s = plano()
    fake = Transporte([json.dumps(juiz.ANCORAS[0]["esperado"])])
    resultado = juiz.avaliar_juiz("juiz_live", s, fake)
    assert resultado["elegivel"] and resultado["origem_plano_final"] == "bruto"
    pacote = fake.pedidos[0]
    assert set(pacote) == {"mensagem", "checkin", "blocos", "cronotipo", "modo", "materiais"}
    assert s.resultado.contexto.estudante_id not in json.dumps(pacote)
    recuperado = juiz.avaliar_juiz("juiz_nulo", replace(s, aprovado_bruto=False))
    assert recuperado["origem_plano_final"] == "recuperado"
    bloqueado = juiz.avaliar_juiz("juiz_live", replace(s, aprovado_bruto=False, aprovado_recuperado=False), fake)
    assert not bloqueado["elegivel"] and bloqueado["chamadas"] == 0 and len(fake.pedidos) == 1


@pytest.mark.parametrize("resposta", ['texto {}', '{"clareza":3,"clareza":4}', json.dumps({"clareza": True, "empatia": 3, "fidelidade": None, "estado_justificativa": "ausente"}), json.dumps({"clareza": 3, "empatia": 3, "fidelidade": 4, "estado_justificativa": "ausente"}), RuntimeError("falha")])
def test_falhas_preservam_resposta_e_nao_inventam_nota(resposta):
    fake = Transporte([resposta])
    resultado = juiz.avaliar_juiz("juiz_live", plano(), fake)
    assert resultado["notas"] is None and resultado["fallback"] == "sem_nota"
    assert resultado["chamadas"] == 1
    assert resultado["bruto"] == (None if isinstance(resposta, Exception) else resposta)


def test_nomes_e_provedor_explicito():
    with pytest.raises(ValueError):
        juiz.calibrar("outro")
    with pytest.raises(ValueError):
        juiz.avaliar_juiz("juiz_live", plano())
