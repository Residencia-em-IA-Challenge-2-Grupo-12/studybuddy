"""Fronteira temporária entre a Jornada e as rotas Postgres no PR-R1."""

import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.rag import repository


@pytest.mark.skipif(not os.environ.get("RAG_TEST_DATABASE_URL"), reason="requer Postgres com pgvector")
def test_postgres_bloqueia_jornada_e_mantem_conta_e_health(monkeypatch):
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
            for cabecalho in ({}, headers):
                bloqueada = cliente.get("/api/v1/eu", headers=cabecalho)
                assert bloqueada.status_code == 503
                assert bloqueada.json() == {"detail": "Jornada em Postgres em implantação (PR-R2)."}
            conta = cliente.get("/conta/eu", headers=headers)
            assert conta.status_code == 200 and conta.json()["email"] == email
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
