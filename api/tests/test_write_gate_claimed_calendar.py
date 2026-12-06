from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.modules.agenda_escrita.calendarpit import (
    ESCOPO_CALENDARPIT, ClienteOAuthCalendarPit, ErroCalendarPitOAuth, autorizar_calendarpit, validar_origem_calendarpit,
)
from app.modules.agenda_escrita.claimed_calendar import (
    AprovacaoAgendaError, ClaimedCalendar, ConflitoVersaoAgendaError, ErroAgendaEscrita,
)
from app.modules.agenda_escrita.contratos import AcaoAgenda, ApprovalClaim, PassoEscrita, id_evento_studybuddy
from app.modules.agenda_escrita.write_gate import EstadoWriteGate, WriteGate, WriteGateError
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.service import event_id

ETAG = '"observado"'
BLOCO = "bloco-calculo"
EVENTO_ID = id_evento_studybuddy(BLOCO)
EVENTO = {
    "id": EVENTO_ID,
    "summary": "Cálculo",
    "extendedProperties": {"private": {"studybuddyOwner": "studybuddy", "studybuddyBlocoId": BLOCO}},
}
ALTERACAO = {"summary": "Cálculo II"}


@pytest.fixture
def repo():
    repositorio = RepositorioJornadaSQLite(":memory:")
    for titular in ("ana", "bia"):
        repositorio.criar_conta(titular, titular, f"{titular}@teste.org", senha_sal=b"s", senha_hash=b"h", lgpd_versao="1")
    return repositorio


def _acao(tipo, *, calendar_id="ana-calendar", **kwargs):
    campos = {
        "create": {"payload": EVENTO}, "patch": {"payload": ALTERACAO, "etag": ETAG}, "delete": {"etag": ETAG},
    }[tipo]
    return AcaoAgenda(
        acao_id=tipo, tipo=tipo, calendar_id=calendar_id, event_id=EVENTO_ID, **(campos | kwargs),
    )


def _claim(*acoes, **kwargs):
    campos = {
        "claim_id": "claim-1", "estudante_id": "ana", "plano_id": "plano-1", "secao": "semana_atual",
        "provedor": "calendarpit", "revisao_entrada": 1, "digest_agenda": "a" * 64,
        "aprovacao_humana_explicita": True, "status": "enviado",
        "acoes": acoes, "passos": tuple(PassoEscrita(acao_id=acao.acao_id, status="enviado") for acao in acoes),
    }
    return ApprovalClaim(**(campos | kwargs))


def _calendar(repo, responder, *, estudante="ana", provedor="calendarpit", gate=None):
    return ClaimedCalendar(
        estudante_id=estudante, calendar_id=f"{estudante}-calendar", provedor=provedor,
        access_token=SecretStr("agenda-token"), obter_claim=repo.obter_claim,
        origem="http://localhost:4173" if provedor == "calendarpit" else "",
        transport=httpx.MockTransport(responder), gate=gate or WriteGate(),
    )


def test_write_gate_isola_estudantes_e_recusa_drenagem_forcada_ativa():
    gate = WriteGate()
    iniciou, terminar = Event(), Event()

    def operacao():
        iniciou.set()
        assert terminar.wait(timeout=5)
        return "concluída"

    with ThreadPoolExecutor(max_workers=2) as pool:
        ativa = pool.submit(gate.run, "ana", operacao)
        assert iniciou.wait(timeout=5)
        try:
            assert gate.snapshot("ana") == EstadoWriteGate("open", True)
            with pytest.raises(WriteGateError, match="andamento"):
                gate.run("ana", lambda: pytest.fail("segunda escrita iniciou"))
            assert gate.run("bia", lambda: "outra escrita") == "outra escrita"
            with pytest.raises(WriteGateError, match="requisição ativa"):
                gate.drain("ana", force=True)
            assert gate.snapshot("ana") == EstadoWriteGate("draining", True)
            with pytest.raises(WriteGateError, match="drenando"):
                gate.run("ana", lambda: pytest.fail("escrita durante drenagem"))
            drenando = pool.submit(gate.drain, "ana")
            assert not drenando.done()
        finally:
            terminar.set()
        assert ativa.result(timeout=5) == "concluída"
        drenando.result(timeout=5)
    assert gate.snapshot("ana") == EstadoWriteGate("closed", False)
    assert gate.snapshot("bia") == EstadoWriteGate()
    gate.drain("ana")
    with pytest.raises(WriteGateError):
        gate.run("ana", lambda: None)


def test_write_gate_libera_apos_erro():
    gate = WriteGate()
    with pytest.raises(ValueError, match="provider"):
        with gate.escrita("ana"):
            raise ValueError("provider")
    assert gate.snapshot("ana") == EstadoWriteGate()
    assert gate.run("ana", lambda: 42) == 42


def test_cliente_serializa_escritas_entre_instancias(repo):
    repo.salvar_claim(_claim(_acao("create")))
    iniciou, terminar = Event(), Event()
    gate = WriteGate()

    def responder(request):
        assert request.method == "POST"
        iniciou.set()
        assert terminar.wait(timeout=5)
        return httpx.Response(201, json=EVENTO)

    primeiro = _calendar(repo, responder, gate=gate)
    segundo = _calendar(repo, lambda _: pytest.fail("houve escrita simultânea"), gate=gate)
    args = dict(event=EVENTO, claim_id="claim-1", acao_id="create")
    with ThreadPoolExecutor(max_workers=1) as pool:
        ativa = pool.submit(primeiro.create_approved_event, **args)
        try:
            assert iniciou.wait(timeout=5)
            with pytest.raises(WriteGateError, match="andamento"):
                segundo.create_approved_event(**args)
        finally:
            terminar.set()
        assert ativa.result(timeout=5) == EVENTO


def test_claim_persistido_autoriza_somente_eventos_exatos_auxiliado_por_if_match(repo):
    assert EVENTO_ID == event_id(SimpleNamespace(bloco_ocorrencia_id=BLOCO))
    repo.salvar_claim(_claim(*(_acao(tipo) for tipo in ("create", "patch", "delete"))))
    chamadas = []

    def responder(request):
        chamadas.append(request)
        assert request.headers["Authorization"] == "Bearer agenda-token"
        assert request.extensions["timeout"]["read"] == 15
        if request.method == "GET":
            return httpx.Response(200, json=EVENTO | {"etag": ETAG})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(201 if request.method == "POST" else 200, json=EVENTO)

    cliente = _calendar(repo, responder)
    assert "agenda-token" not in repr(cliente) and "agenda-token" not in str(cliente)
    assert cliente.create_approved_event(event=EVENTO, claim_id="claim-1", acao_id="create") == EVENTO
    assert cliente.patch_approved_event(
        event_id=EVENTO_ID, etag=ETAG, changes=ALTERACAO, claim_id="claim-1", acao_id="patch",
    ) == EVENTO
    cliente.delete_approved_event(event_id=EVENTO_ID, etag=ETAG, claim_id="claim-1", acao_id="delete")
    assert [r.method for r in chamadas] == ["POST", "GET", "PATCH", "GET", "DELETE"]
    assert {r.url.host for r in chamadas} == {"localhost"}
    raiz = "/calendar/v3/calendars/ana-calendar/events"
    assert chamadas[0].url.path == raiz and "If-Match" not in chamadas[0].headers
    assert all(r.url.path == f"{raiz}/{EVENTO_ID}" for r in chamadas[1:])
    assert chamadas[2].headers["If-Match"] == chamadas[4].headers["If-Match"] == ETAG
    assert json.loads(chamadas[0].content) == EVENTO and json.loads(chamadas[2].content) == ALTERACAO
    assert not chamadas[4].content


@pytest.mark.parametrize(("campos", "acao", "claim_id"), [
    ({}, "create", "outro-id"),
    ({"estudante_id": "bia"}, "create", "claim-1"),
    ({"provedor": "google_calendar"}, "create", "claim-1"),
    ({"status": "pendente"}, "create", "claim-1"),
    ({"passos": ()}, "create", "claim-1"),
    ({"passos": (PassoEscrita(acao_id="create", status="enviado"), PassoEscrita(acao_id="create", status="erro"))},
     "create", "claim-1"),
    ({}, "outro-acao", "claim-1"),
    ({"acoes": (_acao("create", calendar_id="outro-calendar"),)}, "create", "claim-1"),
    ({"acoes": (_acao("create", payload=EVENTO | {"summary": "outro"}),)}, "create", "claim-1"),
    ({"acoes": (_acao("create"), _acao("create"))}, "create", "claim-1"),
])
def test_claim_diferente_recusa_sem_requisicao_http(repo, campos, acao, claim_id):
    repo.salvar_claim(_claim(_acao("create"), **campos))
    cliente = _calendar(repo, lambda _: pytest.fail("houve requisição sem aprovação correspondente"))
    with pytest.raises(AprovacaoAgendaError):
        cliente.create_approved_event(event=EVENTO, claim_id=claim_id, acao_id=acao)


@pytest.mark.parametrize("aprovacao", [False, 1, "true"])
def test_claim_exige_aprovacao_booleana_explicita(aprovacao):
    with pytest.raises(ValidationError):
        _claim(_acao("create"), aprovacao_humana_explicita=aprovacao)


@pytest.mark.parametrize("etag", ["", "*", '"*"', " '* '", '"um","dois"', "W/\"fraco\"", "tag\nOutra"])
def test_delete_recusa_etag_generico_ou_multiplo(repo, etag):
    cliente = _calendar(repo, lambda _: pytest.fail("houve requisição sem If-Match específico"))
    with pytest.raises(AprovacaoAgendaError, match="ETag específico"):
        cliente.delete_approved_event(event_id=EVENTO_ID, etag=etag, claim_id="claim-1", acao_id="delete")


@pytest.mark.parametrize("metodo", ["patch", "delete"])
@pytest.mark.parametrize("privadas", [{}, {"studybuddyOwner": "outro", "studybuddyBlocoId": BLOCO},
                                      {"studybuddyOwner": "studybuddy", "studybuddyBlocoId": "outro-bloco"}])
def test_patch_e_delete_recusam_evento_com_posse_invalida(repo, metodo, privadas):
    repo.salvar_claim(_claim(_acao(metodo)))
    chamadas = []

    def responder(request):
        chamadas.append(request.method)
        return httpx.Response(200, json=EVENTO | {"etag": ETAG, "extendedProperties": {"private": privadas}})

    cliente = _calendar(repo, responder)
    args = dict(event_id=EVENTO_ID, etag=ETAG, claim_id="claim-1", acao_id=metodo)
    with pytest.raises(AprovacaoAgendaError, match="não pertence"):
        if metodo == "patch":
            cliente.patch_approved_event(changes=ALTERACAO, **args)
        else:
            cliente.delete_approved_event(**args)
    assert chamadas == ["GET"]


def test_recusa_criar_id_nao_deterministico_e_patch_para_remover_posse(repo):
    alteracao = {"extendedProperties": None}
    repo.salvar_claim(_claim(_acao("patch", payload=alteracao)))
    chamadas = []

    def responder(request):
        chamadas.append(request.method)
        return httpx.Response(200, json=EVENTO | {"etag": ETAG})

    cliente = _calendar(repo, responder)
    with pytest.raises(AprovacaoAgendaError):
        cliente.create_approved_event(event=EVENTO | {"id": "sb" + "0" * 32}, claim_id="claim-1", acao_id="create")
    with pytest.raises(AprovacaoAgendaError):
        cliente.patch_approved_event(event_id=EVENTO_ID, etag=ETAG, changes=alteracao, claim_id="claim-1", acao_id="patch")
    assert chamadas == ["GET"]


@pytest.mark.parametrize(("atual", "status", "esperado"), [
    ('"mudou"', 200, ["GET"]), (ETAG, 409, ["GET", "PATCH"]), (ETAG, 412, ["GET", "PATCH"]),
])
def test_deriva_de_etag_e_conflitos_do_servidor(repo, atual, status, esperado):
    repo.salvar_claim(_claim(_acao("patch")))
    chamadas = []

    def responder(request):
        chamadas.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json=EVENTO | {"etag": atual})
        assert request.headers["If-Match"] == ETAG
        return httpx.Response(status)

    cliente = _calendar(repo, responder)
    with pytest.raises(ConflitoVersaoAgendaError) as erro:
        cliente.patch_approved_event(event_id=EVENTO_ID, etag=ETAG, changes=ALTERACAO, claim_id="claim-1", acao_id="patch")
    assert erro.value.codigo == "conflito_versao" and chamadas == esperado
    assert erro.value.status == (status if status >= 400 else None)


def test_associacao_de_etag_exata_e_reverificacao_apos_leitura(repo):
    repo.salvar_claim(_claim(_acao("delete")))
    chamadas = []

    def responder(request):
        chamadas.append(request.method)
        repo.registrar_passo_claim("ana", "claim-1", PassoEscrita(acao_id="delete", status="erro"),
                                  status_anterior="enviado", status="erro", etag_verificado=False)
        return httpx.Response(200, json=EVENTO | {"etag": ETAG})

    cliente = _calendar(repo, responder)
    for etag in ('"diferente"', ETAG):
        with pytest.raises(AprovacaoAgendaError):
            cliente.delete_approved_event(event_id=EVENTO_ID, etag=etag, claim_id="claim-1", acao_id="delete")
    assert chamadas == ["GET"]


def test_listagem_paginada_freebusy_e_sem_redirect_ou_endpoint_administrativo(repo):
    chamadas = []

    def responder(request):
        chamadas.append(request)
        assert request.url.host == "www.googleapis.com" and request.url.scheme == "https"
        if request.url.path == "/calendar/v3/freeBusy":
            assert request.method == "POST" and "If-Match" not in request.headers
            assert json.loads(request.content)["items"] == [{"id": "ana-calendar"}]
            return httpx.Response(200, json={"calendars": {}})
        assert request.method == "GET"
        if request.url.path.endswith("/redirect"):
            return httpx.Response(302, headers={"Location": "https://externo.test/"})
        if request.url.params.get("pageToken") is None:
            return httpx.Response(200, json={"items": [{"id": 1}], "nextPageToken": "token"})
        return httpx.Response(200, json={"items": [{"id": 2}]})

    cliente = _calendar(repo, responder, provedor="google_calendar")
    assert cliente.list_events(singleEvents=True) == [{"id": 1}, {"id": 2}]
    assert cliente.free_busy(time_min="2026-12-06T00:00:00Z", time_max="2026-12-07T00:00:00Z") == {"calendars": {}}
    with pytest.raises(ErroAgendaEscrita, match="HTTP 302"):
        cliente.get_event("redirect")
    with pytest.raises(ValueError):
        cliente.get_event("../../settings")
    with pytest.raises(ValueError):
        cliente.list_events(endpoint="/__calendarpit/state")
    assert len(chamadas) == 4
    assert chamadas[0].url.params["singleEvents"] == "true"
    assert chamadas[1].url.params["pageToken"] == "token"


@pytest.mark.parametrize(("repetir", "total"), [(True, 2), (False, 100)])
def test_listagem_falha_se_truncada_ou_com_ciclo(repo, repetir, total):
    requisicoes = []

    def responder(request):
        requisicoes.append(request)
        return httpx.Response(200, json={"items": [], "nextPageToken": str(1 if repetir else len(requisicoes))})

    with pytest.raises(ErroAgendaEscrita, match="repetido" if repetir else "100 páginas"):
        _calendar(repo, responder).list_events()
    assert len(requisicoes) == total


@pytest.mark.parametrize("origem", [
    "https://localhost:4173", "http://127.0.0.1", "http://127.0.0.1:99999", "http://127.0.0.1:4173#",
    "http://localhost:4173/?url=http://externo.test", "http://localhost:4173/api", "http://localhost:4173//",
    "http://calendarpit:4173", "http://calendarpit:4174", "http://localhost:4173@externo.test",
    "http://localhost.externo.test:4173", "http://169.254.169.254:4173", " http://localhost:4173",
])
def test_calendarpit_rejeita_origens_nao_autorizadas(origem):
    with pytest.raises(ValueError):
        validar_origem_calendarpit(origem)


@pytest.mark.parametrize(("origem", "modo"), [
    ("http://localhost:4173", "loopback"), ("http://127.0.0.1:4173", "loopback"),
    ("http://[::1]:4173", "loopback"), ("http://calendarpit:4173", "compose-eval"),
])
def test_calendarpit_oauth_sintetico_usa_consent_e_inspeciona_callback(origem, modo):
    assert validar_origem_calendarpit(origem + "/", modo=modo) == origem
    callback = "http://127.0.0.1:4180/callback"
    cliente = ClienteOAuthCalendarPit("client", SecretStr("segredo-sintetico"), (callback,))
    requisicoes = []
    parametros = {}

    def responder(request):
        requisicoes.append(request)
        assert str(request.url).startswith(f"{origem}/oauth/")
        assert request.extensions["timeout"]["read"] == 5
        if request.method == "GET":
            assert request.url.path == "/oauth/authorize" and request.url.params["scope"] == ESCOPO_CALENDARPIT
            assert request.url.params["redirect_uri"] == callback
            parametros["state"] = request.url.params["state"]
            return httpx.Response(200, text='<input type="hidden" name="consent" value="nonce-consent">')
        form = parse_qs(request.content.decode())
        if request.url.path == "/oauth/authorize":
            assert request.headers["Origin"] == origem
            assert form == {"consent": ["nonce-consent"], "user_id": ["ana"], "decision": ["approve"]}
            query = urlencode(parametros | {"code": "codigo-sintetico"})
            return httpx.Response(302, headers={"Location": f"{callback}?{query}"})
        assert request.url.path == "/oauth/token"
        assert form == {
            "grant_type": ["authorization_code"], "code": ["codigo-sintetico"], "redirect_uri": [callback],
            "client_id": ["client"], "client_secret": ["segredo-sintetico"],
        }
        return httpx.Response(200, json={"access_token": "token-sintetico"})

    token = autorizar_calendarpit(
        origem=origem, modo=modo, estudante_id="ana", cliente=cliente,
        redirect_uri=callback, transport=httpx.MockTransport(responder),
    )
    assert token.get_secret_value() == "token-sintetico"
    assert "token-sintetico" not in repr(token) and "segredo-sintetico" not in str(cliente)
    assert [r.method for r in requisicoes] == ["GET", "POST", "POST"]


@pytest.mark.parametrize("destino", [
    "http://externo.test:4180/callback?state={state}&code=abc",
    "http://127.0.0.1:4180/outro?state={state}&code=abc",
    "http://127.0.0.1:4180/callback?state=errado&code=abc",
    "http://127.0.0.1:4180/callback?state={state}&state={state}&code=abc",
    "http://127.0.0.1:4180/callback?state={state}&code=abc#",
])
def test_calendarpit_oauth_rejeita_callback_incorreto_sem_trocar_codigo(destino):
    callback = "http://127.0.0.1:4180/callback"
    cliente = ClienteOAuthCalendarPit("client", SecretStr("segredo"), (callback,))
    estados = []

    def responder(request):
        assert request.url.path == "/oauth/authorize"
        if request.method == "GET":
            estados.append(request.url.params["state"])
            return httpx.Response(200, text='<input name="consent" value="nonce">')
        return httpx.Response(302, headers={"Location": destino.format(state=estados[0])})

    with pytest.raises(ErroCalendarPitOAuth):
        autorizar_calendarpit(origem="http://127.0.0.1:4173", estudante_id="ana", cliente=cliente,
                             redirect_uri=callback, transport=httpx.MockTransport(responder))
