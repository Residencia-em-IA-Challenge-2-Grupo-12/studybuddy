"""Contrato HTTP do login Google e do consentimento pendente (#225)."""

import os
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.dependencias import obter_servico
from app.core.config import Settings, settings
from app.main import app
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.jornada.google_auth import GoogleAuth
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres
from app.modules.jornada.service import ServicoJornada
from test_google_auth_lgpd import ProvedorGoogle, chaves


@pytest.fixture(params=[
    "sqlite",
    pytest.param("pg17", marks=pytest.mark.skipif(
        not os.environ.get("RAG_TEST_DATABASE_URL"), reason="requer Postgres 17",
    )),
])
def ambiente_conta_google(request, monkeypatch, tmp_path, chaves):
    relogio = [datetime.now(UTC)]
    if request.param == "pg17":
        url = os.environ["RAG_TEST_DATABASE_URL"]
        monkeypatch.setattr(settings, "database_url", url)
        repo = RepositorioJornadaPostgres(url, agora=lambda: relogio[0])
    else:
        repo = RepositorioJornadaSQLite(tmp_path / "contas.db", agora=lambda: relogio[0])
    provedor = ProvedorGoogle(chaves)
    config = Settings(
        _env_file=None, google_oauth_client_id="aplicacao", google_oauth_client_secret="segredo-do-cliente",
        google_oauth_redirect_uri="http://localhost:8000/api/v1/auth/google/callback",
    )
    auth = GoogleAuth(repo, config=config, transport=httpx.MockTransport(provedor))
    servico = ServicoJornada(repositorio=repo, google_auth=auth)
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:3000")
    monkeypatch.setattr(settings, "cors_origins", [settings.frontend_url])
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)
    with TestClient(app, follow_redirects=False) as cliente:
        yield cliente, repo, provedor, relogio, config


def _iniciar(cliente, provedor):
    inicio = cliente.get("/conta/google/iniciar")
    assert inicio.status_code == 200
    cookie = inicio.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/conta/google/callback" in cookie
    assert inicio.headers["Cache-Control"] == "no-store"
    assert inicio.headers["Referrer-Policy"] == "no-referrer"
    state = provedor.iniciar(inicio.json()["url_autorizacao"])
    assert provedor.params["redirect_uri"] == "http://localhost:8000/conta/google/callback"
    assert state not in cookie
    return state


def _autenticar(cliente, provedor, *, html=False):
    state = _iniciar(cliente, provedor)
    retorno = cliente.get(
        "/conta/google/callback", params={"state": state, "code": "autorizado"},
        headers={"Accept": "text/html" if html else "application/json"},
    )
    assert "Max-Age=0" in retorno.headers["Set-Cookie"]
    assert retorno.headers["Cache-Control"] == "no-store"
    assert retorno.headers["Referrer-Policy"] == "no-referrer"
    if html:
        assert retorno.status_code == 303
        url = urlsplit(retorno.headers["Location"])
        assert (url.netloc, url.path, url.query) == ("localhost:3000", "/auth/google/retorno", "")
        codigo = parse_qs(url.fragment)["codigo"][0]
    else:
        assert retorno.status_code == 200
        codigo = retorno.json()["codigo"]
    sessao = cliente.post("/conta/google/trocar", json={"codigo": codigo})
    assert sessao.status_code == 200
    assert sessao.headers["Cache-Control"] == "no-store"
    assert datetime.fromisoformat(sessao.json()["expira_em"]) > datetime.now(UTC)
    assert cliente.post("/conta/google/trocar", json={"codigo": codigo}).status_code == 400
    return sessao.json()


def test_google_pendente_consentimento_reautenticacao_e_exclusao(ambiente_conta_google):
    cliente, repo, provedor, relogio, _ = ambiente_conta_google
    primeira = _autenticar(cliente, provedor, html=True)
    titular = primeira["estudante_id"]
    cliente.headers["Authorization"] = f"Bearer {primeira['token']}"
    conta = cliente.get("/conta/eu").json()
    assert not conta["tem_senha"] and conta["lgpd_pendente"]
    for rota in (
        "/fluxo/perfil", "/assistente/mensagem", "/multimodal/extrair",
        "/maestro/sessoes/atual", f"/estudantes/{titular}/notificacoes",
    ):
        bloqueada = cliente.get(rota)
        assert bloqueada.status_code == 403
        assert bloqueada.json()["erro"]["codigo"] == "CONSENTIMENTO_LGPD_PENDENTE"
    exportacao = cliente.get("/conta/exportacao")
    assert exportacao.status_code == 200 and not exportacao.json()["conta"]["tem_senha"]
    assert cliente.post("/conta/consentimento/aceitar", json={"termo_versao": "antigo"}).status_code == 409
    aceite = cliente.post("/conta/consentimento/aceitar", json={"termo_versao": TERMO_VERSAO})
    assert aceite.status_code == 200 and not aceite.json()["lgpd_pendente"]
    assert cliente.put("/fluxo/perfil", json={"nome": "Ana"}).status_code == 200
    assert cliente.get("/fluxo/perfil").json()["nome"] == "Ana"
    relogio[0] += timedelta(minutes=settings.reautenticacao_exclusao_minutos, seconds=1)
    repetido = cliente.post("/conta/consentimento/aceitar", json={"termo_versao": TERMO_VERSAO})
    assert repetido.json()["consentido_em"] == aceite.json()["consentido_em"]
    stale = cliente.delete("/conta")
    assert stale.status_code == 403 and "Google" in stale.json()["detail"]
    assert repo.obter_conta(titular) is not None

    nova = _autenticar(cliente, provedor)
    assert nova["estudante_id"] == titular
    cliente.headers["Authorization"] = f"Bearer {nova['token']}"
    assert cliente.delete("/conta").status_code == 200
    assert repo.obter_conta(titular) is None
    assert repo.resolver_sessao(primeira["token"]) is None
    assert repo.resolver_sessao(nova["token"]) is None
    if isinstance(repo, RepositorioJornadaPostgres):
        with repo.conexao() as conn:
            for tabela in ("sessoes", "estudantes", "jornada_oauth_trocas"):
                assert conn.execute(
                    f"SELECT count(*) FROM app.{tabela} WHERE estudante_id = %s", (titular,),
                ).fetchone()["count"] == 0


def test_google_csrf_cancelamento_e_configuracao(ambiente_conta_google, monkeypatch):
    cliente, _, provedor, _, config = ambiente_conta_google
    state = _iniciar(cliente, provedor)
    rota = "/conta/google/callback"
    csrf = cliente.get(rota, params={"state": state + "x", "code": "autorizado"})
    assert csrf.status_code == 403 and not provedor.requisicoes
    assert "Max-Age=0" in csrf.headers["Set-Cookie"]

    state = _iniciar(cliente, provedor)
    negado = cliente.get(rota, params={"state": state, "error": "access_denied"}, headers={"Accept": "text/html"})
    assert negado.status_code == 303
    assert negado.headers["Location"] == "http://localhost:3000/entrar?erro_google=access_denied"
    assert "Max-Age=0" in negado.headers["Set-Cookie"]

    monkeypatch.setattr(settings, "cors_origins", ["https://outro.example.org"])
    state = _iniciar(cliente, provedor)
    negado = cliente.get(rota, params={"state": state, "error": "access_denied"}, headers={"Accept": "text/html"})
    assert negado.status_code == 400 and "Location" not in negado.headers
    monkeypatch.setattr(config, "google_oauth_client_id", "")
    indisponivel = cliente.get("/conta/google/iniciar")
    assert indisponivel.status_code == 503 and indisponivel.headers["Cache-Control"] == "no-store"


def test_exclusao_local_exige_senha_mesmo_em_sessao_recente(ambiente_conta_google):
    cliente, _, _, _, _ = ambiente_conta_google
    senha = "senha local de teste"
    inicio = cliente.post("/conta/cadastro", json={
        "nome": "Local", "email": "local-fase1b@example.org", "senha": senha,
        "consentimento": True, "termo_versao": TERMO_VERSAO,
    })
    assert inicio.status_code == 201
    cliente.headers["Authorization"] = f"Bearer {inicio.json()['token']}"
    assert cliente.get("/conta/eu").json()["tem_senha"]
    for dados in ({}, {"senha": "incorreta"}):
        assert cliente.request("DELETE", "/conta", json=dados).status_code == 403
    assert cliente.request("DELETE", "/conta", json={"senha": senha}).status_code == 200


def test_exclusao_memoria_exige_sessao_google_recente(monkeypatch):
    from app.modules.conta import repositorio_memoria, service
    from app.modules.conta.dominio import ReautenticacaoGoogleNecessaria
    from app.modules.conta.repositorio import Conta
    from app.modules.jornada.service import RecursosExclusao

    relogio = [datetime.now(UTC)]
    monkeypatch.setattr(repositorio_memoria, "agora", lambda: relogio[0])
    contas = repositorio_memoria.RepositorioContasMemoria()
    conta = Conta(
        "est-google", "memoria@example.org", "Google", "", "", relogio[0].isoformat(),
        google_sub="sub-memoria", lgpd_pendente=True, tem_senha=False,
    )
    contas._contas[conta.estudante_id] = (conta, None)
    token, _ = contas.abrir_sessao(conta.estudante_id, 48, autenticada=True)
    relogio[0] += timedelta(minutes=settings.reautenticacao_exclusao_minutos, seconds=1)
    recursos = RecursosExclusao(repo_estudante=None, vetorial=None, remover_paginas=lambda _: 0)

    def excluir(token_sessao):
        return service.excluir_conta(
            contas, None, recursos, estudante_id=conta.estudante_id, senha=None, token_sessao=token_sessao,
        )

    with pytest.raises(ReautenticacaoGoogleNecessaria):
        excluir(token)
    sem_autenticacao, _ = contas.abrir_sessao(conta.estudante_id, 48)
    with pytest.raises(ReautenticacaoGoogleNecessaria):
        excluir(sem_autenticacao)
    nova, _ = contas.abrir_sessao(conta.estudante_id, 48, autenticada=True)
    excluir(nova)
    assert not contas.existe(conta.estudante_id)


def test_log_de_acesso_omite_consulta_do_callback_google():
    import logging

    from app.main import _OcultarConsultaCallbackOAuth

    rota = "/conta/google/callback"
    args = ("127.0.0.1", "GET", f"{rota}?code=exemplo&state=exemplo", "1.1", 303)
    registro = logging.LogRecord("uvicorn.access", logging.INFO, "", 1, "%s %s %s %s %s", args, None)
    assert _OcultarConsultaCallbackOAuth().filter(registro)
    assert registro.args[2] == rota
