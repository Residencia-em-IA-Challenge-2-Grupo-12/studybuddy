"""Logs em JSON com request_id ([11.1]) e formato único de erro ([11.2])."""

from __future__ import annotations

import io
import json
import logging

import httpx
import ollama
import psycopg
import pytest
from fastapi.testclient import TestClient
from test_jornada import SEMANA, jornada  # noqa: F401  (fixture)

from app.core import logs
from app.core.config import settings
from app.dependencias import get_maestro, get_repositorio_estudante
from app.main import app
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria

EMAIL, SENHA = "bia@exemplo.org", "senha-bem-longa-2"


@pytest.fixture
def saida_logs():
    """Captura o que o formato JSON escreveria, sem depender do handler do terminal."""
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logs.FormatoJson())
    raiz = logging.getLogger("studybuddy")
    nivel = raiz.level
    raiz.addHandler(handler)
    raiz.setLevel(logging.INFO)
    try:
        yield lambda: [json.loads(linha) for linha in buffer.getvalue().splitlines() if linha.strip()]
    finally:
        raiz.removeHandler(handler)
        raiz.setLevel(nivel)


# ---------------------------------------------------------------- [11.1]
def test_plano_gera_logs_encadeados_pelo_request_id_e_sem_dado_sensivel(jornada, saida_logs):  # noqa: F811
    client, _, _ = jornada
    r = client.post("/conta/cadastro", json={"email": EMAIL, "senha": SENHA, "nome": "Bia",
                                             "consentimento": True, "termo_versao": TERMO_VERSAO})
    token = r.json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    client.post("/fluxo/contexto", headers=h, json={"cronotipo": "matutino", "semana_inicio": SEMANA.isoformat()})
    client.post("/fluxo/materiais", headers=h, json={"materiais": [
        {"id": "m1", "disciplina": "Física", "titulo": "Ondas", "carga": "alta", "horas_estimadas": 2,
         "dificuldade": 3}]})

    r = client.post("/fluxo/plano", headers={**h, "X-Request-ID": "rid-plano-1"},
                    json={"semana_inicio": SEMANA.isoformat()})
    assert r.status_code == 200 and r.headers["X-Request-ID"] == "rid-plano-1"

    linhas = saida_logs()
    do_plano = [l for l in linhas if l["request_id"] == "rid-plano-1"]
    etapas = [l for l in do_plano if l["mensagem"] == "etapa"]
    assert {e["agente"] for e in etapas} >= {"Analysis", "Validation"}
    assert all("duracao_s" in e and e["rota"] == "planejar" for e in etapas)
    assert any(l["mensagem"] == "plano" and l["aprovado"] is True for l in do_plano)
    assert any(l["mensagem"] == "requisicao" and l["rota"] == "/fluxo/plano" and l["status"] == 200 for l in do_plano)

    tudo = "\n".join(json.dumps(l, ensure_ascii=False) for l in linhas)
    for segredo in (EMAIL, SENHA, token):
        assert segredo not in tudo


def test_formato_json_mascara_a_mensagem_remove_campos_proibidos_e_usa_o_pseudonimo(saida_logs):
    marca = logs.estudante_pseudonimo.set("pseudo-123")
    try:
        logging.getLogger("studybuddy.teste").info(
            "contato de ana@exemplo.org, cpf 123.456.789-09",
            extra={"senha": "nao-pode", "dados": {"token": "abc", "minutos": 30}, "obs": "tel (11) 98888-7777"})
    finally:
        logs.estudante_pseudonimo.reset(marca)
    (linha,) = [l for l in saida_logs() if l["logger"] == "studybuddy.teste"]
    assert linha["estudante"] == "pseudo-123"
    assert linha["mensagem"] == "contato de [email], cpf [cpf]"
    assert linha["senha"] == "[removido]" and linha["dados"] == {"token": "[removido]", "minutos": 30}
    assert "98888" not in linha["obs"]


# ---------------------------------------------------------------- [11.2]
@pytest.fixture
def cliente():
    return TestClient(app)


def test_rota_inexistente_sai_no_formato_unico(cliente):
    r = cliente.get("/nao-existe", headers={"X-Request-ID": "rid-404"})
    assert r.status_code == 404
    assert r.json() == {"codigo": "nao_encontrado", "mensagem": "Not Found", "detail": "Not Found",
                        "request_id": "rid-404"}


def test_sem_sessao_vira_401_com_codigo(cliente, monkeypatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    r = cliente.get("/fluxo/perfil")
    assert r.status_code == 401
    corpo = r.json()
    assert corpo["codigo"] == "nao_autenticado" and corpo["detail"] == corpo["mensagem"] and corpo["request_id"]


def test_validacao_nao_devolve_o_que_foi_digitado(cliente):
    r = cliente.post("/conta/cadastro", json={"email": "nao-e-email", "senha": "curta-secreta", "nome": "X",
                                              "consentimento": "talvez"})
    assert r.status_code == 422
    corpo = r.json()
    assert corpo["codigo"] == "entrada_invalida" and isinstance(corpo["detail"], list) and corpo["detail"]
    assert all(set(e) == {"loc", "msg", "type"} for e in corpo["detail"])
    assert "curta-secreta" not in r.text and "nao-e-email" not in r.text


class _MaestroQueFalha:
    research = object()  # o service não monta o Research de verdade

    def __init__(self, erro: Exception):
        self.erro = erro

    def planejar(self, *_a, **_kw):
        raise self.erro


@pytest.mark.parametrize(("erro", "status", "codigo"), [
    (httpx.ReadTimeout("lento"), 504, "tempo_esgotado"),
    (httpx.ConnectError("recusada"), 503, "modelo_indisponivel"),
    (ollama.ResponseError("model 'x' not found"), 503, "modelo_indisponivel"),
    (psycopg.OperationalError("connection refused em postgresql://u:senha@db"), 503, "banco_indisponivel"),
    (RuntimeError("detalhe interno: postgresql://u:senha@db"), 500, "erro_interno"),
])
def test_cada_tipo_de_erro_sai_mapeado_e_sem_stack_trace(cliente, monkeypatch, erro, status, codigo):
    monkeypatch.setattr(settings, "auth_obrigatoria", False)
    repo = RepositorioEstudanteMemoria()
    app.dependency_overrides[get_repositorio_estudante] = lambda: repo
    app.dependency_overrides[get_maestro] = lambda: _MaestroQueFalha(erro)
    try:
        r = cliente.post("/fluxo/plano", headers={"X-Estudante-Id": "est-erro", "X-Request-ID": "rid-erro"})
    finally:
        app.dependency_overrides.pop(get_repositorio_estudante, None)
        app.dependency_overrides.pop(get_maestro, None)
    assert r.status_code == status
    corpo = r.json()
    assert corpo["codigo"] == codigo and corpo["request_id"] == "rid-erro" and r.headers["X-Request-ID"] == "rid-erro"
    assert "Traceback" not in r.text and "senha" not in r.text and "detalhe interno" not in r.text


def test_health_diz_o_que_esta_fora(cliente, monkeypatch):
    from app.infra import saude
    from app.modules.rag import repository

    monkeypatch.setattr(saude, "ollama", lambda: "indisponivel")
    monkeypatch.setattr(saude, "postgres", lambda: "indisponivel")
    monkeypatch.setattr(repository, "status_indice", lambda: {"existe": False})
    corpo = cliente.get("/health").json()
    assert corpo["status"] == "degraded" and corpo["fora_do_ar"] == ["ollama", "postgres", "indice"]


def test_health_sem_banco_configurado_usa_memoria_e_nao_degrada(cliente, monkeypatch):
    from app.infra import saude
    from app.modules.rag import repository

    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(saude, "ollama", lambda: "ok")
    monkeypatch.setattr(repository, "status_indice", lambda: {"existe": True})
    corpo = cliente.get("/health").json()
    assert corpo["postgres"] == "nao_configurado" and corpo["status"] == "ok" and corpo["fora_do_ar"] == []
