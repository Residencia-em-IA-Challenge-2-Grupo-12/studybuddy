"""Integração ponta a ponta com CalendarPit 0.9.7 e SQLite em arquivo."""

from __future__ import annotations

import logging
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import settings
from app.main import app
from app.modules.agenda_escrita.calendarpit import ClienteOAuthCalendarPit, autorizar_calendarpit
from app.modules.agenda_escrita.contratos import id_evento_studybuddy
from app.modules.jornada.armazenamento import ArmazenamentoArquivos
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.router import obter_servico
from app.modules.jornada.service import ServicoJornada
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma

IMAGEM = "ghcr.io/iktakahiro/calendarpit:0.9.7@sha256:6baaca2eb2e587dbc52f9e63f7bc787188569578a6cba2981b1e380c91e54e96"
FIXTURE = Path(__file__).parent / "fixtures" / "calendarpit" / "estudante_demo.json"
SEMANA = "2026-11-30"
CALLBACK = "http://127.0.0.1:4175/callback"
CONFIG = {
    "estudante_sintetico": "demo", "client_id": "studybuddy-demo",
    "client_secret": "somente-fixture-sintetica", "redirect_uri": CALLBACK,
}


def docker(*argumentos, timeout=30):
    resultado = subprocess.run(["docker", *argumentos], capture_output=True, text=True, timeout=timeout)
    assert resultado.returncode == 0, resultado.stderr
    return resultado.stdout.strip()


@pytest.fixture(scope="module")
def calendarpit():
    nome = f"studybuddy-teste-{uuid4().hex}"
    try:
        docker(
            "run", "--detach", "--name", nome, "--publish", "127.0.0.1::4173",
            "--env", "CALENDARPIT_DATABASE=:memory:", "--env", "CALENDARPIT_CONFIG=/fixtures/startup.json",
            "--mount", f"type=bind,source={FIXTURE.resolve()},target=/fixtures/startup.json,readonly",
            IMAGEM, timeout=120,
        )
        origem = f"http://{docker('port', nome, '4173/tcp')}"
        fim = time.monotonic() + 20
        while time.monotonic() < fim:
            try:
                if httpx.get(f"{origem}/__calendarpit/health", timeout=1, trust_env=False).is_success:
                    yield origem
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.1)
        pytest.fail(f"CalendarPit não ficou saudável:\n{docker('logs', nome)}")
    finally:
        subprocess.run(["docker", "rm", "-f", nome], capture_output=True, text=True, timeout=15)


def test_calendarpit_conecta_le_confirma_reconcilia_e_preserva_eventos(calendarpit, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(settings, "calendarpit_origin", calendarpit)
    agora = lambda: datetime(2026, 11, 30, 12, tzinfo=UTC)
    banco = tmp_path / "estudantes.db"
    uploads = ArmazenamentoArquivos(tmp_path / "uploads")
    chroma = RepositorioMateriaisChroma(persist_directory=tmp_path / "chroma")

    def abrir_servico():
        return ServicoJornada(
            agora=agora, repositorio=RepositorioJornadaSQLite(banco, chave=b"z" * 32, agora=agora),
            armazenamento=uploads, chroma_repo=chroma,
        )

    servico = abrir_servico()
    app.dependency_overrides[obter_servico] = lambda: servico
    respostas = []
    eventos_url = f"{calendarpit}/calendar/v3/calendars/demo-calendar/events"
    try:
        with TestClient(app) as cliente, httpx.Client(timeout=5, trust_env=False) as provider:
            def req(metodo, rota, status=200, **kwargs):
                resposta = cliente.request(metodo, "/api/v1" + rota, **kwargs)
                assert resposta.status_code == status, resposta.text
                respostas.append(resposta.text)
                return resposta.json() if resposta.content else None

            credenciais = {"email": "estudante@studybuddy.test", "senha": "senha-do-estudante"}
            conta = req("POST", "/auth/cadastro", 201, json={
                **credenciais, "nome": "Demo", "consentimento_lgpd": {"aceito": True, "versao_termo": "1"},
            })
            titular = conta["estudante_id"]
            sessao = req("POST", "/auth/login", json=credenciais)
            cliente.headers["Authorization"] = f"Bearer {sessao['token']}"
            item = req("POST", "/materiais", 201, json={
                "titulo": "Integrais", "disciplina": "Cálculo", "carga": "alta", "horas_estimadas": 2, "dificuldade": 3,
            })
            caplog.set_level(logging.INFO)
            assert req("POST", "/agenda/calendarpit/conectar", json=CONFIG) == {"provedor_agenda": "calendarpit"}
            acesso_app = servico.repositorio.obter_credencial_escrita(titular).access_token.get_secret_value()
            externo = autorizar_calendarpit(
                origem=calendarpit, estudante_id="demo", redirect_uri=CALLBACK,
                cliente=ClienteOAuthCalendarPit(CONFIG["client_id"], SecretStr(CONFIG["client_secret"]), (CALLBACK,)),
            ).get_secret_value()
            provider.headers["Authorization"] = f"Bearer {externo}"

            def eventos():
                resposta = provider.get(eventos_url)
                resposta.raise_for_status()
                return {e["id"]: e for e in resposta.json()["items"]}

            def previa(**dados):
                return req("POST", "/planos/previas", json={"semana_inicio": SEMANA, **dados})

            def confirmar(p, pedido):
                return req("POST", f"/planos/{p['previa_id']}/confirmar", json={
                    "client_request_id": pedido, "revisao_entrada": p["revisao_entrada"],
                    "digest_agenda": p["digest_agenda"], "aprovacao_humana_explicita": True,
                    "sincronizar_agenda": True,
                })

            agenda = req("GET", "/calendario", params={"de": SEMANA, "ate": "2026-12-06"})
            assert {"dia": SEMANA, "inicio": "08:00:00", "fim": "12:00:00"} in agenda["ocupados"]
            agenda_original = eventos()
            assert set(agenda_original) == {"trabalho-demo", "aula-demo"}

            primeira = previa()
            assert re.fullmatch("[a-f0-9]{64}", primeira["digest_agenda"])
            que_vai_criar = {id_evento_studybuddy(b["bloco_ocorrencia_id"]): b["bloco_ocorrencia_id"]
                            for b in primeira["proposta"]["blocos"]}
            assert que_vai_criar
            bloco_sem_resposta = primeira["proposta"]["blocos"][0]
            alvo = id_evento_studybuddy(bloco_sem_resposta["bloco_ocorrencia_id"])
            anterior = provider.post(eventos_url, json={
                "id": alvo, "summary": "Estudo · Cálculo", "description": bloco_sem_resposta["tecnica"],
                "start": {"dateTime": f"{bloco_sem_resposta['dia']}T{bloco_sem_resposta['inicio']}-03:00",
                          "timeZone": "America/Sao_Paulo"},
                "end": {"dateTime": f"{bloco_sem_resposta['dia']}T{bloco_sem_resposta['fim']}-03:00",
                        "timeZone": "America/Sao_Paulo"},
                "extendedProperties": {"private": {
                    "studybuddyOwner": "studybuddy", "studybuddyBlocoId": bloco_sem_resposta["bloco_ocorrencia_id"],
                    "studybuddySemana": SEMANA,
                }},
            })
            anterior.raise_for_status()
            criada = confirmar(primeira, "confirmacao-criacao")
            assert criada["reivindicacao_escrita"]["status"] == "sincronizado", criada
            assert criada["reivindicacao_escrita"]["etag_verificado"]
            apos_criacao = eventos()
            assert set(apos_criacao) == {*agenda_original, *que_vai_criar}
            assert apos_criacao[alvo]["etag"] == anterior.json()["etag"]
            assert all(acao["etag_observado"] is None for acao in criada["reivindicacao_escrita"]["acoes_aprovadas"])
            assert any(r.name == "httpx" and f"POST {eventos_url}" in r.message and "409 Conflict" in r.message
                       for r in caplog.records)
            for id_, bloco in que_vai_criar.items():
                assert re.fullmatch("sb[a-f0-9]{32}", id_)
                privadas = apos_criacao[id_]["extendedProperties"]["private"]
                assert privadas["studybuddyOwner"] == "studybuddy" and privadas["studybuddyBlocoId"] == bloco
            repetida = confirmar(primeira, "confirmacao-criacao")
            assert repetida["idempotente"] and repetida["reivindicacao_escrita"] == criada["reivindicacao_escrita"]
            assert eventos() == apos_criacao

            obsoleta = previa(plano_base_id=criada["plano_id"], revisao_base=1)
            alterado = provider.patch(f"{eventos_url}/{alvo}", json={"summary": "Edição externa"},
                                      headers={"If-Match": apos_criacao[alvo]["etag"]})
            alterado.raise_for_status()
            assert alterado.json()["etag"] != apos_criacao[alvo]["etag"]
            conflito = confirmar(obsoleta, "confirmacao-conflito")
            assert conflito["reivindicacao_escrita"]["status"] == "conflito_versao", conflito
            assert eventos()[alvo]["summary"] == "Edição externa"
            salvo = req("GET", "/planos", params={"semana": SEMANA})
            assert salvo["plano_id"] == conflito["plano_id"] and salvo["versao_plano"] == 2

            atual = previa(plano_base_id=salvo["plano_id"], revisao_base=2)
            assert atual["digest_agenda"] != obsoleta["digest_agenda"]
            corrigido = confirmar(atual, "confirmacao-patch")
            assert corrigido["reivindicacao_escrita"]["status"] == "sincronizado", corrigido
            assert eventos()[alvo]["summary"] == apos_criacao[alvo]["summary"]
            assert eventos()[alvo]["etag"] != alterado.json()["etag"]

            req("DELETE", f"/materiais/{item['id']}", 204)
            sem_blocos = previa(plano_base_id=corrigido["plano_id"], revisao_base=3)
            assert sem_blocos["proposta"]["blocos"] == []
            removido = confirmar(sem_blocos, "confirmacao-delete")
            assert removido["reivindicacao_escrita"]["status"] == "sincronizado", removido
            assert eventos() == agenda_original

            servico = abrir_servico()
            exportacao = req("GET", "/eu/exportacao")
            assert [p["versao_plano"] for p in exportacao["planos"]] == [1, 2, 3, 4]
            assert exportacao["planos"][-1]["reivindicacao_escrita"]["claim_id"] == removido["reivindicacao_escrita"]["claim_id"]
            req("DELETE", "/agenda/conexao", 204)
            assert req("GET", "/eu")["provedor_agenda"] == "nenhum"
            assert servico.repositorio.obter_credencial_escrita(titular) is None
            req("DELETE", "/eu", 204)
            assert servico.repositorio.obter_conta(titular) is None
            for segredo in (acesso_app, externo, CONFIG["client_secret"]):
                assert all(segredo not in resposta for resposta in respostas)
                assert segredo not in caplog.text
    finally:
        app.dependency_overrides.pop(obter_servico)
