"""Conta, login e isolamento ([8.2]); consentimento e exclusão de conta ([8.3])."""

from __future__ import annotations

import asyncio
import logging
from threading import Event

import pytest
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from app.core import rastreio
from app.core.config import settings
from app.main import app
from app.modules.assistente import service as assistente_service
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.conta.repositorio_memoria import RepositorioContasMemoria
from app.dependencias import get_repositorio_contas
from app.modules.conta.termo import TERMO_VERSAO
from app.dependencias import get_repositorio_estudante
from app.dependencias import get_repositorio_vetorial

SENHA = "senha-bem-longa-1"


class VetorialFalso:
    def __init__(self):
        self.colecoes = {"est": 1}
        self.excluidos: list[str] = []

    def excluir_estudante(self, estudante_id):
        self.excluidos.append(estudante_id)
        return True


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    repo, contas, vetorial = RepositorioEstudanteMemoria(), RepositorioContasMemoria(), VetorialFalso()
    app.dependency_overrides.update({get_repositorio_estudante: lambda: repo, get_repositorio_contas: lambda: contas,
                                     get_repositorio_vetorial: lambda: vetorial})
    try:
        yield TestClient(app), repo, contas, vetorial
    finally:
        for dep in (get_repositorio_estudante, get_repositorio_contas, get_repositorio_vetorial):
            app.dependency_overrides.pop(dep, None)


def _cadastrar(client, email="ana@exemplo.org", **kw):
    corpo = {"email": email, "senha": SENHA, "nome": "Ana", "consentimento": True, "termo_versao": TERMO_VERSAO, **kw}
    return client.post("/conta/cadastro", json=corpo)


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


ONBOARDING = {"cronotipo": "matutino", "sono": {"inicio": "23:00", "fim": "07:00"},
              "refeicoes": {"cafe": "07:30", "almoco": "12:00", "jantar": "19:00"}}


# ---------------------------------------------------------------- [8.2]
def test_rota_da_jornada_sem_token_responde_401(cliente):
    client = cliente[0]
    for metodo, rota in [("get", "/fluxo/perfil"), ("post", "/fluxo/plano"), ("get", "/fluxo/materiais"),
                         ("get", "/conta/eu")]:
        r = getattr(client, metodo)(rota)
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer", rota


def test_token_invalido_responde_401(cliente):
    r = cliente[0].get("/fluxo/perfil", headers=_auth("token-inventado"))
    assert r.status_code == 401


def test_cadastro_login_e_sessao(cliente):
    client = cliente[0]
    r = _cadastrar(client)
    assert r.status_code == 201
    sessao = r.json()
    assert client.get("/conta/eu", headers=_auth(sessao["token"])).json()["email"] == "ana@exemplo.org"

    assert _cadastrar(client, email="ANA@exemplo.org").status_code == 409  # e-mail sem diferenciar maiúsculas
    assert client.post("/conta/login", json={"email": "ana@exemplo.org", "senha": "errada!!"}).status_code == 401
    assert client.post("/conta/login", json={"email": "nao@existe.org", "senha": SENHA}).status_code == 401
    login = client.post("/conta/login", json={"email": "Ana@Exemplo.org", "senha": SENHA})
    assert login.status_code == 200 and login.json()["estudante_id"] == sessao["estudante_id"]

    client.post("/conta/sair", headers=_auth(login.json()["token"]))
    assert client.get("/conta/eu", headers=_auth(login.json()["token"])).status_code == 401


def test_assistente_lento_nao_bloqueia_jornada_nem_logout(monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    sessao = _cadastrar(TestClient(app)).json()
    headers = _auth(sessao["token"])
    iniciou, liberar = Event(), Event()

    def responder_lentamente(_pergunta, _pipeline, *, estudante_id, **_kwargs):
        assert estudante_id == rastreio.estudante.get() == sessao["estudante_id"]
        iniciou.set()
        assert liberar.wait(timeout=15)
        raise RuntimeError("Ollama indisponível no teste")

    monkeypatch.setattr(assistente_service, "responder", responder_lentamente)

    async def exercitar_requisicoes():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            assistente = asyncio.create_task(client.post(
                "/assistente/perguntar", headers=headers, json={"pergunta": "Como organizar meus estudos?"},
            ))
            try:
                assert await asyncio.to_thread(iniciou.wait, 5)
                eu = await asyncio.wait_for(client.get("/api/v1/eu", headers=headers), timeout=5)
                assert eu.status_code == 200, eu.text
                sair = await asyncio.wait_for(client.post("/conta/sair", headers=headers), timeout=5)
                assert sair.status_code == 204, sair.text
                assert not assistente.done()
            finally:
                liberar.set()
                resposta = await assistente
            assert resposta.status_code == 503
            assert (await client.get("/conta/eu", headers=headers)).status_code == 401

    asyncio.run(exercitar_requisicoes())


def test_um_estudante_nao_le_nem_altera_dados_de_outro(cliente):
    client = cliente[0]
    ana, bia = _cadastrar(client).json(), _cadastrar(client, email="bia@exemplo.org").json()
    client.post("/fluxo/contexto", json=ONBOARDING, headers=_auth(ana["token"]))
    client.post("/fluxo/materiais/itens", headers=_auth(ana["token"]), json={
        "disciplina": "Cálculo", "titulo": "Integrais", "carga": "alta", "horas_estimadas": 2, "dificuldade": 3})
    material = client.get("/fluxo/materiais", headers=_auth(ana["token"])).json()[0]

    # Bia não vê o perfil nem os materiais da Ana, nem pelo header antigo nem pela query
    cabecalho = {**_auth(bia["token"]), "X-Estudante-Id": ana["estudante_id"]}
    assert client.get("/fluxo/perfil", headers=cabecalho).status_code == 404
    assert client.get("/fluxo/materiais", headers=cabecalho, params={"estudante_id": ana["estudante_id"]}).json() == []
    # nem altera ou apaga o material dela
    assert client.delete(f"/fluxo/materiais/{material['id']}", headers=cabecalho).status_code == 404
    assert len(client.get("/fluxo/materiais", headers=_auth(ana["token"])).json()) == 1


def test_senha_nunca_aparece_em_resposta_nem_em_log(cliente, caplog):
    client, _, contas, _ = cliente
    with caplog.at_level(logging.DEBUG):
        respostas = [_cadastrar(client), client.post("/conta/login", json={"email": "ana@exemplo.org", "senha": SENHA})]
        respostas.append(client.get("/conta/eu", headers=_auth(respostas[0].json()["token"])))
    assert all(SENHA not in r.text for r in respostas)
    assert SENHA not in caplog.text and "ana@exemplo.org" not in caplog.text
    _, guardado = contas.por_email("ana@exemplo.org")
    assert guardado.startswith("scrypt$") and SENHA not in guardado


# ---------------------------------------------------------------- [8.3]
def test_sem_consentimento_nao_ha_cadastro(cliente):
    client = cliente[0]
    assert _cadastrar(client, consentimento=False).status_code == 422
    assert _cadastrar(client, termo_versao="versao-velha").status_code == 409
    assert client.post("/conta/login", json={"email": "ana@exemplo.org", "senha": SENHA}).status_code == 401


def test_cadastro_grava_versao_do_termo_e_data(cliente):
    client = cliente[0]
    token = _cadastrar(client).json()["token"]
    eu = client.get("/conta/eu", headers=_auth(token)).json()
    assert eu["termo_versao"] == TERMO_VERSAO and eu["consentido_em"]
    termo = client.get("/conta/termo").json()
    assert termo["versao"] == TERMO_VERSAO and "90 dias" in termo["texto"]


def test_exclusao_apaga_tudo_do_estudante_e_nada_de_outro(cliente):
    client, repo, contas, vetorial = cliente
    ana, bia = _cadastrar(client).json(), _cadastrar(client, email="bia@exemplo.org").json()
    for s in (ana, bia):
        h = _auth(s["token"])
        client.post("/fluxo/contexto", json=ONBOARDING, headers=h)
        client.post("/fluxo/checkin", headers=h, json={"energia": 3, "horas_sono": 7, "estresse": 2})
        client.post("/fluxo/materiais/itens", headers=h, json={
            "disciplina": "Física", "titulo": "Ondas", "carga": "alta", "horas_estimadas": 2, "dificuldade": 3,
            "prazo": "2026-12-20"})
        client.post("/fluxo/compromissos", headers=h, json={
            "titulo": "Trabalho", "dias_semana": [0, 1], "inicio": "08:00", "fim": "12:00"})
        client.post("/fluxo/confirmar", headers=h, json={})
    marca = rastreio.estudante.set(ana["estudante_id"])
    try:
        rastreio.registrar(agente="Teste", modelo="m", prompt="p", resposta="r", json_valido=True, latencia_s=0.1)
    finally:
        rastreio.estudante.reset(marca)
    assert repo.contar_dados_do_estudante(ana["estudante_id"]) > 4

    assert client.request("DELETE", "/conta", headers=_auth(ana["token"]), json={"senha": "errada!!"}).status_code == 403
    r = client.request("DELETE", "/conta", headers=_auth(ana["token"]), json={"senha": SENHA})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["linhas_apagadas"] > 4 and corpo["colecao_de_materiais_apagada"] and corpo["chamadas_de_llm_apagadas"] == 1

    assert repo.contar_dados_do_estudante(ana["estudante_id"]) == 0
    assert not contas.existe(ana["estudante_id"]) and vetorial.excluidos == [ana["estudante_id"]]
    assert client.get("/fluxo/perfil", headers=_auth(ana["token"])).status_code == 401  # sessão morreu junto
    assert repo.contar_dados_do_estudante(bia["estudante_id"]) > 4  # a outra conta fica intacta
