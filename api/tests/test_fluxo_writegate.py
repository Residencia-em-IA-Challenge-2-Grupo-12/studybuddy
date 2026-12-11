"""Testes unitários do WriteGate (#224, ADR-0008) no fluxo principal (`/fluxo/*`)."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import date, time, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.dependencias import (
    get_maestro,
    get_repositorio_contas,
    get_repositorio_estudante,
    obter_servico,
)
from app.main import app
from app.modules.agentes.contratos import BlocoEstudo, DiretivaMaestro, Material, MensagemFinal, PropostaGrade, ResultadoValidacao, Veredito
from app.modules.conta.repositorio import RepositorioContasJornada
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.fluxo import agenda_escrita
from app.modules.jornada.google_auth import GoogleAuth
from app.modules.jornada.repositorio import CredencialEscrita, RepositorioJornadaSQLite
from app.modules.jornada.service import ServicoJornada

SEMANA = date(2026, 12, 7)


class _MaestroFake:
    def __init__(self, blocos: list[BlocoEstudo]):
        self._blocos = blocos
        self.research = None

    def planejar(self, estudante_id: str, semana: date, **_kwargs):
        proposta = PropostaGrade(
            estudante_id=estudante_id,
            semana_inicio=semana,
            modo="normal",
            blocos=self._blocos,
            fora_da_grade=[],
            iteracao=0,
        )
        return type(
            "_ResultadoMaestro",
            (),
            {
                "veredito": Veredito(permitido=True, categoria="OK", resposta_bloqueio=None),
                "aprovado": True,
                "diretiva": DiretivaMaestro(intencao="criar_plano", rota="planejar", iteracao=0),
                "proposta": proposta,
                "validacao": ResultadoValidacao(status="APROVADO", violacoes=[]),
                "mensagem": MensagemFinal(markdown="Plano pronto.", tom="direto", links=[]),
                "iteracoes": 1,
                "rastro": [],
                "contexto": None,
            },
        )()


def _blocos_exemplo() -> list[BlocoEstudo]:
    return [
        BlocoEstudo(
            id="b1",
            dia=date(2026, 12, 7),
            inicio=time(8, 0),
            fim=time(9, 0),
            disciplina="Cálculo II",
            material_id="m1",
            carga="alta",
            tecnica="Prática distribuída",
            foco_min=50,
            pausa_min=10,
        ),
        BlocoEstudo(
            id="b2",
            dia=date(2026, 12, 8),
            inicio=time(9, 0),
            fim=time(10, 0),
            disciplina="Estruturas",
            material_id="m2",
            carga="baixa",
            tecnica="Autoexplicação",
            foco_min=50,
            pausa_min=10,
        ),
    ]


@pytest.fixture
def ambiente(tmp_path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "calendarpit_origin", "http://127.0.0.1:4173")
    monkeypatch.setattr(settings, "google_oauth_client_id", "cid-teste")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "sec-teste")
    monkeypatch.setattr(settings, "google_calendar_rw_redirect_uri", "http://localhost:8000/api/v1/agenda/google/callback")
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:3000")
    monkeypatch.setattr(settings, "cors_origins", ["http://localhost:3000"])

    repo_est = RepositorioEstudanteMemoria()
    repo_jornada = RepositorioJornadaSQLite(tmp_path / "jornada.db", chave=b"k" * 32)

    chamadas_google: list[tuple[str, str, dict[str, Any] | None]] = []
    eventos_google: list[dict[str, Any]] = []
    falhar_no_post: dict[str, Any] = {"depois_de": None, "status": 500}

    oauth = {"expirado": False, "renovacoes": 0}

    def google_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://oauth2.googleapis.com/token"):
            if parse_qs(request.content.decode()).get("grant_type") == ["refresh_token"]:
                oauth["renovacoes"] += 1
                return httpx.Response(200, json={
                    "access_token": "ya29.TESTE_RENOVADO", "expires_in": 3600,
                })
            return httpx.Response(200, json={
                "access_token": "ya29.ESCRITA_TOKEN_SECRETO",
                "refresh_token": "1//ESCRITA_REFRESH_SECRETO",
                "scope": "https://www.googleapis.com/auth/calendar.events",
                "expires_in": 3600,
                "token_type": "Bearer",
            })
        if url.startswith("https://oauth2.googleapis.com/revoke"):
            return httpx.Response(200, json={})
        if oauth["expirado"] and request.headers.get("Authorization") != "Bearer ya29.TESTE_RENOVADO":
            return httpx.Response(401)
        corpo = json.loads(request.content.decode()) if request.content else None
        chamadas_google.append((request.method, request.url.path, corpo))
        if request.method == "GET" and request.url.path.endswith("/events"):
            return httpx.Response(200, json={"items": list(eventos_google)})
        if request.method == "POST" and request.url.path.endswith("/events"):
            posts = sum(1 for m, _, _ in chamadas_google if m == "POST")
            limite = falhar_no_post["depois_de"]
            if limite is not None and posts > limite:
                return httpx.Response(falhar_no_post["status"], json={"error": {"message": "erro"}})
            criado = {**(corpo or {}), "etag": f'"etag-{posts}"'}
            eventos_google.append(criado)
            return httpx.Response(200, json=criado)
        existente = next((e for e in eventos_google if request.url.path.endswith(f"/events/{e['id']}")), None)
        if existente is not None and request.method == "GET":
            return httpx.Response(200, json=existente)
        if existente is not None and request.method == "PATCH":
            existente.update(corpo or {})
            return httpx.Response(200, json=existente)
        if existente is not None and request.method == "DELETE":
            eventos_google.remove(existente)
            return httpx.Response(204)
        return httpx.Response(404, json={})

    transporte = httpx.MockTransport(google_handler)
    google_auth = GoogleAuth(repo_jornada, transport=transporte)
    servico = ServicoJornada(repositorio=repo_jornada, google_auth=google_auth)

    from app.modules.agenda_escrita import claimed_calendar

    real_client = httpx.Client

    class _MockClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transporte
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(claimed_calendar.httpx, "Client", _MockClient)

    maestro = _MaestroFake(_blocos_exemplo())
    app.dependency_overrides[get_repositorio_estudante] = lambda: repo_est
    app.dependency_overrides[obter_servico] = lambda: servico
    app.dependency_overrides[get_repositorio_contas] = lambda: RepositorioContasJornada(repo_jornada)
    app.dependency_overrides[get_maestro] = lambda: maestro

    try:
        with TestClient(app) as client:
            resp = client.post(
                "/conta/cadastro",
                json={
                    "email": "estudante@teste.org",
                    "senha": "segredo-super-forte-123",
                    "nome": "Estudante Teste",
                    "consentimento": True,
                    "termo_versao": TERMO_VERSAO,
                },
            )
            assert resp.status_code == 201
            token = resp.json()["token"]
            estudante_id = resp.json()["estudante_id"]
            headers = {"Authorization": f"Bearer {token}"}
            repo_est.salvar_materiais(
                estudante_id,
                [
                    Material(id="m1", disciplina="Cálculo II", titulo="Integrais", carga="alta", horas_estimadas=2.0, dificuldade=4),
                    Material(id="m2", disciplina="Estruturas", titulo="Grafos", carga="baixa", horas_estimadas=2.0, dificuldade=3),
                ],
            )
            yield {
                "client": client,
                "oauth": oauth,
                "headers": headers,
                "token": token,
                "estudante_id": estudante_id,
                "repo_est": repo_est,
                "repo_jornada": repo_jornada,
                "servico": servico,
                "maestro": maestro,
                "chamadas_google": chamadas_google,
                "eventos_google": eventos_google,
                "falhar_no_post": falhar_no_post,
                "real_client": real_client,
            }
    finally:
        for dep in (get_repositorio_estudante, obter_servico, get_repositorio_contas, get_maestro):
            app.dependency_overrides.pop(dep, None)


def _conectar_google_escrita(env, *, origem: str = "conta"):
    client: TestClient = env["client"]
    resp_url = client.get(f"/fluxo/agenda/escrita/oauth-url?origem={origem}", headers=env["headers"])
    assert resp_url.status_code == 200
    assert resp_url.headers.get("cache-control") == "no-store"
    assert resp_url.headers.get("referrer-policy") == "no-referrer"
    qs = parse_qs(urlsplit(resp_url.json()["url"]).query)
    assert qs["scope"] == ["https://www.googleapis.com/auth/calendar.events"]
    state = qs["state"][0]
    resp_cb = client.get("/fluxo/agenda/escrita/oauth-callback", params={"code": "ok", "state": state})
    assert resp_cb.status_code == 200
    return resp_cb.json()


def test_status_leitura_e_escrita_separados(ambiente):
    client: TestClient = ambiente["client"]
    headers = ambiente["headers"]

    ro = client.get("/fluxo/agenda/status", headers=headers)
    assert ro.status_code == 200
    assert ro.json() == {
        "conectada": False,
        "modo": "somente_leitura",
        "escopo": "https://www.googleapis.com/auth/calendar.readonly",
        "calendar_id": "primary",
        "origem": "nenhuma",
    }

    rw = client.get("/fluxo/agenda/escrita/status", headers=headers)
    assert rw.status_code == 200
    assert rw.json() == {
        "escrita_conectada": False,
        "provedor_escrita": "nenhum",
        "calendarpit_disponivel": True,
        "calendar_id": "",
    }


def test_plano_e_recalculo_nunca_escrevem_na_agenda_e_geram_previa(ambiente):
    _conectar_google_escrita(ambiente)
    ambiente["chamadas_google"].clear()
    client: TestClient = ambiente["client"]

    resp_plano = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()})
    assert resp_plano.status_code == 200
    dados = resp_plano.json()
    assert dados["aprovado"] is True
    assert dados["previa_agenda_id"]
    assert dados["digest_agenda"]

    resp_recalc = client.post("/fluxo/plano/recalcular", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()})
    assert resp_recalc.status_code == 200
    assert resp_recalc.json()["gravado"] is False
    assert resp_recalc.json()["plano"]["previa_agenda_id"]

    assert ambiente["chamadas_google"]
    assert all(metodo == "GET" for metodo, _, _ in ambiente["chamadas_google"])


@pytest.mark.parametrize("rota", ["/fluxo/plano", "/fluxo/plano/recalcular"])
def test_previa_renova_token_expirado_e_permite_confirmar(ambiente, rota):
    _conectar_google_escrita(ambiente)
    repo = ambiente["repo_jornada"]
    credencial = repo.obter_credencial_escrita(ambiente["estudante_id"])
    assert credencial is not None
    repo.salvar_credencial_escrita(replace(credencial, expira_em=repo.agora() - timedelta(minutes=1)))
    ambiente["oauth"]["expirado"] = True

    client = ambiente["client"]
    headers = ambiente["headers"]
    previa = client.post(rota, headers=headers, json={"semana_inicio": SEMANA.isoformat()})
    assert previa.status_code == 200
    plano = previa.json()
    if rota.endswith("/recalcular"):
        plano = plano["plano"]
    assert ambiente["oauth"]["renovacoes"] == 1
    atual = repo.obter_credencial_escrita(ambiente["estudante_id"])
    assert atual is not None and atual.expira_em > repo.agora()
    assert atual.refresh_token == credencial.refresh_token
    assert plano["previa_agenda_id"]
    assert ambiente["chamadas_google"]
    assert all(metodo == "GET" for metodo, _, _ in ambiente["chamadas_google"])

    resposta = client.post("/fluxo/confirmar", headers=headers, json={
        "proposta": plano["proposta"],
        "sincronizar_agenda": True,
        "aprovacao_humana_explicita": True,
        "client_request_id": "req-token-renovado",
        "previa_agenda_id": plano["previa_agenda_id"],
        "digest_agenda": plano["digest_agenda"],
    })
    assert resposta.status_code == 200
    assert resposta.json()["sincronizacao_status"] == "sincronizado"
    assert ambiente["oauth"]["renovacoes"] == 1


def test_confirmar_exige_client_request_id_para_sincronizar(ambiente):
    resposta = ambiente["client"].post("/fluxo/confirmar", headers=ambiente["headers"], json={
        "sincronizar_agenda": True, "aprovacao_humana_explicita": True,
    })
    assert resposta.status_code == 422
    assert "client_request_id" in resposta.json()["detail"][0]["msg"]


def test_confirmar_exige_aprovacao_humana_explicita_para_sincronizar(ambiente):
    _conectar_google_escrita(ambiente)
    client: TestClient = ambiente["client"]
    plano = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()
    ambiente["chamadas_google"].clear()

    resp = client.post(
        "/fluxo/confirmar",
        headers=ambiente["headers"],
        json={
            "proposta": plano["proposta"],
            "sincronizar_agenda": True,
            "aprovacao_humana_explicita": False,
            "client_request_id": "req-sem-aprovacao",
            "previa_agenda_id": plano["previa_agenda_id"],
            "digest_agenda": plano["digest_agenda"],
        },
    )
    assert resp.status_code == 422
    assert ambiente["chamadas_google"] == []
    assert client.get(f"/fluxo/plano/confirmado?semana_inicio={SEMANA.isoformat()}", headers=ambiente["headers"]).status_code == 404


def test_confirmar_sincroniza_com_idempotencia_e_conflito_409(ambiente):
    _conectar_google_escrita(ambiente)
    client: TestClient = ambiente["client"]
    plano = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()
    ambiente["chamadas_google"].clear()

    payload = {
        "proposta": plano["proposta"],
        "sincronizar_agenda": True,
        "aprovacao_humana_explicita": True,
        "client_request_id": "req-sync-1",
        "previa_agenda_id": plano["previa_agenda_id"],
        "digest_agenda": plano["digest_agenda"],
    }
    resp1 = client.post("/fluxo/confirmar", headers=ambiente["headers"], json=payload)
    assert resp1.status_code == 200
    c1 = resp1.json()
    assert c1["confirmado"] is True
    assert c1["destino"] == "produto_e_agenda"
    assert c1["escrito_no_google_calendar"] is True
    assert c1["sincronizacao_status"] == "sincronizado"
    assert c1["sincronizacao_provedor"] == "google_calendar"
    assert c1["sincronizacao_etag_verificado"] is True
    assert c1["acoes_aprovadas"] == 2
    assert c1["sincronizacao_claim_id"]

    posts_apos_1 = sum(1 for m, _, _ in ambiente["chamadas_google"] if m == "POST")
    assert posts_apos_1 == 2

    # Replay idempotente: mesma resposta, zero novos POSTs
    resp2 = client.post("/fluxo/confirmar", headers=ambiente["headers"], json=payload)
    assert resp2.status_code == 200
    assert resp2.json() == c1
    assert sum(1 for m, _, _ in ambiente["chamadas_google"] if m == "POST") == 2

    # Reuso de chave com payload divergente: HTTP 409
    payload_diferente = {**payload, "digest_agenda": "0" * 64}
    resp_409 = client.post("/fluxo/confirmar", headers=ambiente["headers"], json=payload_diferente)
    assert resp_409.status_code == 409


def test_calendarpit_sincroniza_sem_marcar_google_calendar(ambiente, monkeypatch: pytest.MonkeyPatch):
    client: TestClient = ambiente["client"]
    monkeypatch.setattr(
        "app.modules.jornada.service.autorizar_calendarpit",
        lambda **_kwargs: SecretStr("tok-calendarpit"),
    )
    resp_conectar = client.post(
        "/fluxo/agenda/calendarpit/conectar",
        headers=ambiente["headers"],
        json={"estudante_sintetico": "est-cal", "client_id": "cid", "client_secret": "sec", "redirect_uri": "http://127.0.0.1:8000/callback"},
    )
    assert resp_conectar.status_code == 200
    assert resp_conectar.json() == {
        "escrita_conectada": True,
        "provedor_escrita": "calendarpit",
        "calendarpit_disponivel": True,
        "calendar_id": "est-cal-calendar",
    }

    rw = client.get("/fluxo/agenda/escrita/status", headers=ambiente["headers"]).json()
    assert rw == {
        "escrita_conectada": True,
        "provedor_escrita": "calendarpit",
        "calendarpit_disponivel": True,
        "calendar_id": "est-cal-calendar",
    }

    plano = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()
    resp = client.post(
        "/fluxo/confirmar",
        headers=ambiente["headers"],
        json={
            "proposta": plano["proposta"],
            "sincronizar_agenda": True,
            "aprovacao_humana_explicita": True,
            "client_request_id": "req-pit-1",
            "previa_agenda_id": plano["previa_agenda_id"],
            "digest_agenda": plano["digest_agenda"],
        },
    )
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["sincronizacao_status"] == "sincronizado"
    assert dados["sincronizacao_provedor"] == "calendarpit"
    assert dados["destino"] == "produto_e_agenda"
    assert dados["escrito_no_google_calendar"] is False


def test_edicao_externa_entre_previa_e_confirmar_salva_local_com_conflito_versao(ambiente):
    _conectar_google_escrita(ambiente)
    client: TestClient = ambiente["client"]
    plano = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()

    # Evento externo aparece na agenda antes da confirmação
    ambiente["eventos_google"].append({
        "id": "evt-externo-novo",
        "etag": '"etag-externo"',
        "summary": "Reunião inesperada",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-07T08:00:00-03:00"},
        "end": {"dateTime": "2026-12-07T09:00:00-03:00"},
    })
    ambiente["chamadas_google"].clear()

    resp = client.post(
        "/fluxo/confirmar",
        headers=ambiente["headers"],
        json={
            "proposta": plano["proposta"],
            "sincronizar_agenda": True,
            "aprovacao_humana_explicita": True,
            "client_request_id": "req-conflito-1",
            "previa_agenda_id": plano["previa_agenda_id"],
            "digest_agenda": plano["digest_agenda"],
        },
    )
    assert resp.status_code == 200
    dados = resp.json()
    assert dados["confirmado"] is True
    assert dados["destino"] == "produto"
    assert dados["escrito_no_google_calendar"] is False
    assert dados["sincronizacao_status"] == "conflito_versao"
    assert "prévia" in (dados["sincronizacao_mensagem"] or "").lower()
    assert all(m == "GET" for m, _, _ in ambiente["chamadas_google"])
    assert client.get(f"/fluxo/plano/confirmado?semana_inicio={SEMANA.isoformat()}", headers=ambiente["headers"]).status_code == 200


def test_falha_parcial_e_erro_externo_ainda_salvam_plano_local(ambiente):
    _conectar_google_escrita(ambiente)
    client: TestClient = ambiente["client"]

    # Caso 1: falha parcial após o 1º bloco
    plano1 = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()
    ambiente["falhar_no_post"]["depois_de"] = 1
    resp_parcial = client.post(
        "/fluxo/confirmar",
        headers=ambiente["headers"],
        json={
            "proposta": plano1["proposta"],
            "sincronizar_agenda": True,
            "aprovacao_humana_explicita": True,
            "client_request_id": "req-parcial-1",
            "previa_agenda_id": plano1["previa_agenda_id"],
            "digest_agenda": plano1["digest_agenda"],
        },
    )
    assert resp_parcial.status_code == 200
    d_parcial = resp_parcial.json()
    assert d_parcial["confirmado"] is True
    assert d_parcial["destino"] == "produto"
    assert d_parcial["sincronizacao_status"] == "falha_parcial"
    assert d_parcial["sincronizacao_mensagem"]
    assert client.get(f"/fluxo/plano/confirmado?semana_inicio={SEMANA.isoformat()}", headers=ambiente["headers"]).status_code == 200

    # Caso 2: erro já no 1º bloco
    ambiente["eventos_google"].clear()
    ambiente["falhar_no_post"]["depois_de"] = 0
    plano2 = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()
    resp_erro = client.post(
        "/fluxo/confirmar",
        headers=ambiente["headers"],
        json={
            "proposta": plano2["proposta"],
            "sincronizar_agenda": True,
            "aprovacao_humana_explicita": True,
            "client_request_id": "req-erro-1",
            "previa_agenda_id": plano2["previa_agenda_id"],
            "digest_agenda": plano2["digest_agenda"],
        },
    )
    assert resp_erro.status_code == 200
    d_erro = resp_erro.json()
    assert d_erro["confirmado"] is True
    assert d_erro["destino"] == "produto"
    assert d_erro["sincronizacao_status"] == "erro"
    assert d_erro["sincronizacao_mensagem"]


@pytest.mark.parametrize("erro", [agenda_escrita.ErroAgendaEscrita, RuntimeError])
def test_excecao_na_sincronizacao_preserva_plano_confirmado(ambiente, monkeypatch, caplog, erro):
    _conectar_google_escrita(ambiente)
    client = ambiente["client"]
    headers = ambiente["headers"]
    plano = client.post("/fluxo/plano", headers=headers, json={"semana_inicio": SEMANA.isoformat()}).json()

    def levantar(*_args, **_kwargs):
        raise erro("falha simulada")

    monkeypatch.setattr(agenda_escrita, "_sincronizar", levantar)
    resposta = client.post("/fluxo/confirmar", headers=headers, json={
        "proposta": plano["proposta"],
        "sincronizar_agenda": True,
        "aprovacao_humana_explicita": True,
        "client_request_id": "req-falha-sincronizacao",
        "previa_agenda_id": plano["previa_agenda_id"],
        "digest_agenda": plano["digest_agenda"],
    })
    assert resposta.status_code == 200
    assert resposta.json()["sincronizacao_status"] == "erro"
    assert resposta.json()["sincronizacao_mensagem"]
    assert any(registro.exc_info and registro.exc_info[0] is erro for registro in caplog.records)
    assert client.get(f"/fluxo/plano/confirmado?semana_inicio={SEMANA.isoformat()}", headers=headers).status_code == 200


def test_oauth_escrita_cookie_redirect_revogacao_e_lgpd(ambiente, caplog: pytest.LogCaptureFixture):
    client: TestClient = ambiente["client"]
    with caplog.at_level(logging.DEBUG):
        status = _conectar_google_escrita(ambiente, origem="onboarding")
    assert status == {
        "escrita_conectada": True,
        "provedor_escrita": "google_calendar",
        "calendarpit_disponivel": True,
        "calendar_id": "primary",
    }
    assert "ya29.ESCRITA_TOKEN_SECRETO" not in caplog.text
    assert "1//ESCRITA_REFRESH_SECRETO" not in caplog.text

    # Sem cookie de navegador o callback devolve 403
    client.cookies.clear()
    sem_cookie = client.get("/fluxo/agenda/escrita/oauth-callback", params={"code": "x", "state": "y"})
    assert sem_cookie.status_code == 403

    # Redirect HTML para onboarding quando usuário nega
    resp_url = client.get("/fluxo/agenda/escrita/oauth-url?origem=onboarding", headers=ambiente["headers"])
    state = parse_qs(urlsplit(resp_url.json()["url"]).query)["state"][0]
    negado = client.get(
        "/fluxo/agenda/escrita/oauth-callback",
        params={"error": "access_denied", "state": state},
        headers={"Accept": "text/html"},
        follow_redirects=False,
    )
    assert negado.status_code == 303
    assert negado.headers["location"] == "http://localhost:3000/onboarding?passo=3&agenda_escrita=negada"

    # Desconectar limpa credencial de escrita
    del_resp = client.delete("/fluxo/agenda/escrita", headers=ambiente["headers"])
    assert del_resp.status_code == 204
    assert client.get("/fluxo/agenda/escrita/status", headers=ambiente["headers"]).json()["escrita_conectada"] is False

    # Consentimento LGPD revogado bloqueia oauth-url e calendarpit/conectar
    assert client.post("/conta/consentimento/revogar", headers=ambiente["headers"]).status_code == 200
    assert client.get("/fluxo/agenda/escrita/oauth-url", headers=ambiente["headers"]).status_code == 403
    assert client.post("/fluxo/agenda/calendarpit/conectar", headers=ambiente["headers"]).status_code == 403


@pytest.mark.parametrize("primeiro_na_agenda", [True, False])
def test_trocar_plano_no_meio_da_semana_sincroniza_e_preserva_sessao_passada(ambiente, monkeypatch, primeiro_na_agenda):
    """As sessões que o servidor mantém não invalidam a prévia, não são apagadas da agenda nem criadas sem aprovação."""
    class _Terca(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 8)

    monkeypatch.setattr("app.modules.fluxo.service.date", _Terca)
    _conectar_google_escrita(ambiente)
    client: TestClient = ambiente["client"]

    def planejar_e_confirmar(chave: str, sincronizar: bool) -> dict:
        plano = client.post("/fluxo/plano", headers=ambiente["headers"], json={"semana_inicio": SEMANA.isoformat()}).json()
        resp = client.post("/fluxo/confirmar", headers=ambiente["headers"], json={
            "proposta": plano["proposta"], "client_request_id": chave,
            "sincronizar_agenda": sincronizar, "aprovacao_humana_explicita": sincronizar,
            "previa_agenda_id": plano["previa_agenda_id"], "digest_agenda": plano["digest_agenda"],
        })
        assert resp.status_code == 200
        return resp.json()

    planejar_e_confirmar("req-1", primeiro_na_agenda)
    _, terca = _blocos_exemplo()
    ambiente["maestro"]._blocos = [terca.model_copy(update={"id": "b1", "dia": date(2026, 12, 9)})]
    resultado = planejar_e_confirmar("req-2", True)

    assert resultado["sincronizacao_status"] == "sincronizado"
    salvo = ambiente["repo_est"].obter_plano_confirmado(ambiente["estudante_id"], semana_inicio=SEMANA)
    assert [b.dia.day for b in salvo.proposta.blocos] == [7, 9]
    dias = sorted(e["start"]["dateTime"][:10] for e in ambiente["eventos_google"])
    assert dias == (["2026-12-07", "2026-12-09"] if primeiro_na_agenda else ["2026-12-09"])
