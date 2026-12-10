"""Seleção de backend e superfícies HTTP de conta e Jornada."""

import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.core.config import settings
from app.main import app
from app.modules.conta.termo import TERMO_VERSAO
from app import dependencias
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.multimodal import repositorio_materiais
from app.modules.rag import repository


@pytest.mark.skipif(not os.environ.get("RAG_TEST_DATABASE_URL"), reason="requer Postgres com pgvector")
def test_postgres_serve_jornada_conta_e_health(monkeypatch):
    url = os.environ["RAG_TEST_DATABASE_URL"]
    monkeypatch.setattr(settings, "database_url", f" {url} ")
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    settings.estudantes_db_path.touch()  # Haveria recuperação SQLite na inicialização.
    def sqlite_proibido(*args, **kwargs):
        pytest.fail("A aplicação tentou iniciar a Jornada SQLite com DATABASE_URL.")

    monkeypatch.setattr(RepositorioJornadaSQLite, "__init__", sqlite_proibido)
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: httpx.Response(200))
    email = f"r1-{uuid4().hex}@exemplo.org"
    senha = "senha-segura-r1"

    with TestClient(app) as cliente:
        cadastro = cliente.post("/conta/cadastro", json={
            "email": email, "senha": senha, "nome": "Jornada PG",
            "consentimento": True, "termo_versao": TERMO_VERSAO,
        })
        assert cadastro.status_code == 201, cadastro.text
        headers = {"Authorization": f"Bearer {cadastro.json()['token']}"}
        try:
            sem_sessao = cliente.get("/api/v1/eu")
            assert sem_sessao.status_code == 401
            assert sem_sessao.json()["erro"]["codigo"] == "SESSAO_INVALIDA"
            jornada = cliente.get("/api/v1/eu", headers=headers)
            assert jornada.status_code == 200, jornada.text
            assert jornada.json()["email"] == email
            assert jornada.json()["estudante_id"] == cadastro.json()["estudante_id"]
            assert jornada.json()["perfil"] is None
            conta = cliente.get("/conta/eu", headers=headers)
            assert conta.status_code == 200 and conta.json()["email"] == email
            assert conta.json()["estudante_id"] == jornada.json()["estudante_id"]
            health = cliente.get("/health", headers=headers)
            assert health.status_code == 200
            indice = health.json()["indice"]
            with repository._conectar_pg() as conn:
                total, = conn.execute(
                    "SELECT count(*) FROM rag.chunks WHERE versao_publicacao = %s", (indice["versao"],),
                ).fetchone()
            assert indice["caminho"] == "pgvector" and indice["trechos"] == total
        finally:
            removida = cliente.request("DELETE", "/conta", headers=headers, json={"senha": senha})
            assert removida.status_code == 200, removida.text


def test_sqlite_sem_database_url_exclui_material_e_contas_com_fabrica_real(monkeypatch):
    assert settings.database_url == ""
    monkeypatch.setattr(
        repositorio_materiais,
        "criar_repositorio_materiais",
        lambda: repositorio_materiais.RepositorioMateriaisPgvector(database_url=settings.database_url),
    )
    monkeypatch.setattr(dependencias, "_servico_padrao", None)

    with TestClient(app) as cliente:
        assert dependencias.obter_servico().repo_vetorial is None
        repo = dependencias.obter_servico().repositorio

        cred_j = {"email": f"jornada-{uuid4().hex}@exemplo.org", "senha": "senha-segura-r1"}
        cad_j = cliente.post("/api/v1/auth/cadastro", json={
            **cred_j, "nome": "Jornada SQLite",
            "consentimento_lgpd": {"versao_termo": TERMO_VERSAO, "aceito": True},
        })
        assert cad_j.status_code == 201, cad_j.text
        login_j = cliente.post("/api/v1/auth/login", json=cred_j)
        assert login_j.status_code == 200, login_j.text
        headers_j = {"Authorization": f"Bearer {login_j.json()['token']}"}

        mat = cliente.post("/api/v1/materiais", headers=headers_j, json={
            "titulo": "Derivadas", "disciplina": "Cálculo", "carga": "alta",
            "horas_estimadas": 2, "dificuldade": 3, "prazo": "2026-12-06",
        })
        assert mat.status_code == 201, mat.text
        del_mat = cliente.delete(f"/api/v1/materiais/{mat.json()['id']}", headers=headers_j)
        assert del_mat.status_code == 204, del_mat.text
        assert repo.listar_exclusoes_materiais_pendentes() == []

        del_eu = cliente.delete("/api/v1/eu", headers=headers_j)
        assert del_eu.status_code == 204, del_eu.text
        assert repo.listar_exclusoes_pendentes() == []

        cad_c = cliente.post("/conta/cadastro", json={
            "email": f"conta-{uuid4().hex}@exemplo.org", "senha": "senha-segura-r1",
            "nome": "Conta SQLite", "consentimento": True, "termo_versao": TERMO_VERSAO,
        })
        assert cad_c.status_code == 201, cad_c.text
        del_c = cliente.request(
            "DELETE", "/conta",
            headers={"Authorization": f"Bearer {cad_c.json()['token']}"},
            json={"senha": "senha-segura-r1"},
        )
        assert del_c.status_code == 200, del_c.text
        assert del_c.json()["colecao_de_materiais_apagada"] is False
        assert repo.listar_exclusoes_pendentes() == []


@pytest.mark.parametrize("caminho", ["/health", "/health/"])
def test_health_com_bearer_nao_consulta_postgres_em_queda(monkeypatch, caminho):
    monkeypatch.setattr(settings, "database_url", "postgresql://invalido:5432/nao_existe")
    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: httpx.Response(200))
    monkeypatch.setattr(
        repository, "status_indice",
        lambda: {"existe": False, "caminho": "pgvector", "versao": None, "trechos": 0},
    )

    with TestClient(app) as cliente:
        def nao_chamar(_app):
            pytest.fail("Não deve resolver a sessão ao verificar /health")

        monkeypatch.setattr(app_main, "resolver_servico", nao_chamar)
        resposta = cliente.get(caminho, headers={"Authorization": "Bearer token-qualquer"}, follow_redirects=False)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "degraded"
