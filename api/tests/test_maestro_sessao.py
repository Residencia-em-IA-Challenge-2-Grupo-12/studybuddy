"""Sessão da conversa ([1.1]), classificador de intenção ([1.3]) e check-in matinal agendado ([1.4])."""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core import modelos_llm
from app.core.config import settings
from app.dependencias import get_repositorio_estudante
from app.main import app
from app.modules.agentes import intencao
from app.modules.agentes.contratos import CheckIn, ContextoEstudante, DiretivaMaestro, Material, PropostaGrade
from app.modules.agentes.maestro import Maestro, evento_checkin_matinal
from app.modules.assistente import service as assistente
from app.modules.assistente.schemas import RespostaOut
from app.modules.estudante.modelos import HorarioSono, PerfilEstudante, RegistroCheckIn
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg
from app.modules.maestro import service
from app.modules.maestro.agendador import AgendadorCheckin, dia_do_disparo
from app.modules.maestro.notificacoes import Alvo, RepositorioNotificacoesMemoria, criar_repositorio_notificacoes
from app.modules.maestro.sessao import criar_repositorio_sessao

URL_PG = os.environ.get("RAG_TEST_DATABASE_URL", "")
FIXTURES = Path(__file__).parent / "fixtures"
PROPOSTA = PropostaGrade.model_validate_json(
    next((FIXTURES / "proposta").glob("*valida*.json")).read_text(encoding="utf-8"))
DIRETIVA = DiretivaMaestro(intencao="planejar", rota="planejar")


@pytest.fixture(params=["memoria", "postgres"])
def estudantes(request):
    if request.param == "memoria":
        return RepositorioEstudanteMemoria()
    if not URL_PG:
        pytest.skip("requer Postgres com as migrações aplicadas (RAG_TEST_DATABASE_URL)")
    return RepositorioEstudantePg(URL_PG)


@pytest.fixture
def est(estudantes):
    estudante_id = f"maestro-{uuid.uuid4().hex[:10]}"
    yield estudante_id
    estudantes.excluir_estudante(estudante_id)


# ---------------------------------------------------------------- Repositório da sessão
def test_sessao_guarda_conversa_intencao_plano_e_iteracoes(estudantes, est):
    sessoes = criar_repositorio_sessao(estudantes)
    sessao = sessoes.criar(est)
    sessoes.registrar_turno(est, sessao.sessao_id, "e aí?", "olá", {"x": 1}, DIRETIVA)
    sessoes.registrar_plano(est, sessao.sessao_id, DiretivaMaestro(intencao="reajustar", rota="reajustar"), PROPOSTA, 2)
    sessoes.registrar_plano(est, sessao.sessao_id, DIRETIVA, None, 3)  # reprovado: o último aprovado continua

    lida = sessoes.obter(est, sessao.sessao_id)
    assert [(m.papel, m.texto) for m in lida.mensagens] == [("estudante", "e aí?"), ("maestro", "olá")]
    assert lida.mensagens[1].dados == {"x": 1}
    assert (lida.ultima_intencao, lida.iteracoes) == ("planejar", 3)
    assert lida.ultima_proposta == PROPOSTA


def test_sessao_mais_recente_e_a_ultima_usada(estudantes, est):
    sessoes = criar_repositorio_sessao(estudantes)
    assert sessoes.mais_recente(est) is None
    primeira, segunda = sessoes.criar(est), sessoes.criar(est)
    assert sessoes.mais_recente(est).sessao_id == segunda.sessao_id
    sessoes.registrar_turno(est, primeira.sessao_id, "oi", "olá", None, None)
    assert sessoes.mais_recente(est).sessao_id == primeira.sessao_id


def test_sessao_de_um_estudante_nao_aparece_para_outro(estudantes, est):
    sessoes = criar_repositorio_sessao(estudantes)
    sessao = sessoes.criar(est)
    assert sessoes.obter(f"{est}-outro", sessao.sessao_id) is None


def test_exclusao_lgpd_leva_conversa_e_notificacoes(estudantes, est):
    sessoes, avisos = criar_repositorio_sessao(estudantes), criar_repositorio_notificacoes(estudantes)
    sessao = sessoes.criar(est)
    sessoes.registrar_turno(est, sessao.sessao_id, "oi", "olá", None, None)
    avisos.criar(est, date(2026, 12, 1), "check-in", "bom dia")
    estudantes.excluir_estudante(est)
    assert sessoes.mais_recente(est) is None and avisos.pendentes(est, date(2026, 12, 1)) == []
    assert estudantes.contar_dados_do_estudante(est) == 0


@pytest.mark.skipif(not URL_PG, reason="requer Postgres")
def test_sessao_sobrevive_ao_restart():
    """Outro objeto, outra conexão: é o que um container novo enxerga."""
    estudante_id = f"maestro-{uuid.uuid4().hex[:10]}"
    sessao = criar_repositorio_sessao(RepositorioEstudantePg(URL_PG)).criar(estudante_id)
    depois = RepositorioEstudantePg(URL_PG)
    assert criar_repositorio_sessao(depois).mais_recente(estudante_id).sessao_id == sessao.sessao_id
    depois.excluir_estudante(estudante_id)


# ---------------------------------------------------------------- Conversa
@pytest.mark.parametrize(("pergunta", "continua"), [
    ("E à noite?", True), ("me dá um exemplo disso", True), ("Por quê?", True),
    ("O que é repetição espaçada?", False),
    ("Como faço para estudar cálculo e física na mesma semana sem deixar isso virar uma correria enorme?", False),
])
def test_so_a_continuacao_curta_leva_a_pergunta_anterior(pergunta, continua):
    assert (service.com_contexto(pergunta, "Como revisar cálculo?") != pergunta) is continua
    assert service.com_contexto(pergunta, None) == pergunta


def _resposta(pergunta: str, permitido: bool = True) -> RespostaOut:
    return RespostaOut(pipeline="classico", pergunta=pergunta, resposta=f"sobre: {pergunta}", fontes=[], d1=0.5,
                       barrada_pelo_porteiro=False, chamadas_llm=1, diagnostico=None, verificacao=None,
                       veredito={"permitido": permitido}, latencia_s=0.1, rastro=[])


@pytest.fixture
def cliente(monkeypatch):
    repo = RepositorioEstudanteMemoria()
    vistas: list[str] = []

    def responder(pergunta, *_, **__):
        vistas.append(pergunta)
        return _resposta(pergunta, permitido="proibida" not in pergunta)

    monkeypatch.setattr(assistente, "responder", responder)
    app.dependency_overrides[get_repositorio_estudante] = lambda: repo
    yield TestClient(app), repo, vistas
    app.dependency_overrides.pop(get_repositorio_estudante)


def test_conversa_continua_na_mesma_sessao_e_volta_ao_reabrir(cliente):
    client, _, vistas = cliente
    r1 = client.post("/assistente/perguntar", json={"pergunta": "Como revisar cálculo?"}).json()
    r2 = client.post("/assistente/perguntar", json={"pergunta": "E à noite?", "sessao_id": r1["sessao_id"]}).json()
    assert r2["sessao_id"] == r1["sessao_id"] and r2["pergunta"] == "E à noite?"
    assert vistas[1] == "Como revisar cálculo?\nE à noite?"

    atual = client.get("/maestro/sessoes/atual").json()
    assert atual["sessao_id"] == r1["sessao_id"] and atual["ultima_intencao"]
    assert [m["texto"] for m in atual["mensagens"] if m["papel"] == "estudante"] == ["Como revisar cálculo?", "E à noite?"]
    assert atual["mensagens"][1]["dados"]["resposta"] == "sobre: Como revisar cálculo?"


def test_mensagem_bloqueada_nao_fica_guardada(cliente):
    client, _, _ = cliente
    r = client.post("/assistente/perguntar", json={"pergunta": "coisa proibida"}).json()
    assert r["sessao_id"] and client.get("/maestro/sessoes/atual").json()["mensagens"] == []


def test_pergunta_sobre_o_cadastro_responde_pelo_banco(cliente):
    client, repo, vistas = cliente
    ontem, depois = date.today() - timedelta(days=1), date.today() + timedelta(days=5)
    repo.salvar_materiais("estudante_padrao", [
        Material(id=i, disciplina="Cálculo", titulo=t, carga="alta", horas_estimadas=2, dificuldade=3, prazo=p)
        for i, t, p in (("a", "Derivadas", depois), ("b", "Limites", ontem), ("c", "Séries", None))])
    r = client.post("/assistente/perguntar",
                    json={"pergunta": "Quais materiais eu cadastrei e qual vence primeiro?"}).json()
    assert vistas == [] and r["chamadas_llm"] == 0 and r["origem_fonte"] == "cadastro_estudante"
    assert "vence primeiro é **Derivadas**" in r["resposta"] and "(vencido)" in r["resposta"]


def test_pergunta_de_conteudo_continua_indo_para_o_assistente(cliente):
    client, _, vistas = cliente
    client.post("/assistente/perguntar", json={"pergunta": "O que o material de cálculo diz sobre limites?"})
    assert len(vistas) == 1


# ---------------------------------------------------------------- Intenção
class _LLM:
    def __init__(self, conteudo):
        self.conteudo = conteudo

    def invoke(self, _):
        if isinstance(self.conteudo, Exception):
            raise self.conteudo
        return SimpleNamespace(content=self.conteudo)


def _com_llm(monkeypatch, conteudo):
    monkeypatch.setattr(settings, "maestro_intencao_llm", True)
    monkeypatch.setattr(modelos_llm, "maestro", lambda: _LLM(conteudo))


def test_classificador_usa_o_modelo_e_corrige_rota_incoerente(monkeypatch):
    _com_llm(monkeypatch, json.dumps({"intencao": "tirar_duvida", "rota": "planejar"}))
    saida = intencao.classificar("o que é pomodoro?")
    assert saida.usou_llm and saida.diretiva.rota == "explicar"


@pytest.mark.parametrize("falha", ["não é json", '{"intencao": "outra", "rota": "planejar"}', ConnectionError("fora")])
def test_classificador_cai_nas_regras(monkeypatch, falha):
    _com_llm(monkeypatch, falha)
    saida = intencao.classificar("monta minha semana de estudos")
    assert not saida.usou_llm and saida.motivo_fallback
    assert (saida.diretiva.intencao, saida.diretiva.rota) == ("planejar", "planejar")


@pytest.mark.parametrize(("pedido", "rota"), [
    ("Estou exausto e quase não dormi, ajuste meu plano para eu conseguir descansar.", "reducao_danos"),
    ("Dormi 3 horas. Refaz minha semana?", "reducao_danos"),
    ("Não aguento mais, estou exausta, muda meu plano", "reducao_danos"),
    ("Mude meu plano, não quero ficar exausto de novo", "reajustar"),
    ("Reorganiza a semana para evitar burnout", "reajustar"),
    ("Não estou esgotada, só perdi a sessão de ontem", "reajustar"),
    ("Não dormi bem, remarca a sessão de hoje", "reajustar"),
    ("Estou no limite do prazo, remarca a sessão de hoje", "reajustar"),
    ("Estou meio cansado, remarca a sessão de hoje", "reajustar"),
])
def test_exaustao_escrita_vale_mesmo_quando_o_modelo_nao_percebe(monkeypatch, pedido, rota):
    _com_llm(monkeypatch, json.dumps({"intencao": "reajustar", "rota": "reajustar"}))
    saida = intencao.classificar(pedido)
    assert saida.usou_llm and (saida.diretiva.intencao, saida.diretiva.rota) == ("reajustar", rota)


def test_exaustao_nao_muda_a_rota_de_uma_duvida(monkeypatch):
    _com_llm(monkeypatch, json.dumps({"intencao": "tirar_duvida", "rota": "explicar"}))
    assert intencao.classificar("Como estudar quando estou exausto?").diretiva.rota == "explicar"


@pytest.mark.parametrize(("pedido", "rota"), [
    ("virei a noite, monta uma semana leve", "reducao_danos"), ("monta minha semana", "planejar")])
def test_pedido_escrito_decide_a_rota_do_plano(pedido, rota):
    from fakes import AnalysisFake, GuardrailsFake, ResearchFake, ValidationFake

    m = Maestro(guardrails=GuardrailsFake(), research=ResearchFake(), analysis=AnalysisFake(proposta="valida"),
                validation=ValidationFake(), justificar=False, classificador=intencao.classificar)
    r = m.planejar("est-1", date(2026, 11, 30), pedido=pedido)
    assert r.diretiva.rota == rota and r.intencao


# ---------------------------------------------------------------- Agendador
def _perfil_da_fixture(estudante_id: str) -> PerfilEstudante:
    """Cronotipo da fixture da [0.2]; acorda às 6h30."""
    ctx = ContextoEstudante.model_validate_json((FIXTURES / "contexto" / "matutino.json").read_text(encoding="utf-8"))
    return PerfilEstudante(estudante_id=estudante_id, cronotipo=ctx.cronotipo, sono=HorarioSono(fim=time(6, 30)))


@pytest.mark.parametrize(("fuso", "utc"), [
    ("America/Sao_Paulo", (9, 30)), ("America/Manaus", (10, 30)), ("America/Rio_Branco", (11, 30)),
    ("America/Noronha", (8, 30)), ("Europe/Lisbon", (6, 30)),
])
def test_dispara_na_hora_de_acordar_de_cada_fuso(fuso, utc):
    estudantes = RepositorioEstudanteMemoria()
    estudantes.salvar_perfil(_perfil_da_fixture("est-1"))
    avisos = RepositorioNotificacoesMemoria(estudantes, {"est-1": fuso})
    relogio = SimpleNamespace(agora=datetime(2026, 12, 1, *utc, tzinfo=timezone.utc) - timedelta(minutes=1))
    agendador = AgendadorCheckin(lambda: avisos, lambda: relogio.agora)

    assert agendador.disparar() == 0
    relogio.agora += timedelta(minutes=1)
    assert agendador.disparar() == 1
    relogio.agora += timedelta(minutes=1)
    assert agendador.disparar() == 0  # um por dia
    relogio.agora += timedelta(days=1)
    assert agendador.disparar() == 1
    [aviso] = service.notificacoes_pendentes(avisos, "est-1", relogio.agora)
    assert aviso.intencao == "check-in" == evento_checkin_matinal()[0].intencao
    assert aviso.data_referencia == date(2026, 12, 2)


def test_janela_do_disparo():
    alvo = Alvo("est-1", time(23, 0), "America/Sao_Paulo")
    noite = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc)  # 23h do dia 1º em São Paulo
    assert dia_do_disparo(alvo, noite) == date(2026, 12, 1)
    assert dia_do_disparo(alvo, noite + timedelta(hours=2)) == date(2026, 12, 1)  # já é 1h do dia 2
    assert dia_do_disparo(alvo, noite + timedelta(hours=4)) is None


def test_quem_ja_fez_o_checkin_nao_e_avisado_e_o_aviso_some_depois_dele(estudantes, est):
    avisos, dia = criar_repositorio_notificacoes(estudantes), date(2026, 12, 1)
    assert avisos.criar(est, dia, "check-in", "bom dia") and not avisos.criar(est, dia, "check-in", "bom dia")
    assert len(avisos.pendentes(est, dia)) == 1 and avisos.pendentes(est, dia + timedelta(days=1)) == []
    estudantes.registrar_checkin(RegistroCheckIn(
        estudante_id=est, data_referencia=dia, checkin=CheckIn(energia=3, horas_sono=7, estresse=2),
        indice_capacidade=0.5))
    assert avisos.tem_checkin(est, dia) and avisos.pendentes(est, dia) == []


def test_sem_resposta_o_plano_continua_igual():
    estudantes = RepositorioEstudanteMemoria()
    estudantes.salvar_perfil(_perfil_da_fixture("est-1"))
    estudantes.salvar_plano_confirmado(PROPOSTA.model_copy(update={"estudante_id": "est-1"}))
    antes = estudantes.listar_planos_confirmados("est-1")
    avisos = RepositorioNotificacoesMemoria(estudantes)
    AgendadorCheckin(lambda: avisos, lambda: datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)).disparar()
    assert estudantes.listar_planos_confirmados("est-1") == antes


def test_rota_de_notificacoes_e_so_do_titular(cliente):
    client, repo, _ = cliente
    from app.dependencias import get_repositorio_notificacoes

    avisos = get_repositorio_notificacoes(repo)
    avisos.criar("estudante_padrao", service.hoje_no_fuso("America/Sao_Paulo", datetime.now(timezone.utc)),
                 "check-in", "bom dia")
    url = "/estudantes/estudante_padrao/notificacoes"
    [aviso] = client.get(url).json()
    assert client.get("/estudantes/outro/notificacoes").status_code == 404
    assert client.post(f"{url}/{aviso['id']}/lida").status_code == 204
    assert client.get(url).json() == []
    assert client.post(f"{url}/inexistente/lida").status_code == 404


@pytest.mark.skipif(not URL_PG, reason="requer Postgres")
def test_agendador_le_os_alvos_do_postgres_sem_furar_o_rls():
    import psycopg

    estudante_id = f"maestro-{uuid.uuid4().hex[:10]}"
    estudantes = RepositorioEstudantePg(URL_PG)
    with psycopg.connect(URL_PG) as conn:
        conn.execute("""INSERT INTO app.contas (estudante_id, email, senha_hash, senha_sal, lgpd_pendente, criado_em)
                        VALUES (%s, %s, 'x', 'x', true, now()::text)""", (estudante_id, f"{estudante_id}@exemplo.org"))
    try:
        estudantes.salvar_perfil(_perfil_da_fixture(estudante_id))
        avisos = criar_repositorio_notificacoes(estudantes)
        assert Alvo(estudante_id, time(6, 30), "America/Sao_Paulo") in avisos.alvos()
        agora = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
        AgendadorCheckin(lambda: avisos, lambda: agora).disparar()
        assert len(service.notificacoes_pendentes(avisos, estudante_id, agora)) == 1
        with psycopg.connect(URL_PG) as conn:
            conn.execute("UPDATE app.contas SET consentimento_revogado_em = now()::text WHERE estudante_id = %s",
                         (estudante_id,))
        assert estudante_id not in {a.estudante_id for a in avisos.alvos()}
    finally:
        estudantes.excluir_estudante(estudante_id)
        with psycopg.connect(URL_PG) as conn:
            conn.execute("DELETE FROM app.contas WHERE estudante_id = %s", (estudante_id,))
