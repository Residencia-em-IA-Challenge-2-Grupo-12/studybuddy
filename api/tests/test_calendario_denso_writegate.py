"""Planejamento determinístico e confirmação com calendários densos, sem serviços externos."""

import json
from copy import deepcopy
from datetime import date, time, timedelta
from functools import partial
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.dependencias import get_maestro, get_repositorio_estudante, obter_servico
from app.infra.google_agenda import parse_evento_google
from app.main import app
from app.modules.agenda_escrita.claimed_calendar import ClaimedCalendar, bloco_evento_studybuddy
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.contratos import Janela, Material
from app.modules.agentes.research.agente import AgenteResearch
from app.modules.agentes.validation import AgenteValidation
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.fluxo import service as fluxo_service
from app.modules.jornada import service as jornada_service
from app.modules.jornada.estado import Estudante
from app.modules.jornada.integracao_agenda import observar_agenda
from app.modules.jornada.repositorio import CredencialEscrita, RepositorioJornadaSQLite
from test_fluxo_writegate import _blocos_exemplo, _MaestroFake

FIXTURE = json.loads(Path(__file__).with_name("fixtures").joinpath("calendarios_densos.json").read_text(encoding="utf-8"))
SEMANA = date.fromisoformat(FIXTURE["semana_inicio"])
DOMINGO = SEMANA + timedelta(days=6)
ESCOPO = "https://www.googleapis.com/auth/calendar.events"


class CalendarioDenso:
    def __init__(self, persona):
        agenda = FIXTURE["personas"][persona]
        self.calendar_id = agenda["calendars"][0]["id"]
        casos = [evento | {"calendarId": self.calendar_id} for evento in FIXTURE["casos_limite"]]
        self.eventos = {evento["id"]: deepcopy(evento) for evento in agenda["events"] + casos}
        self.mutacoes = []
        self.transport = httpx.MockTransport(self.responder)

    def externos(self):
        return {id_: deepcopy(e) for id_, e in self.eventos.items() if bloco_evento_studybuddy(e) is None}

    def responder(self, request):
        assert request.url.host == "www.googleapis.com"
        caminho = f"/calendar/v3/calendars/{self.calendar_id}/events"
        assert request.url.path == caminho or request.url.path.startswith(caminho + "/")
        id_ = request.url.path.removeprefix(caminho).strip("/")
        if request.method == "GET":
            if not id_:
                assert request.url.params["singleEvents"] == "true"
                assert request.url.params["timeMin"].startswith(SEMANA.isoformat())
                assert request.url.params["timeMax"].startswith(DOMINGO.isoformat())
                return httpx.Response(200, json={"items": list(self.eventos.values())})
            evento = self.eventos.get(id_)
            return httpx.Response(200, json=evento) if evento else httpx.Response(404)
        dados = json.loads(request.content) if request.content else {}
        id_ = id_ or dados["id"]
        self.mutacoes.append((request.method, id_))
        anterior = self.eventos.get(id_)
        if request.method == "POST":
            assert anterior is None and bloco_evento_studybuddy(dados)
        else:
            assert anterior and bloco_evento_studybuddy(anterior)
            assert request.headers["If-Match"] == anterior["etag"]
        if request.method == "DELETE":
            del self.eventos[id_]
            return httpx.Response(204)
        assert request.method in ("PATCH", "POST")
        evento = (anterior or {}) | dados | {"etag": f'"mutacao-{len(self.mutacoes)}"'}
        assert bloco_evento_studybuddy(evento)
        self.eventos[id_] = evento
        return httpx.Response(200, json=evento)


@pytest.mark.parametrize(("persona", "tamanho"), [("ana", 18), ("bruno", 24)])
def test_planejamento_respeita_ocupacao_e_os_casos_limite(persona, tamanho):
    calendario = CalendarioDenso(persona)
    agenda = ClaimedCalendar(
        estudante_id=persona, calendar_id=calendario.calendar_id, provedor="google_calendar",
        access_token=SecretStr("demo-offline"), obter_claim=lambda *_: None, transport=calendario.transport,
    )
    estudante = Estudante(
        id=persona, nome=persona, email=f"{persona}@example.test", sal=None, senha_hash=None, lgpd=None,
    )
    observar_agenda(agenda, estudante, SEMANA, DOMINGO, semana=SEMANA)
    assert len(estudante.etags_externos) == tamanho + 4 and len(estudante.blocos_agenda) == 1

    janela_dia_inteiro = Janela(dia=SEMANA + timedelta(days=5), inicio=time(0), fim=time(23, 59))
    assert parse_evento_google(calendario.eventos["dia-inteiro"]) == [janela_dia_inteiro]
    assert parse_evento_google(calendario.eventos["transparente"]) == []
    janelas_usuarios = [
        janela for evento in FIXTURE["personas"][persona]["events"] for janela in parse_evento_google(evento)
    ]
    janelas_esperadas = [
        *janelas_usuarios, janela_dia_inteiro,
        Janela(dia=SEMANA + timedelta(days=2), inicio=time(7, 15), fim=time(8)),
        Janela(dia=SEMANA + timedelta(days=1), inicio=time(23, 30), fim=time(23, 59)),
        Janela(dia=SEMANA + timedelta(days=2), inicio=time(0), fim=time(0, 30)),
    ]
    ocupados = [Janela.model_validate(j.model_dump()) for j in estudante.ocupados_agenda]
    assert sorted(ocupados, key=str) == sorted(janelas_esperadas, key=str)
    contexto = AgenteResearch().montar_contexto(
        persona, SEMANA, num_dias=7, persistir=False, ocupados_override=ocupados,
        materiais=[Material(id="m1", disciplina="Matemática", titulo="Revisão", carga="baixa",
                             horas_estimadas=4, dificuldade=2)],
    )
    assert any(
        j.dia == SEMANA + timedelta(days=3) and j.inicio <= time(7) and j.fim >= time(8)
        for j in contexto.livres
    )
    proposta = AgenteAnalysis().propor(contexto)
    assert proposta.blocos
    assert AgenteValidation().validar(proposta, contexto).status == "APROVADO"
    for bloco in proposta.blocos:
        assert any(
            j.dia == bloco.dia and j.inicio <= bloco.inicio < bloco.fim <= j.fim for j in contexto.livres
        )
        assert all(j.dia != bloco.dia or bloco.fim <= j.inicio or bloco.inicio >= j.fim for j in ocupados)


@pytest.fixture
def fluxo_denso(monkeypatch):
    class DataFixture(date):
        @classmethod
        def today(cls):
            return SEMANA

    monkeypatch.setattr(fluxo_service, "date", DataFixture)
    calendario = CalendarioDenso("bruno")
    repositorio = RepositorioJornadaSQLite(":memory:")
    estudantes = RepositorioEstudanteMemoria()
    servico = jornada_service.ServicoJornada(repositorio=repositorio)
    conta = repositorio.criar_conta(
        "bruno", "Bruno", "bruno@example.test", senha_sal=b"sal", senha_hash=b"hash", lgpd_versao="1",
    )
    sessao = repositorio.criar_sessao(conta.estudante_id)
    repositorio.salvar_credencial_escrita(CredencialEscrita(
        conta.estudante_id, "google_calendar", calendario.calendar_id, SecretStr("demo-offline"), ESCOPO,
    ))
    anterior = next(b for e in calendario.eventos.values() if (b := bloco_evento_studybuddy(e)))
    bloco1, bloco2 = _blocos_exemplo()
    blocos = [
        bloco1.model_copy(update={"inicio": time(7), "fim": time(8), "bloco_ocorrencia_id": anterior}),
        bloco2.model_copy(update={"inicio": time(7), "fim": time(8)}),
    ]
    maestro = _MaestroFake(blocos)
    estudantes.salvar_materiais("bruno", [
        Material(id=b.material_id, disciplina=b.disciplina, titulo=b.disciplina,
                 carga=b.carga, horas_estimadas=1, dificuldade=3) for b in blocos
    ])
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(jornada_service, "ClaimedCalendar", partial(ClaimedCalendar, transport=calendario.transport))
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)
    monkeypatch.setitem(app.dependency_overrides, get_repositorio_estudante, lambda: estudantes)
    monkeypatch.setitem(app.dependency_overrides, get_maestro, lambda: maestro)
    with TestClient(app, headers={"Authorization": f"Bearer {sessao.token.get_secret_value()}"}) as cliente:
        yield cliente, calendario, blocos


def _previa(cliente):
    resposta = cliente.post("/fluxo/plano", json={"semana_inicio": SEMANA.isoformat()})
    assert resposta.status_code == 200
    previa = resposta.json()
    assert previa["previa_agenda_id"] and previa["digest_agenda"]
    return previa


def _confirmar(cliente, previa, chave):
    resposta = cliente.post("/fluxo/confirmar", json={
        "proposta": previa["proposta"],
        "sincronizar_agenda": True,
        "aprovacao_humana_explicita": True,
        "client_request_id": chave,
        "previa_agenda_id": previa["previa_agenda_id"],
        "digest_agenda": previa["digest_agenda"],
    })
    assert resposta.status_code == 200
    return resposta.json()


def test_writegate_cria_edita_e_remove_somente_blocos_proprios(fluxo_denso):
    cliente, calendario, blocos = fluxo_denso
    externos = calendario.externos()
    assert len(externos) == 28
    existente = next(id_ for id_ in calendario.eventos if id_ not in externos)

    primeira = _confirmar(cliente, _previa(cliente), "denso-criar-editar")
    assert primeira["confirmado"] and primeira["sincronizacao_status"] == "sincronizado"
    assert primeira["sincronizacao_etag_verificado"]
    novos = calendario.eventos.keys() - externos.keys() - {existente}
    assert len(novos) == 1
    novo = novos.pop()
    assert calendario.mutacoes == [("PATCH", existente), ("POST", novo)]
    assert calendario.externos() == externos

    blocos.pop(0)
    segunda = _confirmar(cliente, _previa(cliente), "denso-remover")
    assert segunda["confirmado"] and segunda["sincronizacao_status"] == "sincronizado"
    assert segunda["sincronizacao_etag_verificado"]
    assert calendario.mutacoes[2:] == [("PATCH", novo), ("DELETE", existente)]
    assert existente not in calendario.eventos and novo in calendario.eventos
    assert calendario.externos() == externos


def test_writegate_detecta_edicao_de_um_unico_evento_externo(fluxo_denso):
    cliente, calendario, _ = fluxo_denso
    previa = _previa(cliente)
    id_ = next(iter(calendario.externos()))
    calendario.eventos[id_].update(summary="Compromisso renomeado", etag='"externo-revisado"')
    esperado = deepcopy(calendario.eventos)
    confirmacao = _confirmar(cliente, previa, "denso-conflito-etag")

    assert confirmacao["confirmado"] is True
    assert confirmacao["sincronizacao_status"] == "conflito_versao"
    assert confirmacao["destino"] == "produto" and not confirmacao["escrito_no_google_calendar"]
    assert calendario.eventos == esperado and calendario.mutacoes == []
    assert cliente.get("/fluxo/plano/confirmado", params={"semana_inicio": SEMANA.isoformat()}).status_code == 200
