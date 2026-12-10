"""Contratos comuns à conta antiga e à API versionada da jornada."""

import hashlib
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.core import rastreio
from app.core.config import settings
from app.main import app
from app.infra import auditoria
from app.modules.assistente import service as assistente
from app.modules.conta.repositorio import RepositorioContasJornada
from app.modules.conta.seguranca import derivar_senha, hash_senha
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.estudante.modelos import PerfilEstudante
from app.modules.jornada.armazenamento import ArmazenamentoArquivos
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.dependencias import get_cache_paginas, get_repositorio_estudante, obter_servico
from app.modules.jornada.service import ServicoJornada
from app.modules.multimodal import repositorio_materiais
from app.modules.multimodal.leitor_pdf import PaginaPDFExtraida
from app.modules.multimodal.service import CachePaginasPendentes, PaginasPendentes

SENHA = "senha-local-de-teste"
AGORA = datetime(2026, 12, 7, 13, tzinfo=UTC)


def _bearer(token, outro=None):
    cabecalho = {"Authorization": f"Bearer {token}"}
    if outro:
        cabecalho["X-Estudante-Id"] = outro
    return cabecalho


def _cadastrar(cliente, email):
    resposta = cliente.post("/conta/cadastro", json={
        "email": email, "nome": "Estudante", "senha": SENHA, "consentimento": True, "termo_versao": TERMO_VERSAO,
    })
    assert resposta.status_code == 201
    return resposta.json()


def _preparar_banco_legado(banco):
    repo = RepositorioJornadaSQLite(banco, agora=lambda: AGORA)
    sal = b"c" * 16
    repo.criar_conta("bia", "Bia", "bia@teste.org", senha_sal=sal, senha_hash=derivar_senha(SENHA, sal), lgpd_versao="v1")
    expira = "2026-12-08T13:30:00-03:00"
    with sqlite3.connect(banco) as conn:
        conn.executescript("""
            ALTER TABLE jornada_sessoes DROP COLUMN autenticado_em;
            CREATE TABLE contas (
                estudante_id TEXT PRIMARY KEY, email TEXT UNIQUE, senha_hash TEXT,
                nome TEXT, termo_versao TEXT, consentido_em TEXT, criado_em TEXT
            );
            CREATE TABLE sessoes (token_hash TEXT PRIMARY KEY, estudante_id TEXT, expira_em TEXT);
        """)
        for estudante, email in (("ana", "ANA@teste.org"), ("conflito", "BIA@TESTE.ORG")):
            senha_hash = hash_senha(SENHA)
            aceito = (AGORA - timedelta(days=30)).isoformat()
            conn.execute(
                "INSERT INTO contas VALUES (?, ?, ?, ?, ?, ?, ?)",
                (estudante, email, senha_hash, estudante, "termo-legado", aceito, aceito),
            )
            conn.execute(
                "INSERT INTO sessoes VALUES (?, ?, ?)",
                (hashlib.sha256(estudante.encode()).hexdigest(), estudante, expira),
            )
        conn.execute(
            "INSERT INTO sessoes VALUES (?, ?, ?)",
            (hashlib.sha256(b"expirada").hexdigest(), "ana", (AGORA - timedelta(hours=1)).isoformat()),
        )
    return expira


def test_migracao_legada_colisao_e_retomada_da_exclusao(tmp_path, monkeypatch):
    banco = tmp_path / "estudantes.db"
    monkeypatch.setattr(settings, "estudantes_db_path", banco)
    expira = _preparar_banco_legado(banco)
    uploads = ArmazenamentoArquivos(tmp_path / "uploads")
    vetorial = repositorio_materiais.criar_repositorio_materiais()
    relogio = [AGORA]
    cache = CachePaginasPendentes()
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setitem(app.dependency_overrides, get_cache_paginas, lambda: cache)

    def abrir_servico():
        repo = RepositorioJornadaSQLite(banco, agora=lambda: relogio[0])
        servico = ServicoJornada(
            repositorio=repo, armazenamento=uploads, repo_vetorial=vetorial, agora=lambda: relogio[0],
        )
        monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)
        return repo

    repo = abrir_servico()
    assert RepositorioContasJornada(repo).por_email("bia@teste.org")[0].estudante_id == "bia"
    assert repo.autenticar_sessao("conflito") is None and repo.obter_conta("conflito") is None
    assert repo.autenticar_sessao("expirada") is None
    with repo._conexao() as conn:
        dados = conn.execute(
            "SELECT expira_em, autenticado_em FROM jornada_sessoes WHERE estudante_id = 'ana'",
        ).fetchone()
        assert tuple(dados) == (expira, None)

    legado = get_repositorio_estudante()
    for estudante in ("ana", "bia"):
        legado.salvar_perfil(PerfilEstudante(estudante_id=estudante))
        with repo._transacao() as conn:
            conn.execute("INSERT INTO estudantes (estudante_id) VALUES (?)", (estudante,))
        uploads.salvar(estudante, "arquivo", b"dados")
        cache.guardar(estudante, PaginasPendentes("arquivo", "arquivo.pdf", "", ()))

    with TestClient(app) as cliente:
        ana = _bearer("ana", outro="bia")
        exportacao = cliente.get("/api/v1/eu/exportacao", headers=ana)
        assert exportacao.status_code == 200
        assert exportacao.json()["consentimento_lgpd"]["versao_termo"] == "termo-legado"
        recusada = cliente.delete("/api/v1/eu", headers=ana)
        assert recusada.status_code == 403 and recusada.json()["erro"]["codigo"] == "REAUTENTICACAO_NECESSARIA"
        login_ana = cliente.post("/api/v1/auth/login", json={"email": "ana@teste.org", "senha": SENHA})
        assert login_ana.status_code == 200 and login_ana.json()["estudante_id"] == "ana"
        login_bia = cliente.post("/conta/login", json={"email": "bia@teste.org", "senha": SENHA})
        assert login_bia.status_code == 200 and login_bia.json()["estudante_id"] == "bia"
        assert datetime.fromisoformat(login_bia.json()["expira_em"]) == AGORA + timedelta(hours=12)
        bia = _bearer(login_bia.json()["token"])

        def indisponivel(_):
            raise OSError("pgvector indisponível")

        with monkeypatch.context() as falha:
            falha.setattr(vetorial, "excluir_estudante", indisponivel)
            falhou = cliente.delete("/api/v1/eu", headers=_bearer(login_ana.json()["token"], outro="bia"))
            assert falhou.status_code == 500 and falhou.json()["codigo"] == "erro_interno"
        assert repo.listar_exclusoes_pendentes() == ["ana"]
        assert cliente.get("/conta/eu", headers=ana).status_code == 401
        assert cliente.get("/fluxo/perfil", headers=bia).status_code == 200

    repo = abrir_servico()
    with TestClient(app) as cliente:
        assert repo.listar_exclusoes_pendentes() == []
        assert repo.obter_conta("ana") is None and repo.autenticar_sessao("ana") is None
        with repo._conexao() as conn:
            assert [row[0] for row in conn.execute("SELECT estudante_id FROM estudantes")] == ["bia"]
        assert legado.obter_perfil("ana") is None
        assert cache.retirar("ana", "arquivo") is None
        with pytest.raises(FileNotFoundError):
            uploads.ler("ana", "arquivo")
        assert cache.retirar("bia", "arquivo") is not None
        assert uploads.ler("bia", "arquivo") == b"dados"
        relogio[0] += timedelta(minutes=15)
        assert cliente.delete("/api/v1/eu", headers=bia).status_code == 204
    assert abrir_servico().obter_conta_por_email("bia@teste.org") is None


def test_atribuicao_http_e_expurgo_com_auditoria_desligada(tmp_path, monkeypatch):
    repo = RepositorioJornadaSQLite(":memory:", agora=lambda: AGORA)
    servico = ServicoJornada(
        repositorio=repo,
        armazenamento=ArmazenamentoArquivos(tmp_path / "uploads"),
        repo_vetorial=repositorio_materiais.criar_repositorio_materiais(),
    )
    monkeypatch.setitem(app.dependency_overrides, obter_servico, lambda: servico)
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "auditoria_ativa", False)
    assert rastreio.expurgar_estudante("ausente") == 0 and not auditoria.armazem().linhas
    monkeypatch.setattr(settings, "auditoria_ativa", True)
    titulares = []

    def registrar(titular):
        titulares.append(titular)
        rastreio.registrar(agente="Teste", modelo="m", prompt="p", resposta="r", json_valido=True, latencia_s=0.1)

    def responder(*_, estudante_id, **_opcoes):
        registrar(estudante_id)
        raise RuntimeError("Sem chamada externa")

    prontidao = servico.prontidao

    def consultar_prontidao(estudante):
        registrar(estudante.id)
        return prontidao(estudante)

    monkeypatch.setattr(assistente, "responder", responder)
    monkeypatch.setattr(servico, "prontidao", consultar_prontidao)
    with TestClient(app) as cliente:
        ana = _cadastrar(cliente, "ana@teste.org")
        bia = _cadastrar(cliente, "bia@teste.org")
        resposta = cliente.post("/assistente/perguntar", json={"pergunta": "Como revisar para a prova?"}, headers={
            **_bearer(ana["token"], outro=bia["estudante_id"]), "X-Request-ID": ana["estudante_id"],
        })
        assert resposta.status_code == 503
        resposta = cliente.get("/api/v1/eu", headers={
            **_bearer(bia["token"], outro=ana["estudante_id"]), "X-Request-ID": bia["estudante_id"],
        })
        assert resposta.status_code == 200 and resposta.json()["estudante_id"] == bia["estudante_id"]
        assert titulares == [ana["estudante_id"], bia["estudante_id"]]
        assert {(linha["request_id"], linha["estudante_id"]) for linha in auditoria.armazem().linhas} == {
            (titular, rastreio.pseudonimo(titular)) for titular in titulares
        }
        monkeypatch.setattr(settings, "auditoria_ativa", False)
        assert cliente.delete("/api/v1/eu", headers=_bearer(ana["token"], outro=bia["estudante_id"])).status_code == 204
        assert cliente.get("/conta/eu", headers=_bearer(bia["token"])).status_code == 200
        assert [linha["estudante_id"] for linha in auditoria.armazem().linhas] == [
            rastreio.pseudonimo(bia["estudante_id"]),
        ]


def test_cache_e_indice_removem_so_o_titular_e_preservam_falhas_reais(monkeypatch):
    cache = CachePaginasPendentes()
    for titular, documento in (("ana", "a"), ("ana", "b"), ("bia", "a")):
        cache.guardar(titular, PaginasPendentes(documento, "material.pdf", "", ()))
    assert cache.remover_estudante("ana") == 2
    assert cache.remover_estudante("ana") == 0
    assert cache.retirar("bia", "a") is not None

    repo = repositorio_materiais.criar_repositorio_materiais()
    assert repo.excluir_estudante("ana") is False
    repo._embedding_function = type("EmbeddingsFake", (), {
        "embed_documents": lambda self, textos: [[0.1] for _ in textos],
    })()
    for titular in ("ana", "bia"):
        repo.indexar_paginas(
            titular, [PaginaPDFExtraida(numero=1, texto="Material de estudo")],
            documento_id="a", nome_arquivo="material.pdf",
        )
    assert repo.excluir_estudante("ana") is True
    assert repo.excluir_estudante("ana") is False
    assert repo.listar_documentos("bia") == ["a"]
    executar = repo._conexao.execute

    def falhar_delete(sql, parametros=()):
        if sql.startswith("DELETE FROM app.documentos"):
            raise OSError("Postgres indisponível")
        return executar(sql, parametros)

    monkeypatch.setattr(repo._conexao, "execute", falhar_delete)
    with pytest.raises(OSError, match="Postgres indisponível"):
        repo.excluir_estudante("bia")
    assert repo.listar_documentos("bia") == ["a"]
