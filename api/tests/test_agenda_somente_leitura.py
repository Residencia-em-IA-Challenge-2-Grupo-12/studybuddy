"""Testes da integração Google Calendar somente leitura (ADR-0007, RNF09, P-07).

Critérios de aceite cobertos:
  1. Teste com `AgendaFake`: eventos lidos da semana viram blocos `ocupados` (e não recebem blocos de estudo).
  2. Nenhuma chamada de escrita (`POST`/`PUT`/`PATCH`/`DELETE`) é feita à API do Google Calendar,
     inclusive ao confirmar o plano (`POST /fluxo/confirmar` salva apenas no banco do produto).
  3. OAuth restrito ao escopo `calendar.readonly`; token do Google fica só em `.env`/banco, nunca em logs,
     respostas HTTP ou prompts.
"""

from __future__ import annotations

import logging
import urllib.parse
from datetime import date, time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.modules.agentes.analysis import AgenteAnalysis
from app.modules.agentes.contratos import Janela, Material, ProvedorAgenda
from app.modules.agentes.research import AgenteResearch, ErroAgenda, montar_prompt_research
from app.infra.google_agenda import GoogleCalendarProvedor, montar_url_oauth_google
from fakes import AgendaFake
from app.modules.estudante.modelos import GOOGLE_CALENDAR_SCOPE_READONLY
from app.modules.estudante.modelos import CredencialAgenda, PerfilEstudante
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.agentes.validation import AgenteValidation
from app.modules.fluxo import estado_oauth, service as fluxo_service
from app.dependencias import get_oauth_token_client, get_provedor_agenda, get_repositorio_estudante


@pytest.fixture
def repo_memoria() -> RepositorioEstudante:
    return RepositorioEstudanteMemoria()


@pytest.fixture
def cliente(repo_memoria: RepositorioEstudante):
    app.dependency_overrides[get_repositorio_estudante] = lambda: repo_memoria
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_repositorio_estudante, None)
        app.dependency_overrides.pop(get_provedor_agenda, None)
        app.dependency_overrides.pop(get_oauth_token_client, None)


def _sobrepoe(a_ini: time, a_fim: time, b_ini: time, b_fim: time) -> bool:
    return a_ini < b_fim and b_ini < a_fim


# ==============================================================================
# 1. AgendaFake: eventos lidos viram ocupados (e Analysis/Validation respeitam)
# ==============================================================================
def test_agenda_fake_eventos_semana_viram_ocupados_e_nao_recebem_estudo(
    cliente: TestClient,
    repo_memoria: RepositorioEstudante,
):
    semana = date(2026, 11, 30)  # segunda-feira
    eventos_semana = [
        {
            "id": "evt-seg-reuniao",
            "summary": "Reunião de Pesquisa",
            "status": "confirmed",
            "start": {"dateTime": "2026-11-30T09:00:00-03:00"},
            "end": {"dateTime": "2026-11-30T11:00:00-03:00"},
        },
        {
            "id": "evt-qua-lab",
            "summary": "Laboratório",
            "status": "confirmed",
            "start": {"dateTime": "2026-12-02T14:00:00-03:00"},
            "end": {"dateTime": "2026-12-02T16:30:00-03:00"},
        },
        {
            "id": "evt-cancelado",
            "summary": "Evento Cancelado",
            "status": "cancelled",
            "start": {"dateTime": "2026-12-01T10:00:00-03:00"},
            "end": {"dateTime": "2026-12-01T11:00:00-03:00"},
        },
    ]
    agenda_fake = AgendaFake(
        eventos_google=eventos_semana,
        expediente_estudo=(time(7, 0), time(18, 0)),
    )
    app.dependency_overrides[get_provedor_agenda] = lambda: agenda_fake

    resp_ctx = cliente.post(
        "/fluxo/contexto",
        json={
            "cronotipo": "matutino",
            "sono": {"inicio": "22:30", "fim": "06:30"},
            "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
            "agendaConectada": True,
            "semana_inicio": semana.isoformat(),
        },
    )
    assert resp_ctx.status_code == 200
    dados = resp_ctx.json()

    ocupados = [Janela.model_validate(j) for j in dados["ocupados"]]
    assert Janela(dia=date(2026, 11, 30), inicio=time(9, 0), fim=time(11, 0)) in ocupados
    assert Janela(dia=date(2026, 12, 2), inicio=time(14, 0), fim=time(16, 30)) in ocupados
    assert all(j.dia != date(2026, 12, 1) for j in ocupados)

    # Garantir que os eventos lidos via AgendaFake foram recortados das janelas livres
    livres = [Janela.model_validate(j) for j in dados["livres"]]
    for livre in livres:
        for ocupado in ocupados:
            if livre.dia == ocupado.dia:
                assert not _sobrepoe(livre.inicio, livre.fim, ocupado.inicio, ocupado.fim)

    # Cadastrar materiais e rodar Analysis + Validation: nenhum bloco de estudo pode invadir os eventos lidos
    repo_memoria.salvar_materiais(
        "estudante_padrao",
        [
            Material(
                id="m-calc",
                disciplina="Cálculo II",
                titulo="Integrais Múltiplas",
                carga="alta",
                horas_estimadas=4.0,
                dificuldade=5,
                prazo=date(2026, 12, 4),
            ),
            Material(
                id="m-ed",
                disciplina="Estruturas de Dados",
                titulo="Grafos",
                carga="baixa",
                horas_estimadas=3.0,
                dificuldade=3,
                prazo=date(2026, 12, 5),
            ),
        ],
    )
    research = AgenteResearch(repositorio=repo_memoria, provedor_agenda=agenda_fake)
    ctx = research.montar_contexto(estudante_id="estudante_padrao", semana_inicio=semana, persistir=False)
    proposta = AgenteAnalysis().propor(ctx)
    assert proposta.blocos

    for bloco in proposta.blocos:
        for ocupado in ocupados:
            if bloco.dia == ocupado.dia:
                assert not _sobrepoe(bloco.inicio, bloco.fim, ocupado.inicio, ocupado.fim)

    validacao = AgenteValidation(provedor_agenda=agenda_fake).validar(proposta, ctx)
    assert validacao.status == "APROVADO"


# ==============================================================================
# 2. Nenhuma chamada de escrita à API do Google Calendar (ADR-0007)
# ==============================================================================
def test_provedor_agenda_nao_expoe_escrita():
    assert "gravar_blocos" not in ProvedorAgenda.__dict__
    assert not hasattr(AgendaFake, "gravar_blocos")
    assert not hasattr(GoogleCalendarProvedor, "gravar_blocos")
    assert not hasattr(AgenteResearch, "sincronizar_agenda")


def test_confirmar_plano_salva_apenas_no_produto_sem_escrita_no_google(
    cliente: TestClient,
    repo_memoria: RepositorioEstudante,
):
    chamadas_google: list[tuple[str, str, dict[str, Any] | None]] = []

    def http_spy(
        metodo: str,
        url: str,
        corpo: dict[str, Any] | None,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        chamadas_google.append((metodo, url, corpo))
        if metodo != "GET":
            raise AssertionError(f"Chamada de escrita indevida à API do Google: {metodo} {url}")
        return {
            "items": [
                {
                    "id": "evt-1",
                    "summary": "Aula",
                    "status": "confirmed",
                    "start": {"dateTime": "2026-11-30T10:00:00-03:00"},
                    "end": {"dateTime": "2026-11-30T11:00:00-03:00"},
                }
            ]
        }

    provedor = GoogleCalendarProvedor(
        calendar_id="primary",
        access_token="ya29.token-super-secreto",
        http_client=http_spy,
    )
    app.dependency_overrides[get_provedor_agenda] = lambda: provedor

    semana = date(2026, 11, 30)
    assert cliente.post(
        "/fluxo/contexto",
        json={
            "cronotipo": "matutino",
            "sono": {"inicio": "22:00", "fim": "06:00"},
            "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
            "agendaConectada": True,
            "semana_inicio": semana.isoformat(),
        },
    ).status_code == 200

    assert cliente.post(
        "/fluxo/materiais/itens",
        json={
            "id": "m-alg",
            "disciplina": "Álgebra Linear",
            "titulo": "Autovalores",
            "carga": "alta",
            "horas_estimadas": 2.0,
            "dificuldade": 4,
            "prazo": "2026-12-04",
        },
    ).status_code == 201

    chamadas_antes_confirmar = len(chamadas_google)
    resp_conf = cliente.post("/fluxo/confirmar", json={"semana_inicio": semana.isoformat()})
    assert resp_conf.status_code == 200
    corpo = resp_conf.json()
    assert corpo["confirmado"] is True
    assert corpo["destino"] == "produto"
    assert corpo["escrito_no_google_calendar"] is False
    assert corpo["semana_inicio"] == semana.isoformat()
    assert corpo["blocos_salvos"] > 0

    # Todas as chamadas feitas à API do Google foram estritamente GET (zero escrita)
    assert chamadas_google
    assert all(metodo == "GET" for metodo, _, _ in chamadas_google)
    assert all(payload is None for _, _, payload in chamadas_google)
    assert len(chamadas_google) >= chamadas_antes_confirmar

    # Plano confirmado recuperável diretamente do banco do produto
    resp_get = cliente.get("/fluxo/plano/confirmado", params={"semana_inicio": semana.isoformat()})
    assert resp_get.status_code == 200
    salvo = resp_get.json()
    assert salvo["estudante_id"] == "estudante_padrao"
    assert salvo["semana_inicio"] == semana.isoformat()
    assert len(salvo["proposta"]["blocos"]) == corpo["blocos_salvos"]


def test_confirmar_plano_com_proposta_explicita_nao_chama_google_calendar(cliente: TestClient):
    chamadas_google: list[str] = []

    def http_spy(metodo: str, url: str, corpo, headers):
        chamadas_google.append(metodo)
        return {"items": []}

    provedor = GoogleCalendarProvedor(access_token="ya29.segredo", http_client=http_spy)
    app.dependency_overrides[get_provedor_agenda] = lambda: provedor

    proposta = {
        "estudante_id": "estudante_padrao",
        "semana_inicio": "2026-11-30",
        "modo": "normal",
        "blocos": [
            {
                "id": "b1",
                "dia": "2026-11-30",
                "inicio": "08:00",
                "fim": "09:00",
                "disciplina": "Cálculo",
                "material_id": "m1",
                "carga": "alta",
                "tecnica": "Prática distribuída",
                "foco_min": 50,
                "pausa_min": 10,
            }
        ],
        "fora_da_grade": [],
        "iteracao": 0,
    }
    resp = cliente.post("/fluxo/confirmar", json={"proposta": proposta})
    assert resp.status_code == 200
    assert resp.json()["destino"] == "produto"
    assert resp.json()["escrito_no_google_calendar"] is False
    assert resp.json()["blocos_salvos"] == 1
    assert chamadas_google == []


# ==============================================================================
# 3. OAuth calendar.readonly e proteção de token (RNF09)
# ==============================================================================
def test_oauth_url_usa_apenas_calendar_readonly_e_nao_vaza_segredos(
    cliente: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "google_calendar_client_id", "meu-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "segredo-oauth-super-privado")
    monkeypatch.setattr(settings, "google_calendar_redirect_uri", "http://localhost:8000/fluxo/agenda/callback")

    resp = cliente.get("/fluxo/agenda/oauth-url")
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["configurado"] is True
    assert dados["escopo"] == GOOGLE_CALENDAR_SCOPE_READONLY
    assert "segredo-oauth-super-privado" not in resp.text

    parsed = urllib.parse.urlparse(dados["url"])
    qs = urllib.parse.parse_qs(parsed.query)
    assert qs["scope"] == [GOOGLE_CALENDAR_SCOPE_READONLY]
    assert qs["include_granted_scopes"] == ["false"]
    assert qs["response_type"] == ["code"]
    # `state` assinado e ligado ao estudante que pediu a URL (o callback não recebe o token de sessão)
    assert estado_oauth.consumir(qs["state"][0]) == "estudante_padrao"


def test_conectar_agenda_rejeita_escopo_de_escrita_e_nunca_expoe_token(
    cliente: TestClient,
    repo_memoria: RepositorioEstudante,
    caplog: pytest.LogCaptureFixture,
):
    token_secreto = "ya29.TOKEN_SECRETO_DO_ESTUDANTE_999"
    refresh_secreto = "1//REFRESH_SECRETO_999"

    # Escopo de escrita é recusado (422)
    resp_invalido = cliente.post(
        "/fluxo/agenda/conectar",
        json={
            "access_token": token_secreto,
            "escopo": "https://www.googleapis.com/auth/calendar.events",
        },
    )
    assert resp_invalido.status_code == 422

    # Escopo calendar.readonly é aceito e armazenado apenas no banco
    with caplog.at_level(logging.DEBUG):
        resp_ok = cliente.post(
            "/fluxo/agenda/conectar",
            json={
                "access_token": token_secreto,
                "refresh_token": refresh_secreto,
                "escopo": GOOGLE_CALENDAR_SCOPE_READONLY,
                "calendar_id": "estudos@gmail.com",
            },
        )
    assert resp_ok.status_code == 200
    assert resp_ok.json() == {
        "conectada": True,
        "modo": "somente_leitura",
        "escopo": GOOGLE_CALENDAR_SCOPE_READONLY,
        "calendar_id": "estudos@gmail.com",
        "origem": "banco",
    }
    assert token_secreto not in resp_ok.text
    assert refresh_secreto not in resp_ok.text

    # Status nunca devolve o token
    resp_status = cliente.get("/fluxo/agenda/status")
    assert resp_status.status_code == 200
    assert resp_status.json()["conectada"] is True
    assert token_secreto not in resp_status.text
    assert refresh_secreto not in resp_status.text

    # repr/str de CredencialAgenda e GoogleCalendarProvedor mascaram o token
    cred = repo_memoria.obter_credencial_agenda("estudante_padrao")
    assert cred is not None
    assert token_secreto not in repr(cred)
    assert refresh_secreto not in str(cred)

    prov = GoogleCalendarProvedor(access_token=token_secreto, calendar_id="estudos@gmail.com")
    assert token_secreto not in repr(prov)

    # Contexto e prompt do Research nunca contêm o token
    research = AgenteResearch(repositorio=repo_memoria, provedor_agenda=AgendaFake())
    ctx = research.montar_contexto(estudante_id="estudante_padrao", semana_inicio=date(2026, 11, 30), persistir=False)
    prompt = montar_prompt_research(ctx, [])
    assert token_secreto not in ctx.model_dump_json()
    assert token_secreto not in prompt
    assert refresh_secreto not in prompt

    # Logs capturados nunca contêm o token
    assert token_secreto not in caplog.text
    assert refresh_secreto not in caplog.text

    # Desconectar remove a credencial do banco
    resp_del = cliente.delete("/fluxo/agenda")
    assert resp_del.status_code == 204
    assert repo_memoria.obter_credencial_agenda("estudante_padrao") is None
    assert cliente.get("/fluxo/agenda/status").json()["conectada"] is False


def test_credencial_agenda_recusa_escopo_escrita_no_modelo():
    with pytest.raises(ValueError, match="calendar.readonly"):
        CredencialAgenda(
            estudante_id="est-1",
            access_token="ya29.abc",
            escopo="https://www.googleapis.com/auth/calendar",
        )


def test_montar_url_oauth_exige_client_id():
    with pytest.raises(ValueError):
        montar_url_oauth_google("", "http://localhost:8000/callback")


def test_google_calendar_bloqueia_corpo_mesmo_em_get():
    with pytest.raises(ErroAgenda, match="somente leitura"):
        GoogleCalendarProvedor._requisicao_padrao("GET", "https://www.googleapis.com/calendar/v3/x", {"a": 1}, {})


def test_oauth_callback_troca_code_salva_somente_leitura_e_nao_vaza_token(
    cliente: TestClient,
    repo_memoria: RepositorioEstudante,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    monkeypatch.setattr(settings, "google_calendar_client_id", "cid-teste.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "secret-callback-ultra-privado")
    monkeypatch.setattr(settings, "google_calendar_redirect_uri", "http://localhost:8000/fluxo/agenda/callback")

    chamadas_token: list[tuple[str, dict[str, str]]] = []
    token_retornado = "ya29.TOKEN_DO_CALLBACK_123"
    refresh_retornado = "1//REFRESH_DO_CALLBACK_123"

    def fake_token_client(url: str, form: dict[str, str]) -> dict[str, Any]:
        chamadas_token.append((url, form))
        return {
            "access_token": token_retornado,
            "refresh_token": refresh_retornado,
            "scope": GOOGLE_CALENDAR_SCOPE_READONLY,
            "expires_in": 3600,
        }

    app.dependency_overrides[get_oauth_token_client] = lambda: fake_token_client

    with caplog.at_level(logging.DEBUG):
        resp = cliente.get("/fluxo/agenda/callback",
                           params={"code": "auth-code-xyz", "state": estado_oauth.emitir("estudante_padrao")})

    assert resp.status_code == 200
    assert resp.json() == {
        "conectada": True,
        "modo": "somente_leitura",
        "escopo": GOOGLE_CALENDAR_SCOPE_READONLY,
        "calendar_id": "primary",
        "origem": "banco",
    }
    assert len(chamadas_token) == 1
    assert chamadas_token[0][0] == "https://oauth2.googleapis.com/token"
    assert chamadas_token[0][1]["grant_type"] == "authorization_code"
    assert chamadas_token[0][1]["code"] == "auth-code-xyz"

    # Nenhum segredo aparece na resposta ou nos logs
    for segredo in (token_retornado, refresh_retornado, "secret-callback-ultra-privado"):
        assert segredo not in resp.text
        assert segredo not in caplog.text

    # Credencial foi persistida no banco do estudante com escopo somente leitura
    cred = repo_memoria.obter_credencial_agenda("estudante_padrao")
    assert cred is not None
    assert cred.access_token == token_retornado
    assert cred.escopo == GOOGLE_CALENDAR_SCOPE_READONLY


def test_oauth_callback_retorna_ao_onboarding_sem_dados_oauth(
    cliente: TestClient, monkeypatch: pytest.MonkeyPatch,
):
    origem = "http://localhost:3000"
    monkeypatch.setattr(settings, "google_calendar_web_origin", origem)
    monkeypatch.setattr(settings, "cors_origins", [origem])
    monkeypatch.setattr(settings, "google_calendar_client_id", "cid-teste")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "sec-teste")
    app.dependency_overrides[get_oauth_token_client] = lambda: (
        lambda url, form: {"access_token": "ya29.teste", "scope": GOOGLE_CALENDAR_SCOPE_READONLY}
    )
    alvo = "/fluxo/agenda/callback"
    opcoes = {"headers": {"Accept": "text/html"}, "follow_redirects": False}
    state = estado_oauth.emitir("estudante_padrao")
    resp = cliente.get(alvo, params={"code": "codigo-teste", "state": state}, **opcoes)
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{origem}/onboarding?agenda=conectada"
    assert resp.headers["referrer-policy"] == "no-referrer"
    assert resp.headers["cache-control"] == "no-store"
    assert cliente.get(alvo, params={"code": "codigo-teste", "state": state}, **opcoes).headers[
        "location"
    ] == f"{origem}/onboarding?agenda=falha"

    state = estado_oauth.emitir("estudante_padrao")
    resp = cliente.get(alvo, params={"error": "access_denied", "state": state}, **opcoes)
    assert resp.status_code == 303
    assert resp.headers["location"] == f"{origem}/onboarding?agenda=negada"
    monkeypatch.setattr(settings, "google_calendar_client_secret", "")
    resp = cliente.get(alvo, params={"code": "codigo-teste", "state": estado_oauth.emitir("estudante_padrao")}, **opcoes)
    assert resp.headers["location"] == f"{origem}/onboarding?agenda=indisponivel"

    monkeypatch.setattr(settings, "google_calendar_web_origin", "https://fora.example")
    resp = cliente.get(alvo, params={"error": "access_denied"}, **opcoes)
    assert resp.status_code == 400
    assert "location" not in resp.headers


def test_oauth_callback_recusa_escopo_escrita_e_trata_erros(
    cliente: TestClient,
    repo_memoria: RepositorioEstudante,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "google_calendar_client_id", "cid-teste")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "sec-teste")

    # Erro devolvido pelo Google (usuário cancelou consentimento)
    assert cliente.get("/fluxo/agenda/callback", params={"error": "access_denied"}).status_code == 400
    # Sem code e sem error
    assert cliente.get("/fluxo/agenda/callback").status_code == 400

    # Google devolveu escopo de escrita -> bloqueado (400) e nada gravado no banco
    app.dependency_overrides[get_oauth_token_client] = lambda: (
        lambda url, form: {
            "access_token": "ya29.invalido",
            "scope": "https://www.googleapis.com/auth/calendar.events",
        }
    )
    resp_escrita = cliente.get("/fluxo/agenda/callback",
                               params={"code": "code-escrita", "state": estado_oauth.emitir("estudante_padrao")})
    assert resp_escrita.status_code == 400
    assert repo_memoria.obter_credencial_agenda("estudante_padrao") is None

    # Sem client_secret configurado -> 503
    monkeypatch.setattr(settings, "google_calendar_client_secret", "")
    assert cliente.get("/fluxo/agenda/callback",
                       params={"code": "abc", "state": estado_oauth.emitir("estudante_padrao")}).status_code == 503


# ==============================================================================
# 4. Revisão geral: state assinado, token do .env só em dev e renovação do token
# ==============================================================================
def test_state_forjado_expirado_ou_reusado_e_recusado(cliente: TestClient, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "google_calendar_client_id", "cid")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "sec")
    app.dependency_overrides[get_oauth_token_client] = lambda: (
        lambda url, form: {"access_token": "ya29.x", "scope": GOOGLE_CALENDAR_SCOPE_READONLY}
    )

    # Sem state, state de outro formato e state com assinatura trocada: 400 e nada é gravado
    assert cliente.get("/fluxo/agenda/callback", params={"code": "c"}).status_code == 400
    assert cliente.get("/fluxo/agenda/callback", params={"code": "c", "state": "s1"}).status_code == 400
    valido = estado_oauth.emitir("vitima")
    payload, _ = valido.split(".")
    forjado = f"{payload}.{'A' * 43}"
    assert cliente.get("/fluxo/agenda/callback", params={"code": "c", "state": forjado}).status_code == 400

    # Expirado
    with pytest.raises(estado_oauth.EstadoOAuthInvalido, match="expirou"):
        estado_oauth.consumir(estado_oauth.emitir("est", agora=0), agora=estado_oauth.VALIDADE_S + 1)

    # Uso único: o mesmo state não liga uma segunda agenda
    assert cliente.get("/fluxo/agenda/callback", params={"code": "c", "state": valido}).status_code == 200
    assert cliente.get("/fluxo/agenda/callback", params={"code": "c", "state": valido}).status_code == 400


def test_token_do_env_nao_vale_para_estudantes_com_login_obrigatorio(
    repo_memoria: RepositorioEstudante, monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "google_calendar_access_token", "ya29.token-do-dono-do-servidor")
    perfil = PerfilEstudante(estudante_id="est-b", agenda_conectada=True)
    repo_memoria.salvar_perfil(perfil)

    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    assert fluxo_service.resolver_provedor_agenda(repo_memoria, "est-b", perfil, date(2026, 12, 7)) is None
    assert fluxo_service.obter_status_agenda(repo_memoria, "est-b").conectada is False

    # Em modo de desenvolvimento (sem login), o token único continua servindo para testes locais
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    assert fluxo_service.resolver_provedor_agenda(repo_memoria, "est-b", perfil, date(2026, 12, 7)) is not None


def _credencial(expira_em: str | None, refresh: str | None = "1//refresh") -> CredencialAgenda:
    return CredencialAgenda(estudante_id="est-r", access_token="ya29.velho", refresh_token=refresh,
                            escopo=GOOGLE_CALENDAR_SCOPE_READONLY, calendar_id="primary", expira_em=expira_em)


def test_token_vencido_e_renovado_pelo_refresh_token(repo_memoria: RepositorioEstudante, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "google_calendar_client_id", "cid")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "sec")
    perfil = PerfilEstudante(estudante_id="est-r", agenda_conectada=True)
    repo_memoria.salvar_perfil(perfil)
    repo_memoria.salvar_credencial_agenda(_credencial("2020-01-01T00:00:00+00:00"))
    chamadas: list[dict[str, str]] = []

    def token_client(url: str, form: dict[str, str]) -> dict[str, Any]:
        chamadas.append(form)
        return {"access_token": "ya29.novo", "scope": GOOGLE_CALENDAR_SCOPE_READONLY, "expires_in": 3600}

    provedor = fluxo_service.resolver_provedor_agenda(repo_memoria, "est-r", perfil, date(2026, 12, 7),
                                                      token_client=token_client)
    assert provedor is not None
    assert chamadas[0]["grant_type"] == "refresh_token" and chamadas[0]["refresh_token"] == "1//refresh"
    salva = repo_memoria.obter_credencial_agenda("est-r")
    assert salva.access_token == "ya29.novo" and salva.refresh_token == "1//refresh"  # o refresh antigo continua


def test_token_vencido_sem_como_renovar_segue_sem_agenda(repo_memoria: RepositorioEstudante):
    perfil = PerfilEstudante(estudante_id="est-r", agenda_conectada=True)
    repo_memoria.salvar_perfil(perfil)
    repo_memoria.salvar_credencial_agenda(_credencial("2020-01-01T00:00:00+00:00", refresh=None))
    assert fluxo_service.resolver_provedor_agenda(repo_memoria, "est-r", perfil, date(2026, 12, 7)) is None


def test_google_recusando_a_leitura_nao_derruba_o_plano(repo_memoria: RepositorioEstudante):
    class AgendaRecusada(ProvedorAgenda):
        def ler_janelas(self, inicio, fim):
            raise ErroAgenda("Google Calendar recusou a credencial (401).", status=401)

    repo_memoria.salvar_perfil(PerfilEstudante(estudante_id="est-x", agenda_conectada=True))
    contexto = AgenteResearch(repositorio=repo_memoria, provedor_agenda=AgendaRecusada()).montar_contexto(
        "est-x", date(2026, 12, 7)
    )
    assert contexto.livres  # caiu no perfil (expediente, sono e refeições) em vez de 500
