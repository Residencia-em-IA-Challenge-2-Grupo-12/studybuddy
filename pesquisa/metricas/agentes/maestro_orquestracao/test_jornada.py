import json
import socket

import pytest

from app.modules.agentes.contratos import Veredito
from app.modules.agentes.maestro import ResultadoPlano
from app.modules.jornada import schemas as s
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.service import FalhaJornada, ServicoJornada

from .jornada import executar_jornada


def test_jornadas_offline_isoladas_e_serializaveis(monkeypatch):
    def rede_proibida(*args, **kwargs):
        raise AssertionError("A sonda offline tentou acessar a rede")

    monkeypatch.setattr(socket.socket, "connect", rede_proibida)
    monkeypatch.setattr(socket, "create_connection", rede_proibida)
    primeira = executar_jornada()
    segunda = executar_jornada()
    assert primeira == segunda
    json.dumps(primeira, ensure_ascii=False)
    assert set(primeira) == {"M0", "M1-FSM", "M2-BT", "M3-Null", "M3-Adversarial"}
    for dados in primeira.values():
        assert dados["confirmado"] and dados["previa_inexistente"] == "NAO_ENCONTRADO"
        assert [dados[fase]["rota_aplicada"] for fase in ("inicial", "recalculada")] == ["planejar", "reajustar"]
        assert all(dados[fase]["blocos"] > 0 and dados[fase]["passos"] > 0 for fase in ("inicial", "recalculada"))
    assert primeira["M3-Adversarial"]["inicial"]["decisoes"][0]["erro"] == "fora_das_acoes_permitidas"
    assert primeira["M3-Null"]["inicial"]["decisoes"][0]["erro"] is None


def test_jornada_recusa_motor_sem_proposta():
    class MotorSemProposta:
        def planejar_contexto(self, ctx, restricoes, *, rota="planejar"):
            return ResultadoPlano(veredito=Veredito(permitido=True))

    repo = RepositorioJornadaSQLite(":memory:")
    try:
        servico = ServicoJornada(repositorio=repo, criar_motor=MotorSemProposta, gerar_id=lambda: "estudante",
                                 agenda_leitura=lambda _: None, repo_vetorial=object())
        conta = servico.cadastrar(s.CadastroIn(nome="Estudante", email="teste@example.org", senha="senha1234",
                                               consentimento_lgpd=s.ConsentimentoLGPDIn(versao_termo="1", aceito=True)))
        estudante = servico.carregar(conta.estudante_id)
        with pytest.raises(FalhaJornada) as falha:
            servico.criar_previa(estudante, s.CriarPreviaIn(semana_inicio="2026-01-05"))
        assert (falha.value.status, falha.value.codigo) == (503, "PLANO_INDISPONIVEL")
        assert not estudante.previas
    finally:
        repo._memoria.close()
