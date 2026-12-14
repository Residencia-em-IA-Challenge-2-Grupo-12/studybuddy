"""Plano pedido no meio da semana, recálculo, onboarding sem check-in inventado e mensagem sem sessões."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from fakes import GuardrailsFake
from pydantic import ValidationError

from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.communication import escolher_tom, formatar_checkin
from app.modules.agentes.contratos import CheckIn, Material, gerar_bloco_ocorrencia_id
from app.modules.agentes.maestro import SEM_BLOCOS, Maestro, escalas_para_communication
from app.modules.agentes.validation import AgenteValidation
from app.modules.estudante.modelos import HorarioSono, RegistroCheckIn
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.fluxo import service
from app.modules.fluxo.schemas import ConfirmarPlanoIn, EntradaOnboardingIn, PlanoIn, RecalcularIn, RefeicoesIn, SessaoConcluirIn
from app.modules.multimodal.estimativa import horas_do_trecho

SEGUNDA = date(2026, 11, 30)
QUINTA = SEGUNDA + timedelta(days=3)
EST = "est-semana"


def _maestro() -> Maestro:
    return Maestro(guardrails=GuardrailsFake(), research=None, analysis=AgenteAnalysis(),
                   validation=AgenteValidation(), communication=None, justificar=False)


def _repo(horas: float = 6) -> RepositorioEstudanteMemoria:
    repo = RepositorioEstudanteMemoria()
    service.salvar_onboarding(repo, EST, EntradaOnboardingIn(
        cronotipo="vespertino", sono=HorarioSono(inicio=time(23), fim=time(7)), semana_inicio=SEGUNDA))
    repo.registrar_checkin(RegistroCheckIn(estudante_id=EST, data_referencia=SEGUNDA,
                                           checkin=CheckIn(energia=4, horas_sono=8, estresse=2), indice_capacidade=0.8))
    repo.salvar_materiais(EST, [Material(id="m1", disciplina="Cálculo", titulo="Integrais", carga="alta",
                                         horas_estimadas=horas, dificuldade=3)])
    return repo


def test_onboarding_nao_cria_checkin_que_o_estudante_nao_fez():
    repo = RepositorioEstudanteMemoria()
    service.salvar_onboarding(repo, EST, EntradaOnboardingIn(
        cronotipo="matutino", sono=HorarioSono(), semana_inicio=SEGUNDA))
    assert repo.listar_checkins(EST) == []


def test_refazer_o_onboarding_preserva_o_checkin_da_segunda():
    repo = _repo()
    service.salvar_onboarding(repo, EST, EntradaOnboardingIn(
        cronotipo="noturno", sono=HorarioSono(), semana_inicio=SEGUNDA))
    assert [c.checkin.energia for c in repo.listar_checkins(EST)] == [4]


def test_plano_pedido_na_quinta_nao_marca_dia_nem_hora_que_ja_passou():
    agora = datetime.combine(QUINTA, time(15, 10))
    plano = service.gerar_plano(_repo(), EST, PlanoIn(semana_inicio=SEGUNDA), maestro=_maestro(), agora=agora)
    blocos = plano.proposta.blocos
    assert plano.aprovado and blocos
    assert all((b.dia, b.inicio) >= (QUINTA, time(15, 30)) for b in blocos)


def test_plano_da_semana_seguinte_usa_a_semana_inteira():
    agora = datetime.combine(SEGUNDA - timedelta(days=4), time(15))
    plano = service.gerar_plano(_repo(), EST, PlanoIn(semana_inicio=SEGUNDA), maestro=_maestro(), agora=agora)
    assert min(b.dia for b in plano.proposta.blocos) == SEGUNDA


def test_semana_sem_horario_restante_explica_em_vez_de_mostrar_lista_vazia():
    agora = datetime.combine(SEGUNDA + timedelta(days=6), time(23, 50))
    plano = service.gerar_plano(_repo(), EST, PlanoIn(semana_inicio=SEGUNDA), maestro=_maestro(), agora=agora)
    assert plano.proposta.blocos == []
    assert plano.mensagem.markdown == SEM_BLOCOS + "\n\nFaltam 360 min de foco para cobrir a demanda desta semana."


def _plano_confirmado(repo):
    inicio = datetime.combine(SEGUNDA, time(0))
    proposta = service.gerar_plano(repo, EST, PlanoIn(semana_inicio=SEGUNDA), maestro=_maestro(), agora=inicio).proposta
    service.confirmar_plano(repo, EST, ConfirmarPlanoIn(proposta=proposta))
    return proposta


def test_recalculo_por_checkin_desconta_o_que_ja_foi_estudado():
    repo = _repo(horas=12)
    atual = _plano_confirmado(repo)
    out = service.recalcular_plano(repo, EST, RecalcularIn(motivo="checkin", semana_inicio=SEGUNDA),
                                   maestro=_maestro(), hoje=QUINTA)
    blocos = out.plano.proposta.blocos
    feito = sum(b.foco_min for b in atual.blocos if b.dia < QUINTA)
    assert feito > 0 and all(b.dia >= QUINTA for b in blocos)
    inteiro = service.gerar_plano(repo, EST, PlanoIn(semana_inicio=SEGUNDA), maestro=_maestro(),
                                  agora=datetime.combine(QUINTA, time(0))).proposta
    assert sum(b.foco_min for b in blocos) + out.plano.proposta.deficit_min <= (
        sum(b.foco_min for b in inteiro.blocos) + inteiro.deficit_min)


def test_trocar_o_plano_no_meio_da_semana_mantem_as_sessoes_passadas():
    repo = _repo(horas=12)
    atual = _plano_confirmado(repo)
    nova = service.recalcular_plano(repo, EST, RecalcularIn(motivo="checkin", semana_inicio=SEGUNDA),
                                    maestro=_maestro(), hoje=QUINTA).plano.proposta
    juntas = service._manter_sessoes_passadas(repo, EST, nova, QUINTA)
    passadas = [(b.dia, b.inicio) for b in atual.blocos if b.dia < QUINTA]
    assert [(b.dia, b.inicio) for b in juntas.blocos if b.dia < QUINTA] == passadas
    assert len({b.id for b in juntas.blocos}) == len(juntas.blocos)


def _concluir(repo, bloco):
    return service.concluir_sessao(repo, EST, SessaoConcluirIn(
        material_id=bloco.material_id, dia=bloco.dia, minutos_estudados=bloco.foco_min, planejado_min=bloco.foco_min,
        bloco_ocorrencia_id=bloco.bloco_ocorrencia_id))


def test_adiar_uma_sessao_futura_libera_o_horario_dela():
    repo = _repo(horas=6)
    adiada = next(b for b in _plano_confirmado(repo).blocos if b.dia >= QUINTA)
    out = service.recalcular_plano(
        repo, EST, RecalcularIn(motivo="sessoes_nao_cumpridas", sessoes_nao_cumpridas=[adiada.id], semana_inicio=SEGUNDA),
        maestro=_maestro(), hoje=QUINTA)
    assert out.mudou
    assert not any(b.dia == adiada.dia and b.inicio < adiada.fim and adiada.inicio < b.fim
                   for b in out.plano.proposta.blocos)


def test_sessao_concluida_hoje_continua_no_plano_depois_do_recalculo():
    repo = _repo(horas=12)
    atual = _plano_confirmado(repo)
    feita = next(b for b in atual.blocos if b.dia == QUINTA)
    _concluir(repo, feita)
    out = service.recalcular_plano(repo, EST, RecalcularIn(motivo="checkin", semana_inicio=SEGUNDA),
                                   maestro=_maestro(), hoje=QUINTA)
    nova = out.plano.proposta
    assert feita.bloco_ocorrencia_id not in {b.bloco_ocorrencia_id for b in nova.blocos}
    juntas = service._manter_sessoes_passadas(repo, EST, nova, QUINTA).blocos
    assert feita.bloco_ocorrencia_id in {b.bloco_ocorrencia_id for b in juntas}
    assert juntas == sorted(juntas, key=lambda b: (b.dia, b.inicio))


def test_recalculo_sem_diferenca_avisa_que_nada_mudou():
    repo = _repo(horas=6)
    _plano_confirmado(repo)
    out = service.recalcular_plano(repo, EST, RecalcularIn(motivo="checkin", semana_inicio=SEGUNDA),
                                   maestro=_maestro(), hoje=SEGUNDA)
    assert out.mudou is False


def test_concluir_o_mesmo_bloco_duas_vezes_nao_duplica_o_historico():
    repo = _repo()
    bloco = _plano_confirmado(repo).blocos[0]
    assert _concluir(repo, bloco).id == _concluir(repo, bloco).id
    assert len(repo.listar_historico_estudo(EST)) == 1


def test_refeicao_dentro_do_sono_e_recusada():
    with pytest.raises(ValidationError, match="almoço"):
        EntradaOnboardingIn(cronotipo="matutino", sono=HorarioSono(), refeicoes=RefeicoesIn(almoco=time(3)))
    # O café só conta quando o estudante pediu para reservá-lo
    EntradaOnboardingIn(cronotipo="noturno", sono=HorarioSono(inicio=time(2), fim=time(10)))


def test_humor_nao_informado_nao_chega_ao_mentor():
    from fakes import ResearchFake

    ctx = ResearchFake("matutino").montar_contexto("est-1", SEGUNDA)
    checkin = escalas_para_communication(ctx.model_copy(update={"humor": None}), {"fadiga": 2})
    assert checkin.humor is None and "humor" not in formatar_checkin(checkin)
    assert escolher_tom(checkin) in {"acolhedor", "equilibrado"}


@pytest.mark.parametrize(("trecho", "horas"), [
    ("Estimativa: 6h de estudo", 6.0),
    ("Tempo estimado de dedicação: 4,5 horas", 4.5),
    ("Estudo estimado em 4.5h", 4.5),
    ("Prova dia 10/12 das 14h às 16h", None),
    ("Carga horária 60h", None),
    ("Estudar 2h por dia", None),
    ("Estudo: 3h de teoria e 5h de exercícios", None),
])
def test_horas_escritas_no_trecho(trecho, horas):
    assert horas_do_trecho(trecho) == horas


@pytest.mark.parametrize("pausa,concluida", [(5, True), (15, True), (0, True), (15, False)])
def test_recalculo_reserva_pausa_apenas_da_sessao_concluida(pausa, concluida):
    repo = _repo(horas=12)
    atual = _plano_confirmado(repo)
    # O primeiro horário de pico é às 15h, exatamente quando acaba o foco anterior.
    bloco = next(b for b in atual.blocos if b.dia == QUINTA)
    bloco.inicio, bloco.fim = time(14, 30), time(15)
    bloco.foco_min, bloco.pausa_min = 30, pausa
    bloco.bloco_ocorrencia_id = gerar_bloco_ocorrencia_id(EST, bloco.dia, bloco.inicio, bloco.fim, bloco.material_id)
    repo.salvar_plano_confirmado(atual)
    if concluida:
        _concluir(repo, bloco)
    dados = RecalcularIn(semana_inicio=SEGUNDA, motivo="checkin" if concluida else "sessoes_nao_cumpridas",
                         sessoes_nao_cumpridas=[] if concluida else [bloco.id])
    out = service.recalcular_plano(repo, EST, dados, maestro=_maestro(), hoje=QUINTA)
    inicio = min(b.inicio for b in out.plano.proposta.blocos if b.dia == QUINTA)
    if concluida and pausa:
        assert inicio >= time(15, pausa)
    else:
        assert inicio == time(15)


def test_recalculo_com_pausa_maior_sem_reduzir_sessoes():
    from types import SimpleNamespace

    atual = _plano_confirmado(_repo())
    nova = atual.model_copy(update={"blocos": [
        b.model_copy(update={"pausa_min": b.pausa_min + 5}) for b in atual.blocos
    ]})
    mudancas = service.descrever_mudancas(
        atual, nova, motivo="checkin", n_perdidas=0, diretiva=SimpleNamespace(rota="reducao_danos"),
    )
    assert service.SEM_MUDANCA not in mudancas
    assert any("pausas" in m and "min" in m for m in mudancas)
    assert not any("menos blocos" in m or "check-in" in m for m in mudancas)


def test_sem_registro_nao_atribui_ao_estudante_os_sinais_padrao(monkeypatch):
    from app.modules.agentes.maestro import CommunicationReal

    repo = _repo()
    monkeypatch.setattr(repo, "obter_ultimo_checkin", lambda *_: None)
    maestro = _maestro()
    maestro.communication = CommunicationReal()
    plano = service.gerar_plano(
        repo, EST, PlanoIn(semana_inicio=SEGUNDA, pedido="Como encaixo integrais no meio dessa correria?"),
        maestro=maestro, agora=datetime.combine(SEGUNDA, time(7)),
    )
    assert plano.aprovado and plano.proposta.blocos
    assert "Não há check-in para este planejamento" in plano.mensagem.markdown
    assert plano.rastro[-1].acao == "mensagem sem check-in"
