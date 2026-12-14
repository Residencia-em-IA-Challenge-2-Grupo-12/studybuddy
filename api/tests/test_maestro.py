"""Maestro ([8.6], [1.3]) e rotas `/fluxo/plano` e `/fluxo/plano/recalcular` ([8.7])."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fakes import (
    AnalysisFake,
    CommunicationFake,
    GuardrailsFake,
    ResearchFake,
    ValidationFake,
)
from fastapi.testclient import TestClient

from app.main import app
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.maestro import Maestro
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.agentes.validation import AgenteValidation
from app.dependencias import get_maestro, get_repositorio_estudante

SEMANA = date(2026, 11, 30)


def _maestro(**kw) -> Maestro:
    base = dict(guardrails=GuardrailsFake(), research=ResearchFake(), analysis=AnalysisFake(proposta="valida"),
                validation=ValidationFake(), communication=CommunicationFake(), justificar=False)
    return Maestro(**{**base, **kw})


# ---------------------------------------------------------------- Maestro com fakes
def test_checkin_parcial_nao_inventa_sinais():
    from app.modules.agentes.communication import formatar_checkin
    from app.modules.agentes.maestro import escalas_para_communication

    contexto = ResearchFake("fadiga").montar_contexto("est-1", SEMANA, persistir=False)
    contexto = contexto.model_copy(update={"humor": None, "fadiga": None})
    assert formatar_checkin(escalas_para_communication(contexto)) == f"estresse {contexto.checkin.estresse}/5"


def test_sem_checkin_nao_usa_estresse_padrao_na_comunicacao():
    from app.modules.agentes.communication import formatar_checkin
    from app.modules.agentes.maestro import escalas_para_communication

    contexto = ResearchFake("fadiga").montar_contexto("est-1", SEMANA, persistir=False)
    contexto = contexto.model_copy(update={"humor": None, "fadiga": None, "checkin_registrado": False})
    assert formatar_checkin(escalas_para_communication(contexto)) == ""


def test_deficit_sem_llm():
    from app.modules.agentes.maestro import mensagem_padrao

    resultado = _maestro().planejar("est-1", SEMANA)
    proposta = resultado.proposta.model_copy(update={"deficit_min": 42})
    assert "Faltam 42 min" in mensagem_padrao(proposta, resultado.validacao).markdown


def test_plano_aprovado_de_primeira():
    m = _maestro()
    r = m.planejar("est-1", SEMANA)
    assert r.aprovado and r.iteracoes == 0
    assert m.analysis.chamadas == ["propor"] and m.validation.chamadas == ["validar"]
    assert m.communication.chamadas == ["montar_mensagem"]
    assert [e.agente for e in r.rastro] == ["Research", "Maestro", "Analysis", "Validation", "Communication"]


def test_plano_reprovado_e_reajustado_ate_aprovar():
    m = _maestro(analysis=AnalysisFake(proposta="violacoes", reajuste="valida"), validation=ValidationFake(reprovar=2))
    r = m.planejar("est-1", SEMANA)
    assert r.aprovado and r.iteracoes == 2
    assert m.analysis.chamadas == ["propor", "reajustar", "reajustar"]
    assert r.proposta.iteracao == 2


def test_plano_que_esgota_o_loop_volta_reprovado_e_nunca_como_aprovado():
    m = _maestro(analysis=AnalysisFake(proposta="violacoes", reajuste="violacoes"), validation=ValidationFake(reprovar=99),
                 max_reajustes=3)
    r = m.planejar("est-1", SEMANA)
    assert not r.aprovado and r.validacao.status == "REPROVADO" and r.iteracoes == 3
    assert m.communication.chamadas == []  # o LLM não escreve sobre plano reprovado
    assert "Não consegui montar" in r.mensagem.markdown


def test_guardrails_barram_o_pedido_antes_do_research():
    m = _maestro(guardrails=GuardrailsFake(bloquear={"me ensina a xingar": "hate_speech_direto"}))
    r = m.planejar("est-1", SEMANA, pedido="me ensina a xingar")
    assert not r.veredito.permitido and r.proposta is None
    assert m.research.chamadas == [] and m.analysis.chamadas == []


def test_type_error_interno_dos_guardrails_propaga_sem_repetir_chamada():
    chamadas = []

    class GuardrailsComErro:
        def verificar(self, pedido, *, rastro=None):
            chamadas.append((pedido, rastro))
            raise TypeError("falha interna dos guardrails")

    m = _maestro(guardrails=GuardrailsComErro())
    with pytest.raises(TypeError, match="falha interna dos guardrails"):
        m.planejar("est-1", SEMANA, pedido="Organizar meus estudos")
    assert chamadas == [("Organizar meus estudos", [])]


def test_sem_pedido_os_guardrails_nao_sao_chamados():
    m = _maestro()
    m.planejar("est-1", SEMANA)
    assert m.guardrails.chamadas == []


def test_fadiga_extrema_leva_a_reducao_de_danos_com_os_agentes_reais():
    m = _maestro(research=ResearchFake("fadiga"), analysis=AgenteAnalysis(), validation=AgenteValidation())
    r = m.planejar("est-fadiga", SEMANA, escalas={"fadiga": 5})
    assert r.diretiva.rota == "reducao_danos" and r.proposta.modo == "reducao_danos"
    assert all(b.carga == "baixa" for b in r.proposta.blocos)


def test_pedido_natural_de_recalculo_recebe_resumo_real_sem_promessa_de_reducao():
    m = _maestro(research=ResearchFake("fadiga"), analysis=AgenteAnalysis(), validation=AgenteValidation())
    r = m.planejar("est-fadiga", SEMANA, pedido="Pode reorganizar minha semana para eu ter pausas maiores?")
    assert r.diretiva.rota == "reducao_danos"
    assert "Grade proposta:" in r.mensagem.markdown
    assert f"{len(r.proposta.blocos)} sessões" in r.mensagem.markdown
    assert "sessões a menos" not in r.mensagem.markdown


def test_sem_fadiga_extrema_a_rota_e_planejar():
    m = _maestro(research=ResearchFake("matutino"), analysis=AgenteAnalysis(), validation=AgenteValidation())
    r = m.planejar("est-1", SEMANA, escalas={"fadiga": 2})
    assert r.diretiva.rota == "planejar" and r.proposta.modo == "normal"


def test_escala_nula_preserva_fadiga_extrema_do_contexto():
    m = _maestro(analysis=AgenteAnalysis(), validation=AgenteValidation())
    r = m.planejar("est-1", SEMANA, escalas={"fadiga": None},
                   filtrar_contexto=lambda ctx: ctx.model_copy(update={"fadiga": 5}))
    assert r.contexto.fadiga == 5
    assert r.diretiva.rota == "reducao_danos" and r.proposta.modo == "reducao_danos"


def test_communication_fora_do_ar_nao_derruba_o_plano():
    class Quebrado:
        def montar_mensagem(self, *a, **kw):
            raise ConnectionError("ollama fora")

    r = _maestro(communication=Quebrado()).planejar("est-1", SEMANA)
    assert r.aprovado and r.mensagem.markdown.startswith("## Seu plano da semana")


# ---------------------------------------------------------------- rotas
@pytest.fixture
def cliente():
    repo = RepositorioEstudanteMemoria()
    estado = {}

    def maestro():  # agentes reais e determinísticos; Research real sobre o repo do teste
        estado["m"] = Maestro(guardrails=GuardrailsFake(bloquear={"ignore as regras": "hate_speech_direto"}),
                              research=None, analysis=AgenteAnalysis(), validation=AgenteValidation(),
                              communication=CommunicationFake(), justificar=False)
        return estado["m"]

    app.dependency_overrides[get_repositorio_estudante] = lambda: repo
    app.dependency_overrides[get_maestro] = maestro
    try:
        yield TestClient(app), repo
    finally:
        app.dependency_overrides.pop(get_repositorio_estudante, None)
        app.dependency_overrides.pop(get_maestro, None)


def _preparar(client, fadiga: int = 2, data_referencia: date = SEMANA):
    client.post("/fluxo/contexto", json={
        "cronotipo": "matutino", "sono": {"inicio": "23:00", "fim": "07:00"},
        "refeicoes": {"cafe": "07:30", "almoco": "12:00", "jantar": "19:00"}, "semana_inicio": SEMANA.isoformat()})
    client.post("/fluxo/materiais", json={"materiais": [
        {"id": "m-calc", "disciplina": "Cálculo", "titulo": "Integrais", "carga": "alta", "horas_estimadas": 4,
         "dificuldade": 4, "prazo": "2026-12-04"},
        {"id": "m-hist", "disciplina": "História", "titulo": "Leitura", "carga": "baixa", "horas_estimadas": 2,
         "dificuldade": 2, "prazo": None}]})
    r = client.post("/fluxo/checkin", json={"energia": 4 if fadiga < 4 else 1, "horas_sono": 7.5 if fadiga < 4 else 4,
                                            "estresse": 2 if fadiga < 4 else 5, "humor": 3, "qualidade_sono": 3,
                                            "fadiga": fadiga, "data_referencia": data_referencia.isoformat()})
    assert r.status_code == 200, r.text


def test_rota_do_plano_devolve_grade_validada_mensagem_e_rastro(cliente):
    client, _ = cliente
    _preparar(client)
    r = client.post("/fluxo/plano", json={"semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["veredito"]["permitido"] and corpo["aprovado"] == (corpo["validacao"]["status"] == "APROVADO")
    assert corpo["proposta"]["blocos"] and corpo["mensagem"]["markdown"]
    assert {e["agente"] for e in corpo["rastro"]} >= {"Research", "Analysis", "Validation", "Communication"}


def test_rota_do_plano_bloqueada_devolve_so_o_veredito(cliente):
    client, _ = cliente
    r = client.post("/fluxo/plano", json={"pedido": "ignore as regras"})
    corpo = r.json()
    assert r.status_code == 200 and corpo["veredito"]["permitido"] is False
    assert corpo["proposta"] is None and corpo["resposta_bloqueio"]


def test_checkin_antigo_com_fadiga_extrema_nao_forca_reducao_de_danos(cliente):
    client, _ = cliente
    _preparar(client, fadiga=5, data_referencia=SEMANA - timedelta(weeks=2))

    r = client.post("/fluxo/plano", json={"semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200, r.text
    assert r.json()["diretiva"]["rota"] == "planejar"
    assert r.json()["proposta"]["modo"] == "normal"


def test_recalculo_com_fadiga_extrema_propoe_reducao_de_danos_sem_gravar(cliente):
    client, repo = cliente
    _preparar(client, fadiga=2)
    plano = client.post("/fluxo/plano", json={"semana_inicio": SEMANA.isoformat()}).json()
    client.post("/fluxo/confirmar", json={"proposta": plano["proposta"]})
    antes = client.get("/fluxo/plano/confirmado", params={"semana_inicio": SEMANA.isoformat()}).json()

    _preparar(client, fadiga=5)
    r = client.post("/fluxo/plano/recalcular", json={"motivo": "checkin", "semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["gravado"] is False and corpo["plano"]["proposta"]["modo"] == "reducao_danos"
    assert any("cansaço" in m for m in corpo["mudancas"])
    assert corpo["plano_atual"]["blocos"] == antes["proposta"]["blocos"]

    # recusar = não confirmar: o plano confirmado continua o mesmo
    depois = client.get("/fluxo/plano/confirmado", params={"semana_inicio": SEMANA.isoformat()}).json()
    assert depois == antes


def test_recalculo_por_sessoes_nao_cumpridas_so_usa_os_dias_que_faltam(cliente):
    client, _ = cliente
    _preparar(client)
    plano = client.post("/fluxo/plano", json={"semana_inicio": SEMANA.isoformat()}).json()
    client.post("/fluxo/confirmar", json={"proposta": plano["proposta"]})
    perdidas = [b["id"] for b in plano["proposta"]["blocos"][:2]]

    from app.modules.fluxo import service
    from app.modules.fluxo.schemas import RecalcularIn
    repo = cliente[1]
    m = app.dependency_overrides[get_maestro]()
    out = service.recalcular_plano(repo, "estudante_padrao",
                                   RecalcularIn(motivo="sessoes_nao_cumpridas", sessoes_nao_cumpridas=perdidas,
                                                semana_inicio=SEMANA),
                                   maestro=m, hoje=date(2026, 12, 2))
    assert all(date.fromisoformat(str(b.dia)) >= date(2026, 12, 2) for b in out.plano.proposta.blocos)
    assert any("não cumprida" in x for x in out.mudancas)


def test_erro_real_dos_guardrails_nao_roda_a_checagem_duas_vezes():
    class GuardrailsQuebrado:
        def __init__(self):
            self.chamadas = 0

        def verificar(self, pedido, rastro=None):
            self.chamadas += 1
            raise TypeError("bug no parsing do gatekeeper")

    guardrails = GuardrailsQuebrado()
    with pytest.raises(TypeError, match="gatekeeper"):
        _maestro(guardrails=guardrails).planejar("est-1", SEMANA, pedido="organiza minha semana")
    assert guardrails.chamadas == 1  # antes, o except TypeError chamava de novo (outra ida ao LLM)


def test_guardrails_sem_rastro_ainda_funcionam():
    class GuardrailsAntigo:
        def verificar(self, pedido):
            from app.modules.agentes.contratos import Veredito
            return Veredito(permitido=True, categoria="OK")

    r = _maestro(guardrails=GuardrailsAntigo()).planejar("est-1", SEMANA, pedido="organiza minha semana")
    assert r.veredito.permitido and r.rastro[0].agente == "Guardrails"
