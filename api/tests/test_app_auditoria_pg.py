"""Testes de dados do estudante, contas, auditoria, cifragem e migração SQLite -> Postgres ([18.4])."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date, time
import os
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest

from app.core import cifra, rastreio
from app.core.config import API_DIR, settings
from app.core.migrar_sqlite import migrar_sqlite_para_postgres
from app.main import app
from app.modules.agentes.contratos import CheckIn, Material
from app.modules.agentes.research.agenda import GOOGLE_CALENDAR_SCOPE_READONLY
from app.modules.agentes.research.banco import (
    CompromissoFixo,
    CredencialAgenda,
    MetaEstudo,
    PerfilEstudante,
    RegistroCheckIn,
    RepositorioEstudante,
    _traduzir_sql_pg,
)
from app.modules.conta.exclusao_pg import TABELAS_OPERACIONAIS_PG, excluir_conta_atomica_pg
from app.modules.conta.repositorio import RepositorioContas
from app.modules.multimodal import PaginaPDFExtraida, RepositorioMateriaisPgvector


# ------------------------------------------------------------------ testes unitários (offline)

def test_ddl_app_e_auditoria_criam_todas_as_tabelas():
    sql_app = (API_DIR.parent / "scripts" / "sql" / "app" / "002_estudantes_e_contas.sql").read_text(encoding="utf-8")
    for tabela in (
        "app.estudantes", "app.materiais", "app.metas_estudo", "app.checkins",
        "app.historico_estudo", "app.compromissos_fixos", "app.contextos_snapshot",
        "app.credenciais_agenda", "app.planos_confirmados", "app.contas", "app.sessoes",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {tabela}" in sql_app
    assert "ON DELETE CASCADE" in sql_app

    sql_aud = (API_DIR.parent / "scripts" / "sql" / "auditoria" / "001_chamadas_llm.sql").read_text(encoding="utf-8")
    assert "CREATE SCHEMA IF NOT EXISTS auditoria" in sql_aud
    assert "CREATE TABLE IF NOT EXISTS auditoria.chamadas_llm" in sql_aud


def test_credencial_agenda_fica_cifrada_no_banco_e_volta_decifrada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "credenciais_chave", "chave-teste-18-4")
    db_path = tmp_path / "estudantes.db"
    repo = RepositorioEstudante(db_path)

    token_real = "ya29.token-secreto-google-calendar-readonly"
    refresh_real = "1//refresh-secreto-google"
    repo.salvar_credencial_agenda(
        CredencialAgenda(
            estudante_id="est-cifra",
            access_token=token_real,
            refresh_token=refresh_real,
            escopo=GOOGLE_CALENDAR_SCOPE_READONLY,
            calendar_id="primary",
        )
    )

    # Verifica que no banco o valor bruto está cifrado e nunca em texto plano
    raw_conn = sqlite3.connect(str(db_path))
    try:
        raw_access, raw_refresh = raw_conn.execute(
            "SELECT access_token, refresh_token FROM credenciais_agenda WHERE estudante_id = ?",
            ("est-cifra",),
        ).fetchone()
    finally:
        raw_conn.close()

    assert raw_access.startswith(cifra.PREFIXO) and token_real not in raw_access
    assert raw_refresh.startswith(cifra.PREFIXO) and refresh_real not in raw_refresh

    # Leitura pelo repositório devolve os tokens originais
    lida = repo.obter_credencial_agenda("est-cifra")
    assert lida is not None
    assert lida.access_token == token_real
    assert lida.refresh_token == refresh_real

    # Adulteração do ciphertext falha na validação HMAC
    with pytest.raises(ValueError, match="inválida"):
        cifra.decifrar(raw_access[:-2] + ("AA" if not raw_access.endswith("AA") else "BB"), contexto="agenda:est-cifra")


def test_traducao_sql_pg_e_exclusao_atomica_em_uma_transacao():
    trad = _traduzir_sql_pg("SELECT * FROM materiais WHERE estudante_id = ? AND id = ?")
    assert trad == "SELECT * FROM app.materiais WHERE estudante_id = %s AND id = %s"

    eventos: list[str] = []

    class _Res:
        def __init__(self, rowcount: int = 1):
            self.rowcount = rowcount

    class _ConnTxFake:
        def __init__(self):
            self.tx_abertas = 0

        @contextmanager
        def transaction(self):
            self.tx_abertas += 1
            eventos.append("BEGIN")
            yield
            eventos.append("COMMIT")

        def execute(self, sql: str, params=None):
            eventos.append(" ".join(sql.split()))
            if sql.startswith("DELETE FROM app.documentos"):
                return _Res(2)
            if sql.startswith("DELETE FROM auditoria.chamadas_llm"):
                return _Res(3)
            if sql.startswith("DELETE FROM app."):
                return _Res(1)
            return _Res(0)

    conn = _ConnTxFake()
    linhas, colecao, chamadas = excluir_conta_atomica_pg(
        "postgresql://fake/db", "est-1", "pseudo-1", conexao=conn
    )
    assert conn.tx_abertas == 1  # tudo numa única transação
    assert eventos[0] == "BEGIN" and eventos[-1] == "COMMIT"
    assert colecao is True
    assert linhas == len(TABELAS_OPERACIONAIS_PG)
    assert chamadas == 3
    assert any("set_config('app.estudante_id'" in e for e in eventos)
    assert any("DELETE FROM app.sessoes" in e for e in eventos)
    assert any("DELETE FROM app.contas" in e for e in eventos)


@pytest.mark.parametrize("tabela_que_falha", ["app.documentos", "auditoria.chamadas_llm"])
def test_exclusao_atomica_nao_engole_falha_e_desfaz_tudo(tabela_que_falha: str):
    eventos: list[str] = []

    class _Res:
        rowcount = 1

    class _ConnTxFake:
        @contextmanager
        def transaction(self):
            eventos.append("BEGIN")
            try:
                yield
            except Exception:
                eventos.append("ROLLBACK")
                raise
            eventos.append("COMMIT")

        def execute(self, sql: str, params=None):
            eventos.append(" ".join(sql.split()))
            if sql.startswith(f"DELETE FROM {tabela_que_falha}"):
                raise RuntimeError("falha simulada")
            return _Res()

    with pytest.raises(RuntimeError, match="falha simulada"):
        excluir_conta_atomica_pg("postgresql://fake/db", "est-1", "pseudo-1", conexao=_ConnTxFake())

    assert "ROLLBACK" in eventos and "COMMIT" not in eventos
    assert not any("DELETE FROM app.contas" in e for e in eventos)


def test_credencial_que_nao_decifra_vira_agenda_desconectada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "credenciais_chave", "chave-antiga")
    repo = RepositorioEstudante(tmp_path / "estudantes.db")
    repo.salvar_credencial_agenda(
        CredencialAgenda(
            estudante_id="est-chave",
            access_token="ya29.token",
            refresh_token="1//refresh",
            escopo=GOOGLE_CALENDAR_SCOPE_READONLY,
            calendar_id="primary",
        )
    )

    # Chave trocada (ou chave em memória perdida ao reiniciar): não derruba a rota com 500
    monkeypatch.setattr(settings, "credenciais_chave", "chave-nova")
    assert repo.obter_credencial_agenda("est-chave") is None


def test_migrar_sqlite_para_postgres_cifra_credenciais_e_e_idempotente(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "credenciais_chave", "chave-migracao-18-4")
    est_db = tmp_path / "estudantes.db"
    aud_db = tmp_path / "auditoria.db"

    repo_est = RepositorioEstudante(est_db)
    repo_est.salvar_perfil(PerfilEstudante(estudante_id="est-mig", nome="Luisa"))
    repo_est.salvar_materiais(
        "est-mig",
        [Material(id="m1", disciplina="IA", titulo="RAG", carga="alta", horas_estimadas=2, dificuldade=3)],
    )
    repo_est.salvar_compromisso(
        CompromissoFixo(id="c1", estudante_id="est-mig", titulo="Aula", dias_semana=[0], inicio=time(8, 0), fim=time(10, 0))
    )
    repo_est.salvar_meta(MetaEstudo(id="g1", estudante_id="est-mig", titulo="Prova", horas_semanais_meta=4.0))
    repo_est.registrar_checkin(
        RegistroCheckIn(
            estudante_id="est-mig", data_referencia=date(2026, 12, 8),
            checkin=CheckIn(energia=4, horas_sono=7.5, estresse=2), indice_capacidade=0.8,
        )
    )
    # Grava credencial legada em texto plano direto no SQLite para simular base antiga
    sq = sqlite3.connect(str(est_db))
    sq.execute(
        "INSERT INTO credenciais_agenda VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("est-mig", "token-legado-plano", "refresh-legado", GOOGLE_CALENDAR_SCOPE_READONLY, "primary", None, "2026-12-08T00:00:00Z"),
    )
    sq.commit()
    sq.close()

    contas = RepositorioContas(est_db)
    contas.criar(estudante_id="est-mig", email="luisa@ex.com", senha="segredo-valido", nome="Luisa", termo_versao="1.0")
    contas.abrir_sessao("est-mig", 12)

    monkeypatch.setattr(settings, "auditoria_db", aud_db)
    monkeypatch.setattr(settings, "database_url", "")
    rastreio._preparado.clear()
    rastreio.registrar(agente="teste", modelo="qwen3:8b", prompt="oi", resposta="ola", json_valido=None, latencia_s=0.1)

    class _PgMigracaoFake:
        def __init__(self):
            self.insercoes: dict[str, set[tuple]] = {}

        @contextmanager
        def transaction(self):
            yield

        def execute(self, sql: str, params=None):
            class _R:
                def __init__(self, n: int):
                    self.rowcount = n

            norm = " ".join(sql.split())
            if norm.startswith("INSERT INTO "):
                tabela = norm.split()[2]
                if tabela in ("app.estudantes", "app.credenciais_agenda", "app.contas", "app.sessoes", "app.checkins", "auditoria.chamadas_llm"):
                    chave = (tabela, params[0])
                else:
                    chave = (tabela, params[0], params[1])
                if tabela == "app.credenciais_agenda":
                    assert str(params[1]).startswith(cifra.PREFIXO) and "token-legado-plano" not in str(params[1])
                vistos = self.insercoes.setdefault(tabela, set())
                if chave in vistos:
                    return _R(0)
                vistos.add(chave)
                return _R(1)
            return _R(0)

    pg_fake = _PgMigracaoFake()
    r1 = migrar_sqlite_para_postgres(
        sqlite_path=est_db, database_url="postgresql://fake/db",
        auditoria_sqlite_path=aud_db, conexao_pg=pg_fake,
    )
    assert r1["app.estudantes"] == 1
    assert r1["app.materiais"] == 1
    assert r1["app.credenciais_agenda"] == 1
    assert r1["app.contas"] == 1
    assert r1["app.sessoes"] == 1
    assert r1["auditoria.chamadas_llm"] == 1

    # Rodar uma segunda vez é idempotente (0 duplicações)
    r2 = migrar_sqlite_para_postgres(
        sqlite_path=est_db, database_url="postgresql://fake/db",
        auditoria_sqlite_path=aud_db, conexao_pg=pg_fake,
    )
    assert all(v == 0 for v in r2.values())


# ------------------------------------------------------------------ integração real Postgres (CI / compose)

@pytest.mark.skipif(
    not os.environ.get("RAG_TEST_DATABASE_URL"),
    reason="requer Postgres com pgvector (RAG_TEST_DATABASE_URL)",
)
def test_integracao_pg_real_jornada_completa_e_exclusao_lgpd_atomica(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import psycopg

    url = os.environ["RAG_TEST_DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "TRUNCATE app.documentos, app.estudantes, app.contas, auditoria.chamadas_llm CASCADE"
        )

    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "auditoria_ativa", True)
    monkeypatch.setattr(settings, "credenciais_chave", "chave-ci-18-4")
    rastreio._preparado_pg.clear()

    client = TestClient(app)

    # 1) Cadastro com termo LGPD no Postgres (app.contas + app.sessoes)
    termo = client.get("/conta/termo").json()
    cad = client.post(
        "/conta/cadastro",
        json={
            "email": "pg184@exemplo.org",
            "senha": "senha-segura-184",
            "nome": "Luisa PG",
            "consentimento": True,
            "termo_versao": termo["versao"],
        },
    )
    assert cad.status_code == 201, cad.text
    estudante_id = cad.json()["estudante_id"]
    token = cad.json()["token"]
    h = {"Authorization": f"Bearer {token}"}

    # 2) Perfil, check-in, credencial cifrada, material vetorial e auditoria no Postgres
    repo_est = RepositorioEstudante(url)
    repo_est.salvar_perfil(PerfilEstudante(estudante_id=estudante_id, nome="Luisa PG"))
    repo_est.salvar_credencial_agenda(
        CredencialAgenda(
            estudante_id=estudante_id,
            access_token="ya29.segredo-pg",
            refresh_token="1//refresh-pg",
            escopo=GOOGLE_CALENDAR_SCOPE_READONLY,
        )
    )
    repo_vet = RepositorioMateriaisPgvector(
        database_url=url,
        embedding_function=type("_E", (), {"embed_documents": lambda _s, ts: [[0.1] * 1024 for _ in ts]})(),
    )
    repo_vet.indexar_paginas(
        estudante_id,
        [PaginaPDFExtraida(numero=1, texto="Conteudo do aluno no Postgres.")],
        documento_id="doc-pg-1",
        nome_arquivo="pg.pdf",
    )

    tok_est = rastreio.estudante.set(estudante_id)
    try:
        rastreio.registrar(
            agente="teste_pg", modelo="qwen3:8b", prompt="oi", resposta="ola",
            json_valido=None, latencia_s=0.1,
        )
    finally:
        rastreio.estudante.reset(tok_est)

    # Confirma credencial cifrada na tabela real do Postgres
    with psycopg.connect(url, autocommit=True) as conn:
        raw_tok = conn.execute(
            "SELECT access_token FROM app.credenciais_agenda WHERE estudante_id = %s",
            (estudante_id,),
        ).fetchone()[0]
        assert raw_tok.startswith(cifra.PREFIXO) and "ya29.segredo-pg" not in raw_tok

    # 3) DELETE /conta apaga TUDO em uma única transação no Postgres
    exc = client.request("DELETE", "/conta", json={"senha": "senha-segura-184"}, headers=h)
    assert exc.status_code == 200, exc.text
    corpo = exc.json()
    assert corpo["linhas_apagadas"] >= 2
    assert corpo["colecao_de_materiais_apagada"] is True
    assert corpo["chamadas_de_llm_apagadas"] >= 1

    # Zero sobras em todas as tabelas
    assert repo_est.contar_dados_do_estudante(estudante_id) == 0
    assert repo_vet.contar_trechos(estudante_id) == 0
    assert RepositorioContas(url).existe(estudante_id) is False
    with psycopg.connect(url, autocommit=True) as conn:
        restantes_aud = conn.execute(
            "SELECT count(*) FROM auditoria.chamadas_llm WHERE estudante_id = %s",
            (rastreio.pseudonimo(estudante_id),),
        ).fetchone()[0]
        assert restantes_aud == 0

    # 4) Valida script de migração SQLite -> Postgres contra o Postgres real
    sq_path = tmp_path / "legado.db"
    sq_repo = RepositorioEstudante(sq_path)
    sq_repo.salvar_perfil(PerfilEstudante(estudante_id="est-legado-pg", nome="Legado"))
    res_mig1 = migrar_sqlite_para_postgres(sqlite_path=sq_path, database_url=url)
    res_mig2 = migrar_sqlite_para_postgres(sqlite_path=sq_path, database_url=url)
    assert res_mig1["app.estudantes"] == 1
    assert res_mig2["app.estudantes"] == 0
    assert repo_est.obter_perfil("est-legado-pg") is not None
