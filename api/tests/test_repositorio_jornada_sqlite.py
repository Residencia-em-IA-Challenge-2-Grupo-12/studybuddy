from __future__ import annotations

import base64
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from cryptography.exceptions import InvalidTag
from pydantic import SecretStr

from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.agenda_escrita.contratos import AcaoAgenda, ApprovalClaim, PassoEscrita
from app.core import cifra
from app.modules.estudante.modelos import CredencialAgenda
from app.modules.estudante.repositorio import TABELAS_DO_ESTUDANTE
from app.modules.jornada import criptografia
from app.modules.jornada.armazenamento import ArmazenamentoArquivos
from app.modules.jornada.criptografia import CriptografiaCredenciais
from app.modules.jornada.repositorio import (
    CredencialEscrita, EstadoOAuth, RepositorioJornadaSQLite,
)
from app.modules.multimodal.leitor_pdf import PaginaPDFExtraida
from app.modules.multimodal import repositorio_materiais


def conta(repo, estudante_id="ana"):
    return repo.criar_conta(
        estudante_id, estudante_id.title(), f"{estudante_id}@teste.org",
        senha_sal=b"sal", senha_hash=b"hash", lgpd_versao="1",
    )


def credencial(estudante_id="ana", *, provedor="google_calendar", refresh=True):
    return CredencialEscrita(
        estudante_id, provedor, "primary", SecretStr("access-confidencial"), "calendar.events",
        SecretStr("refresh-confidencial") if refresh else None,
    )


def claim(estudante_id="ana"):
    return ApprovalClaim(
        claim_id=f"claim-{estudante_id}", estudante_id=estudante_id, plano_id="plano",
        secao="semana_atual", provedor="google_calendar", aprovacao_humana_explicita=True,
        revisao_entrada=1, digest_agenda="a" * 64,
        acoes=(AcaoAgenda(acao_id="acao", tipo="delete", calendar_id="primary", event_id="sb123", etag='"etag"'),),
    )


def test_criptografia_isola_titular_e_finalidade_e_reconhece_base64():
    chave = bytes(range(32))
    cripto = CriptografiaCredenciais(chave)
    outra = CriptografiaCredenciais(base64.urlsafe_b64encode(chave).decode().rstrip("="))
    segredo = SecretStr("segredo-em-repouso")
    cifrado = cripto.cifrar(segredo, estudante_id="ana", finalidade="access")
    assert b"segredo-em-repouso" not in cifrado
    assert cripto.cifrar(segredo, estudante_id="ana", finalidade="access") != cifrado
    assert outra.decifrar(cifrado, estudante_id="ana", finalidade="access") == segredo
    for titular, finalidade in [("bia", "access"), ("ana", "refresh"), (None, "access")]:
        with pytest.raises(InvalidTag):
            outra.decifrar(cifrado, estudante_id=titular, finalidade=finalidade)
    with pytest.raises(ValueError):
        CriptografiaCredenciais("invalida")
    for chave_fraca in ("a" * 32, "0123456789abcdef" * 2, "A" * 42 + "B=", base64.urlsafe_b64encode(chave)):
        with pytest.raises(ValueError):
            CriptografiaCredenciais(chave_fraca)


def test_chave_efemera_e_chave_persistida_privada(tmp_path, monkeypatch):
    default = tmp_path / "nao-criar" / ".chave_credenciais"
    monkeypatch.setattr(criptografia, "CHAVE_CREDENCIAIS", default)
    efemero = RepositorioJornadaSQLite(":memory:", chave="")
    conta(efemero)
    efemero.salvar_credencial_escrita(credencial())
    assert not default.parent.exists()

    caminho = tmp_path / "estudantes.db"
    sincronia = Barrier(4)

    def abrir(_):
        sincronia.wait(timeout=5)
        return RepositorioJornadaSQLite(caminho, chave="", diretorio_chave=tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        repos = list(pool.map(abrir, range(4)))
    arquivo = tmp_path / ".chave_credenciais"
    assert arquivo.stat().st_mode & 0o777 == 0o600
    assert len(arquivo.read_bytes()) == 32
    assert list(tmp_path.glob(".chave_credenciais*")) == [arquivo]

    conta(repos[0])
    repos[0].salvar_credencial_escrita(credencial())
    for repo in repos[1:]:
        assert repo.obter_credencial_escrita("ana") == credencial()
    arquivo.chmod(0o644)
    with pytest.raises(PermissionError):
        CriptografiaCredenciais(diretorio=tmp_path)
    with pytest.raises(ValueError, match=r"\.git"):
        CriptografiaCredenciais(diretorio=tmp_path / ".git")


def test_uploads_isolados_rejeitam_travessia_e_retomam_limpeza(tmp_path, monkeypatch):
    armazenamento = ArmazenamentoArquivos(tmp_path / "uploads")
    estudante = "../titular"
    armazenamento.salvar(estudante, "arquivo.pdf", b"primeiro")
    armazenamento.salvar(estudante, "arquivo.pdf", b"atualizado")
    armazenamento.salvar("bia", "arquivo.pdf", b"outra titular")
    digest = hashlib.sha256(estudante.encode()).hexdigest()
    pasta = armazenamento.base_dir / digest
    assert (pasta / "arquivo.pdf").read_bytes() == b"atualizado"
    for caminho in ("/tmp/arquivo", "..", ".", "../arquivo", r"..\arquivo", "%2e%2e", "x/y", "x\0y"):
        with pytest.raises(ValueError):
            armazenamento.salvar(estudante, caminho, b"upload")
    externo = tmp_path / "fora"
    externo.write_bytes(b"preservado")
    (pasta / "link").symlink_to(externo)
    with pytest.raises(OSError):
        armazenamento.ler(estudante, "link")
    armazenamento.salvar(estudante, "link", b"substitui link")
    assert externo.read_bytes() == b"preservado"
    link_pasta = armazenamento.base_dir / hashlib.sha256(b"outro").hexdigest()
    link_pasta.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        armazenamento.salvar("outro", "fora", b"upload")
    link_pasta.unlink()

    with monkeypatch.context() as patch:
        def falhar(_):
            raise OSError("falha de remoção")

        patch.setattr("app.modules.jornada.armazenamento.shutil.rmtree", falhar)
        with pytest.raises(OSError):
            armazenamento.apagar_tudo_estudante(estudante)
        assert not pasta.exists()
        assert (armazenamento.base_dir / f".apagando-{digest}").is_dir()
        with pytest.raises(FileNotFoundError):
            armazenamento.salvar(estudante, "retentativa.pdf", b"upload")
    armazenamento.apagar_tudo_estudante(estudante)
    armazenamento.apagar_tudo_estudante(estudante)
    assert [item.name for item in armazenamento.base_dir.iterdir()] == [hashlib.sha256(b"bia").hexdigest()]
    assert armazenamento.ler("bia", "arquivo.pdf") == b"outra titular"


def test_sessoes_ttl_revogacao_e_hash_em_arquivo(tmp_path):
    agora = datetime(2026, 12, 6, tzinfo=UTC)
    caminho = tmp_path / "estudantes.db"
    repo = RepositorioJornadaSQLite(caminho, chave=b"k" * 32, agora=lambda: agora, sessao_ttl_horas=2)
    conta(repo)
    primeira, segunda = repo.criar_sessao("ana"), repo.criar_sessao("ana")
    token = primeira.token.get_secret_value()
    assert token not in repr(primeira) and token not in str(primeira)
    with repo._conexao() as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        hashes = {row[0] for row in conn.execute("SELECT token_hash FROM jornada_sessoes")}
    assert hashes == {
        hashlib.sha256(sessao.token.get_secret_value().encode()).hexdigest() for sessao in (primeira, segunda)
    }
    assert token.encode() not in caminho.read_bytes()
    assert repo.autenticar_sessao(token, exigir_lgpd=True).estudante_id == "ana"
    repo.revogar_sessao(token)
    repo.revogar_sessao(token)
    assert repo.autenticar_sessao(token) is None
    agora += timedelta(hours=2)
    assert segunda.expira_em == agora
    assert repo.autenticar_sessao(segunda.token.get_secret_value()) is None


def test_consumo_concorrente_de_estado_e_troca(tmp_path):
    caminho = tmp_path / "estudantes.db"
    repos = [RepositorioJornadaSQLite(caminho, chave=b"k" * 32) for _ in range(2)]
    inicio = repos[0]
    conta(inicio)
    estado = EstadoOAuth("agenda_google_rw", "ana", SecretStr("pkce-secreto"), "http://localhost/cb", "calendar.events")
    inicio.salvar_estado_oauth("state", estado)

    def consumir(operacao):
        sincronia = Barrier(2)

        def executar(repo):
            sincronia.wait(timeout=5)
            return operacao(repo)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(executar, repos))

    assert [item for item in consumir(lambda repo: repo.consumir_estado_oauth(
        "state", "agenda_google_rw", estudante_id="ana",
    )) if item is not None] == [estado]
    codigo = inicio.emitir_troca_google(sub="google-ana", email="ana@teste.org", nome="Ana", email_verificado=True)
    sessoes = consumir(lambda repo: repo.trocar_codigo_por_sessao(codigo.get_secret_value()))
    assert [item.estudante_id for item in sessoes if item is not None] == ["ana"]
    with inicio._conexao() as conn:
        assert conn.execute("SELECT count(*) FROM jornada_sessoes").fetchone()[0] == 1


def semear_credencial_legada(repo, leitura):
    with repo._transacao() as conn:
        conn.execute("INSERT INTO estudantes (estudante_id) VALUES (?)", (leitura.estudante_id,))
        conn.execute(
            """INSERT INTO credenciais_agenda (estudante_id, access_token, escopo, atualizado_em)
               VALUES (?, ?, ?, ?)""",
            (leitura.estudante_id, cifra.cifrar(leitura.access_token, contexto=f"agenda:{leitura.estudante_id}"),
             leitura.escopo, repo.agora().isoformat()),
        )


def test_credenciais_escrita_separadas_e_refresh_isolado(tmp_path):
    caminho = tmp_path / "estudantes.db"
    leitura = CredencialAgenda(estudante_id="ana", access_token="token-leitura")
    repo = RepositorioJornadaSQLite(caminho, chave=b"k" * 32)
    semear_credencial_legada(repo, leitura)
    conta(repo)
    repo.salvar_credencial_escrita(credencial())
    with repo._conexao() as conn:
        row = conn.execute("SELECT * FROM jornada_credenciais_escrita").fetchone()
        assert b"access-confidencial" not in row["access_token_enc"]
        assert b"refresh-confidencial" not in row["refresh_token_enc"]
    recuperada = repo.obter_credencial_escrita("ana")
    assert recuperada == credencial()
    assert "access-confidencial" not in str(recuperada) and "refresh-confidencial" not in repr(recuperada)
    repo.salvar_credencial_escrita(credencial(refresh=False))
    assert repo.obter_credencial_escrita("ana") == credencial()
    repo.salvar_credencial_escrita(credencial(provedor="calendarpit", refresh=False))
    assert repo.obter_credencial_escrita("ana").refresh_token is None
    assert repo.obter_credencial_somente_leitura("ana") is None
    with repo._transacao() as conn:
        conn.execute("UPDATE estudantes SET agenda_conectada = 1 WHERE estudante_id = 'ana'")
    assert repo.obter_credencial_somente_leitura("ana") == leitura


def test_claim_imutavel_com_auditoria_e_idempotencia_por_estudante():
    repo = RepositorioJornadaSQLite(":memory:")
    for estudante in ("ana", "bia"):
        conta(repo, estudante)
    original = claim()
    repo.salvar_claim(original)
    assert repo.obter_claim("ana", original.claim_id) == original
    assert repo.obter_claim("bia", original.claim_id) is None
    with pytest.raises(sqlite3.IntegrityError):
        repo.salvar_claim(original)
    enviado = PassoEscrita(acao_id="acao", status="enviado")
    assert repo.registrar_passo_claim("ana", original.claim_id, enviado, status_anterior="pendente",
                                     status="enviado", etag_verificado=True)
    assert not repo.registrar_passo_claim("ana", original.claim_id, enviado, status_anterior="pendente",
                                         status="enviado", etag_verificado=True)
    assert repo.obter_claim("ana", original.claim_id).passos == (enviado,)
    sincronizado = PassoEscrita(acao_id="acao", status="sincronizado")
    assert repo.registrar_passo_claim("ana", original.claim_id, sincronizado, status_anterior="enviado",
                                     status="sincronizado", etag_verificado=True)
    with pytest.raises(ValueError, match="Transição"):
        repo.registrar_passo_claim("ana", original.claim_id, enviado, status_anterior="sincronizado",
                                  status="enviado", etag_verificado=True)
    with pytest.raises(ValueError, match="inicial"):
        repo.salvar_claim(original.model_copy(update={"claim_id": "terminal", "status": "erro"}))
    with pytest.raises(sqlite3.IntegrityError), repo._transacao() as conn:
        conn.execute("UPDATE jornada_claims_escrita SET aprovacao_humana_explicita = 0")
    for estudante in ("ana", "bia"):
        with repo._transacao() as conn:
            conn.execute("INSERT INTO jornada_confirmacoes VALUES (?, 'id', 'previa', '{}', '{}')", (estudante,))
            conn.execute("INSERT INTO jornada_conversas VALUES (?, 'conversa')", (estudante,))
            conn.execute("INSERT INTO jornada_turnos VALUES (?, 'id', 'conversa', '{}', '{}')", (estudante,))
    for insercao in (
        "INSERT INTO jornada_confirmacoes VALUES ('ana', 'id', 'outro', '{}', '{}')",
        "INSERT INTO jornada_turnos VALUES ('ana', 'id', 'conversa', '{}', '{}')",
    ):
        with pytest.raises(sqlite3.IntegrityError), repo._transacao() as conn:
            conn.execute(insercao)


_PREPARAR_DADOS = (
    "INSERT INTO jornada_perfil VALUES (?, '{}')",
    "INSERT INTO jornada_consentimentos_llm VALUES (?, 'consent', 1, 'agora', '{}')",
    "INSERT INTO jornada_compromissos VALUES (?, '{}')",
    "INSERT INTO jornada_materiais VALUES (?, 'material', '{}')",
    "INSERT INTO jornada_arquivos VALUES (?, 'upload', 'material.pdf', 'hash', 2, 'agora')",
    "INSERT INTO jornada_extracoes VALUES (?, 'extracao', 'upload', '{}', NULL)",
    "INSERT INTO jornada_janelas_extraidas VALUES (?, 'janela', 'extracao', '{}')",
    "INSERT INTO jornada_fontes_materiais VALUES (?, 'fonte', 'material', '{}')",
    "INSERT INTO jornada_checkins_diarios VALUES (?, '2026-12-06', '{}')",
    "INSERT INTO jornada_checkins_sessoes VALUES (?, 'bloco', '{}')",
    "INSERT INTO jornada_previas VALUES (?, 'previa', '2026-12-06', 0, 'digest', '{}', '{}')",
    "INSERT INTO jornada_planos VALUES (?, 'plano', '2026-12-06', 1, '{}')",
    "INSERT INTO jornada_confirmacoes VALUES (?, 'pedido', 'previa', '{}', '{}')",
    "INSERT INTO jornada_conversas VALUES (?, 'conversa')",
    "INSERT INTO jornada_turnos VALUES (?, 'turno', 'conversa', '{}', '{}')",
    "INSERT INTO jornada_exclusoes_materiais_pendentes VALUES (?, 'material_pendente')",
    "INSERT INTO fluxo_agenda_registros VALUES (?, 'previa', 'chave', '{}')",
)


def test_apagamento_completo_isola_outro_titular_e_retoma_falha_pgvector(tmp_path, monkeypatch):
    caminho = tmp_path / "estudantes.db"
    repo = RepositorioJornadaSQLite(caminho, chave=b"k" * 32)
    uploads = ArmazenamentoArquivos(tmp_path / "uploads")
    vetorial = repositorio_materiais.criar_repositorio_materiais()
    vetorial._embedding_function = type("EmbeddingsFake", (), {
        "embed_documents": lambda self, textos: [[0.1] for _ in textos],
    })()
    with repo._transacao() as conn:
        conn.execute("CREATE TABLE materiais_documento (estudante_id TEXT, material_id TEXT, documento_id TEXT)")
    tabelas_legadas = [t for t in TABELAS_DO_ESTUDANTE if t not in {"estudantes", "credenciais_agenda"}]
    with repo._transacao() as conn:
        for tabela in tabelas_legadas:
            conn.execute(f"CREATE TABLE {tabela} (estudante_id TEXT NOT NULL)")
    tokens = {}
    for estudante in ("ana", "bia"):
        conta(repo, estudante)
        repo.emitir_troca_google(sub=estudante, email=f"{estudante}@teste.org", nome=estudante, email_verificado=True)
        repo.aceitar_lgpd(estudante, "1")
        tokens[estudante] = repo.criar_sessao(estudante).token.get_secret_value()
        repo.salvar_credencial_escrita(credencial(estudante))
        repo.salvar_claim(claim(estudante))
        repo.salvar_estado_oauth(estudante, EstadoOAuth("calendarpit", estudante, SecretStr("pkce"), "http://localhost", "cal"))
        repo.emitir_troca_google(sub=estudante, email=f"{estudante}@teste.org", nome=estudante, email_verificado=True)
        semear_credencial_legada(repo, CredencialAgenda(estudante_id=estudante, access_token="legado"))
        uploads.salvar(estudante, "upload", b"ab")
        vetorial.indexar_paginas(
            estudante, [PaginaPDFExtraida(numero=1, texto="Material de estudo")],
            documento_id="upload", nome_arquivo="upload.pdf", material_ids=["m"],
        )
        with repo._transacao() as conn:
            for tabela in tabelas_legadas:
                conn.execute(f"INSERT INTO {tabela} VALUES (?)", (estudante,))
            for sql in _PREPARAR_DADOS:
                conn.execute(sql, (estudante,))
            conn.execute("INSERT INTO materiais_documento VALUES (?, 'm', 'upload')", (estudante,))

    def indisponivel(_):
        with sqlite3.connect(caminho, timeout=0) as conn:
            conn.execute("BEGIN IMMEDIATE")
            assert conn.execute("SELECT revogada_em FROM jornada_sessoes WHERE estudante_id = 'ana'").fetchone()[0]
            assert conn.execute("SELECT count(*) FROM jornada_oauth_trocas WHERE estudante_id = 'ana'").fetchone()[0] == 0
        raise RuntimeError("pgvector indisponível")

    with monkeypatch.context() as patch:
        patch.setattr(vetorial, "excluir_estudante", indisponivel)
        with pytest.raises(RuntimeError, match="pgvector indisponível"):
            repo.apagar_conta_completa("ana", armazenamento=uploads, repo_vetorial=vetorial)
    with pytest.raises(ContaIndisponivelError):
        repo.obter_conta("ana")
    assert repo.autenticar_sessao(tokens["ana"]) is None
    assert repo.obter_credencial_escrita("ana") is None
    assert repo.obter_claim("ana", "claim-ana") is None
    with repo._conexao() as conn:
        assert conn.execute("SELECT 1 FROM estudantes WHERE estudante_id = 'ana'").fetchone()
    with pytest.raises(FileNotFoundError):
        uploads.ler("ana", "upload")

    reiniciado = RepositorioJornadaSQLite(caminho, chave=b"k" * 32)
    assert reiniciado.listar_exclusoes_pendentes() == ["ana"]
    from fastapi.testclient import TestClient

    from app.main import app
    from app.dependencias import obter_servico
    from app.modules.jornada.service import ServicoJornada

    servico = ServicoJornada(repositorio=reiniciado, armazenamento=uploads, repo_vetorial=vetorial)
    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, obter_servico, lambda: servico)
        with TestClient(app):
            assert reiniciado.listar_exclusoes_pendentes() == []
            assert reiniciado.listar_exclusoes_materiais_pendentes() == []
    reiniciado.apagar_conta_completa("ana", armazenamento=uploads, repo_vetorial=vetorial)
    assert reiniciado.listar_exclusoes_pendentes() == []
    with reiniciado._conexao() as conn:
        tabelas = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'")
        for (tabela,) in tabelas:
            assert conn.execute(f"SELECT count(*) FROM {tabela} WHERE estudante_id = 'ana'").fetchone()[0] == 0, tabela
            if tabela not in ("jornada_exclusoes_pendentes", "jornada_exclusoes_materiais_pendentes"):
                esperado = 2 if tabela == "jornada_oauth_trocas" else 1
                assert conn.execute(f"SELECT count(*) FROM {tabela} WHERE estudante_id = 'bia'").fetchone()[0] == esperado, tabela
    assert reiniciado.autenticar_sessao(tokens["bia"]).estudante_id == "bia"
    assert uploads.ler("bia", "upload") == b"ab"
    assert vetorial.listar_documentos("ana") == []
    assert vetorial.contar_trechos("ana") == 0
    assert vetorial.listar_documentos("bia") == ["upload"]
    assert vetorial.contar_trechos("bia") == 1
