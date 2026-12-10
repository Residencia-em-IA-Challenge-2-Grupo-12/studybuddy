"""Os fakes da [0.2] devolvem contratos válidos e têm a mesma assinatura dos agentes reais."""

import inspect

from app.modules.agentes import communication
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.contratos import ContextoEstudante, MensagemFinal, PropostaGrade
from app.modules.guardrails.gatekeeper import AgenteGuardrails
from app.modules.agentes.research.agente import AgenteResearch
from app.modules.agentes.validation import AgenteValidation

from fakes import AnalysisFake, CommunicationFake, GuardrailsFake, ResearchFake, ValidationFake


def _parametros(funcao) -> list[str]:
    return [p for p in inspect.signature(funcao).parameters if p != "self"]


def test_fakes_aceitam_os_mesmos_argumentos_posicionais_dos_agentes_reais():
    pares = [
        (GuardrailsFake.verificar, AgenteGuardrails.verificar),
        (AnalysisFake.propor, AgenteAnalysis.propor),
        (AnalysisFake.reajustar, AgenteAnalysis.reajustar),
        (ValidationFake.validar, AgenteValidation.validar),
        (CommunicationFake.montar_mensagem, communication.montar_mensagem),
    ]
    for fake, real in pares:
        assert _parametros(fake)[: len(_parametros(real))] == _parametros(real), fake.__qualname__
    assert _parametros(ResearchFake.montar_contexto)[:2] == _parametros(AgenteResearch.montar_contexto)[:2]


def test_validation_fake_reprova_n_vezes_e_depois_aprova():
    ctx = ResearchFake().montar_contexto("e1")
    analysis, validation = AnalysisFake(), ValidationFake(reprovar=2)
    proposta = analysis.propor(ctx)
    resultados = []
    for _ in range(3):
        r = validation.validar(proposta, ctx)
        resultados.append(r.status)
        if r.status == "REPROVADO":
            proposta = analysis.reajustar(proposta, r.violacoes, ctx)
    assert resultados == ["REPROVADO", "REPROVADO", "APROVADO"]
    assert analysis.chamadas == ["propor", "reajustar", "reajustar"]


def test_fakes_devolvem_os_contratos():
    ctx = ResearchFake("noturno").montar_contexto("e1")
    assert isinstance(ctx, ContextoEstudante)
    proposta = AnalysisFake().propor(ctx)
    assert isinstance(proposta, PropostaGrade)
    assert isinstance(CommunicationFake().montar_mensagem(proposta), MensagemFinal)


def test_guardrails_fake_bloqueia_so_o_configurado():
    g = GuardrailsFake({"ataque": "hate_speech_direto"})
    assert g.verificar("organize minha semana").permitido
    v = g.verificar("ataque")
    assert not v.permitido and v.categoria == "HATE_SPEECH" and v.resposta_bloqueio
