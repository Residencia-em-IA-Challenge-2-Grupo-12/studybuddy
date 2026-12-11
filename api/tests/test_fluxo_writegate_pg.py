"""Testes de integração PG17 para exportação LGPD (#223) e WriteGate (#224) no fluxo principal."""

from __future__ import annotations

import json
import os
from datetime import date, time
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app.core.config import settings
from app.dependencias import get_maestro, obter_servico
from app.main import app
from app.modules.agentes.contratos import BlocoEstudo, DiretivaMaestro, MensagemFinal, PropostaGrade, ResultadoValidacao, Veredito
from app.modules.agenda_escrita import claimed_calendar
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.jornada.google_auth import GoogleAuth
from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres
from app.modules.jornada.service import ServicoJornada

pytestmark = pytest.mark.skipif(
    not os.environ.get("RAG_TEST_DATABASE_URL"), reason="requer Postgres 17",
)

SEMANA = date(2026, 12, 7)
CHAVE = "chave-writegate-pg17-com-mais-de-32-bytes"


class _MaestroPGFake:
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
                "mensagem": MensagemFinal(markdown="Plano PG pronto.", tom="direto", links=[]),
                "iteracoes": 1,
                "rastro": [],
            },
        )()


@pytest.fixture
def pg_fluxo(monkeypatch: pytest.MonkeyPatch):
    url = os.environ["RAG_TEST_DATABASE_URL"]
    with psycopg.connect(url, autocommit=True, connect_timeout=3) as conn:
        assert conn.info.server_version // 10000 == 17

    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "credenciais_chave", CHAVE)
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "auditoria_ativa", False)
    monkeypatch.setattr(settings, "google_oauth_client_id", "cid-pg17")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "sec-pg17")
    monkeypatch.setattr(settings, "google_calendar_rw_redirect_uri", "http://localhost:8000/api/v1/agenda/google/callback")
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:3000")
    monkeypatch.setattr(settings, "cors_origins", ["http://localhost:3000"])

    chamadas_google: list[tuple[str, str, dict[str, Any] | None]] = []
    eventos_google: list[dict[str, Any]] = []

    oauth = {"expirado": False, "renovacoes": 0}

    def google_handler(request: httpx.Request) -> httpx.Response:
        req_url = str(request.url)
        if req_url.startswith("https://oauth2.googleapis.com/token"):
            if parse_qs(request.content.decode()).get("grant_type") == ["refresh_token"]:
                oauth["renovacoes"] += 1
                return httpx.Response(200, json={
                    "access_token": "ya29.PG17_TESTE_RENOVADO", "expires_in": 3600,
                })
            return httpx.Response(200, json={
                "access_token": "ya29.PG17_ESCRITA_SECRETO",
                "refresh_token": "1//PG17_REFRESH_SECRETO",
                "scope": "https://www.googleapis.com/auth/calendar.events",
                "expires_in": 3600,
                "token_type": "Bearer",
            })
        if req_url.startswith("https://oauth2.googleapis.com/revoke"):
            return httpx.Response(200, json={})
        if oauth["expirado"] and request.headers.get("Authorization") != "Bearer ya29.PG17_TESTE_RENOVADO":
            return httpx.Response(401)
        corpo = json.loads(request.content.decode()) if request.content else None
        chamadas_google.append((request.method, request.url.path, corpo))
        if request.method == "GET" and request.url.path.endswith("/events"):
            return httpx.Response(200, json={"items": list(eventos_google)})
        if request.method == "POST" and request.url.path.endswith("/events"):
            criado = {**(corpo or {}), "etag": f'"pg17-etag-{len(chamadas_google)}"'}
            eventos_google.append(criado)
            return httpx.Response(200, json=criado)
        return httpx.Response(404, json={})

    transporte = httpx.MockTransport(google_handler)

    class _MockClient(httpx.Client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transporte
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(claimed_calendar.httpx, "Client", _MockClient)

    repo = RepositorioJornadaPostgres(url)
    servico = ServicoJornada(repositorio=repo, google_auth=GoogleAuth(repo, transport=transporte))
    blocos = [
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
    ]
    maestro = _MaestroPGFake(blocos)

    emails_criados: list[str] = []
    app.dependency_overrides[obter_servico] = lambda: servico
    app.dependency_overrides[get_maestro] = lambda: maestro

    try:
        with TestClient(app) as client:
            yield {
                "url": url,
                "oauth": oauth,
                "client": client,
                "chamadas_google": chamadas_google,
                "eventos_google": eventos_google,
                "emails_criados": emails_criados,
            }
    finally:
        app.dependency_overrides.pop(obter_servico, None)
        app.dependency_overrides.pop(get_maestro, None)
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("DELETE FROM app.contas WHERE email = ANY(%s)", (emails_criados,))


def _cadastrar(env, prefixo: str) -> tuple[str, str, dict[str, str]]:
    email = f"{prefixo}-{uuid4().hex[:10]}@pg17.example.org"
    env["emails_criados"].append(email)
    resp = env["client"].post(
        "/conta/cadastro",
        json={
            "email": email,
            "senha": "senha-pg17-super-forte",
            "nome": f"Estudante {prefixo}",
            "consentimento": True,
            "termo_versao": TERMO_VERSAO,
        },
    )
    assert resp.status_code == 201, resp.text
    dados = resp.json()
    return dados["estudante_id"], email, {"Authorization": f"Bearer {dados['token']}"}


def test_pg17_exportacao_lgpd_e_writegate_sem_sobrescrever_fluxo(pg_fluxo):
    client: TestClient = pg_fluxo["client"]
    ana_id, ana_email, h_ana = _cadastrar(pg_fluxo, "ana")
    bia_id, _, h_bia = _cadastrar(pg_fluxo, "bia")

    # Popular dados /fluxo/* para Ana e Bia
    assert client.post(
        "/fluxo/contexto",
        headers=h_ana,
        json={
            "cronotipo": "matutino",
            "sono": {"inicio": "22:00", "fim": "06:00"},
            "refeicoes": {"cafe": "07:00", "almoco": "12:00", "jantar": "19:00"},
            "agendaConectada": False,
            "semana_inicio": SEMANA.isoformat(),
        },
    ).status_code == 200
    assert client.post(
        "/fluxo/materiais",
        headers=h_ana,
        json={
            "materiais": [
                {
                    "id": "m1",
                    "disciplina": "Cálculo II",
                    "titulo": "Integrais",
                    "carga": "alta",
                    "horas_estimadas": 3.0,
                    "dificuldade": 4,
                    "prazo": "2026-12-11",
                }
            ]
        },
    ).status_code == 200
    assert client.post(
        "/fluxo/compromissos",
        headers=h_ana,
        json={"id": "c-ana", "titulo": "Monitoria", "dias_semana": [1], "inicio": "14:00", "fim": "15:00"},
    ).status_code == 201
    assert client.post(
        "/fluxo/metas",
        headers=h_ana,
        json={"id": "meta-ana", "titulo": "Cálculo II", "horas_semanais_meta": 4.0},
    ).status_code == 201
    assert client.post(
        "/fluxo/checkin",
        headers=h_ana,
        json={"energia": 4, "horas_sono": 8.0, "estresse": 2, "data_referencia": "2026-12-07"},
    ).status_code == 200

    assert client.post(
        "/fluxo/materiais",
        headers=h_bia,
        json={
            "materiais": [
                {
                    "id": "m-bia",
                    "disciplina": "História",
                    "titulo": "Segredo da Bia",
                    "carga": "baixa",
                    "horas_estimadas": 2.0,
                    "dificuldade": 2,
                }
            ]
        },
    ).status_code == 200

    # Conectar Google Calendar escrita para Ana
    resp_url = client.get("/fluxo/agenda/escrita/oauth-url?origem=conta", headers=h_ana)
    assert resp_url.status_code == 200
    state = parse_qs(urlsplit(resp_url.json()["url"]).query)["state"][0]
    assert client.get("/fluxo/agenda/escrita/oauth-callback", params={"code": "code-pg", "state": state}).status_code == 200

    with psycopg.connect(pg_fluxo["url"]) as conn:
        assert conn.execute(
            """UPDATE app.jornada_credenciais_escrita SET expira_em = now() - interval '1 minute'
               WHERE estudante_id = %s""",
            (ana_id,),
        ).rowcount == 1
    pg_fluxo["oauth"]["expirado"] = True

    # Gerar plano com renovação OAuth e apenas leitura dos eventos.
    pg_fluxo["chamadas_google"].clear()
    resp_plano = client.post("/fluxo/plano", headers=h_ana, json={"semana_inicio": SEMANA.isoformat()})
    assert resp_plano.status_code == 200
    plano = resp_plano.json()
    assert pg_fluxo["oauth"]["renovacoes"] == 1
    assert plano["previa_agenda_id"]
    assert plano["digest_agenda"]
    assert all(m == "GET" for m, _, _ in pg_fluxo["chamadas_google"])

    # Confirmar com sincronização explícita e client_request_id
    payload_confirmar = {
        "proposta": plano["proposta"],
        "sincronizar_agenda": True,
        "aprovacao_humana_explicita": True,
        "client_request_id": "pg17-req-1",
        "previa_agenda_id": plano["previa_agenda_id"],
        "digest_agenda": plano["digest_agenda"],
    }
    resp_conf = client.post("/fluxo/confirmar", headers=h_ana, json=payload_confirmar)
    assert resp_conf.status_code == 200, resp_conf.text
    conf = resp_conf.json()
    assert conf["confirmado"] is True
    assert conf["destino"] == "produto_e_agenda"
    assert conf["escrito_no_google_calendar"] is True
    assert conf["sincronizacao_status"] == "sincronizado"

    # Replay idempotente e conflito 409
    assert client.post("/fluxo/confirmar", headers=h_ana, json=payload_confirmar).json() == conf
    assert client.post(
        "/fluxo/confirmar",
        headers=h_ana,
        json={**payload_confirmar, "digest_agenda": "f" * 64},
    ).status_code == 409

    # Garantir que tabelas /fluxo/* de Ana NÃO foram apagadas por jornada.persistir
    assert [m["id"] for m in client.get("/fluxo/materiais", headers=h_ana).json()] == ["m1"]
    assert [c["id"] for c in client.get("/fluxo/compromissos", headers=h_ana).json()] == ["c-ana"]
    assert client.get(f"/fluxo/plano/confirmado?semana_inicio={SEMANA.isoformat()}", headers=h_ana).status_code == 200

    # Exportação LGPD GET /conta/exportacao no PG17
    resp_exp = client.get("/conta/exportacao", headers=h_ana)
    assert resp_exp.status_code == 200
    assert resp_exp.headers.get("cache-control") == "no-store"
    exp = resp_exp.json()
    assert exp["conta"]["email"] == ana_email
    assert [m["id"] for m in exp["materiais"]] == ["m1"]
    assert [c["id"] for c in exp["compromissos"]] == ["c-ana"]
    assert [m["id"] for m in exp["metas"]] == ["meta-ana"]
    assert any(c["checkin"]["energia"] == 4 for c in exp["checkins"])
    assert len(exp["planos_confirmados"]) == 1
    assert exp["agenda"] == {
        "leitura_conectada": False,
        "escrita_conectada": True,
        "provedor_escrita": "google_calendar",
    }
    assert "Segredo da Bia" not in resp_exp.text
    assert "ya29.PG17_ESCRITA_SECRETO" not in resp_exp.text
    assert "1//PG17_REFRESH_SECRETO" not in resp_exp.text

    # Verificar RLS de app.fluxo_agenda_registros com o papel da aplicação (studybuddy_app)
    app_url = make_conninfo(pg_fluxo["url"], user="studybuddy_app", password="studybuddy_app")
    with psycopg.connect(app_url, autocommit=False) as conn:
        assert conn.execute("SELECT count(*) FROM app.fluxo_agenda_registros").fetchone()[0] == 0
        conn.execute("SELECT set_config('app.estudante_id', %s, true)", (bia_id,))
        assert conn.execute("SELECT count(*) FROM app.fluxo_agenda_registros").fetchone()[0] == 0
        conn.execute("SELECT set_config('app.estudante_id', %s, true)", (ana_id,))
        assert conn.execute("SELECT count(*) FROM app.fluxo_agenda_registros").fetchone()[0] >= 2

    # Edição externa entre prévia e confirmação gera conflito_versao mas salva plano local
    resp_plano2 = client.post("/fluxo/plano", headers=h_ana, json={"semana_inicio": SEMANA.isoformat()})
    plano2 = resp_plano2.json()
    pg_fluxo["eventos_google"].append({
        "id": "evt-externo-pg17",
        "etag": '"etag-ext-pg17"',
        "summary": "Conflito",
        "status": "confirmed",
        "start": {"dateTime": "2026-12-07T08:00:00-03:00"},
        "end": {"dateTime": "2026-12-07T09:00:00-03:00"},
    })
    posts_antes = sum(1 for m, _, _ in pg_fluxo["chamadas_google"] if m == "POST")
    resp_conf2 = client.post(
        "/fluxo/confirmar",
        headers=h_ana,
        json={
            "proposta": plano2["proposta"],
            "sincronizar_agenda": True,
            "aprovacao_humana_explicita": True,
            "client_request_id": "pg17-req-conflito",
            "previa_agenda_id": plano2["previa_agenda_id"],
            "digest_agenda": plano2["digest_agenda"],
        },
    )
    assert resp_conf2.status_code == 200
    c2 = resp_conf2.json()
    assert c2["confirmado"] is True
    assert c2["destino"] == "produto"
    assert c2["sincronizacao_status"] == "conflito_versao"
    assert sum(1 for m, _, _ in pg_fluxo["chamadas_google"] if m == "POST") == posts_antes

    # Exclusão de conta apaga inclusive registros em app.fluxo_agenda_registros via CASCADE
    assert client.request("DELETE", "/conta", headers=h_ana, json={"senha": "senha-pg17-super-forte"}).status_code == 200
    with psycopg.connect(pg_fluxo["url"], autocommit=True) as conn:
        assert conn.execute(
            "SELECT count(*) FROM app.fluxo_agenda_registros WHERE estudante_id = %s",
            (ana_id,),
        ).fetchone()[0] == 0
