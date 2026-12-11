"""Testes de edição de perfil/senha e revogação de consentimento LGPD ([19.0])."""

from __future__ import annotations

import logging
import os

import pytest
from fastapi.testclient import TestClient

from app.core.config import API_DIR, settings
from app.dependencias import (
    get_maestro,
    get_repositorio_contas,
    get_repositorio_estudante,
    obter_servico,
)
from app.main import app
from app.modules.conta import seguranca
from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.conta.repositorio import (
    Conta,
    EmailEmUso,
    RepositorioContasJornada,
    RepositorioContasPg,
)
from app.modules.conta.repositorio_memoria import RepositorioContasMemoria
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.service import ServicoJornada

SENHA = "senha-bem-longa-1"
NOVA_SENHA = "nova-senha-segura-2"


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _cadastrar(client: TestClient, email: str = "ana@exemplo.org", nome: str = "Ana") -> dict:
    r = client.post(
        "/conta/cadastro",
        json={
            "email": email,
            "senha": SENHA,
            "nome": nome,
            "consentimento": True,
            "termo_versao": TERMO_VERSAO,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


class _MaestroSentinela:
    """Falha o teste se o planejamento chegar a rodar para conta com consentimento revogado."""

    def __init__(self) -> None:
        self.chamadas = 0

    def planejar(self, *_args, **_kwargs):
        self.chamadas += 1
        raise AssertionError("Maestro não deveria ser executado quando o consentimento foi revogado")


# ------------------------------------------------------------------ 1. DDL SQL
def test_ddl_006_adiciona_coluna_consentimento_revogado_em():
    sql = (API_DIR.parent / "scripts" / "sql" / "app" / "006_consentimento_revogacao.sql").read_text(encoding="utf-8")
    assert "ALTER TABLE app.contas" in sql
    assert "ADD COLUMN IF NOT EXISTS consentimento_revogado_em TEXT" in sql


# ------------------------------------------------------------------ 2. Contrato dos repositórios de contas
@pytest.mark.parametrize("backend", ["memoria", "jornada_sqlite"])
def test_contrato_repositorio_contas_perfil_e_revogacao(backend: str):
    if backend == "memoria":
        repo = RepositorioContasMemoria()
    else:
        repo = RepositorioContasJornada(RepositorioJornadaSQLite(":memory:"))

    ana = repo.criar(
        estudante_id="est-ana",
        email="ana@exemplo.org",
        senha=SENHA,
        nome="Ana",
        termo_versao=TERMO_VERSAO,
    )
    repo.criar(
        estudante_id="est-bia",
        email="bia@exemplo.org",
        senha=SENHA,
        nome="Bia",
        termo_versao=TERMO_VERSAO,
    )
    assert ana.consentimento_ativo is True
    assert ana.consentimento_revogado_em is None

    # Atualiza nome, e-mail (normalizado) e senha
    novo_hash = seguranca.hash_senha(NOVA_SENHA)
    atualizada = repo.atualizar_perfil(
        "est-ana",
        nome="Ana Clara",
        email="  ANA.CLARA@EXEMPLO.ORG ",
        senha_hash=novo_hash,
    )
    assert atualizada.nome == "Ana Clara"
    assert atualizada.email == "ana.clara@exemplo.org"
    achada = repo.por_id("est-ana")
    assert achada is not None
    assert seguranca.conferir_senha(NOVA_SENHA, achada[1], achada[0].senha_sal)
    assert not seguranca.conferir_senha(SENHA, achada[1], achada[0].senha_sal)

    # Manter o próprio e-mail é permitido
    mesma = repo.atualizar_perfil("est-ana", email="ANA.CLARA@exemplo.org")
    assert mesma.email == "ana.clara@exemplo.org"

    # E-mail de outra conta gera EmailEmUso
    with pytest.raises(EmailEmUso):
        repo.atualizar_perfil("est-ana", email="bia@exemplo.org")

    # Conta inexistente gera ContaIndisponivelError
    with pytest.raises(ContaIndisponivelError):
        repo.atualizar_perfil("est-inexistente", nome="X")
    with pytest.raises(ContaIndisponivelError):
        repo.revogar_consentimento("est-inexistente")

    # Revogação de consentimento é persistente e idempotente
    revogada = repo.revogar_consentimento("est-ana")
    assert revogada.consentimento_ativo is False
    assert revogada.consentimento_revogado_em is not None
    revogada_2 = repo.revogar_consentimento("est-ana")
    assert revogada_2.consentimento_revogado_em == revogada.consentimento_revogado_em


# ------------------------------------------------------------------ 3. Rotas HTTP PUT/PATCH /conta/eu
@pytest.fixture
def ambiente_conta(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    repo_estudante = RepositorioEstudanteMemoria()
    contas = RepositorioContasMemoria()
    maestro = _MaestroSentinela()
    overrides = {
        get_repositorio_estudante: lambda: repo_estudante,
        get_repositorio_contas: lambda: contas,
        get_maestro: lambda: maestro,
    }
    app.dependency_overrides.update(overrides)
    try:
        with TestClient(app) as client:
            yield client, repo_estudante, contas, maestro
    finally:
        for dep in overrides:
            app.dependency_overrides.pop(dep, None)


@pytest.mark.parametrize("metodo", ["put", "patch"])
def test_editar_perfil_nome_email_e_senha(ambiente_conta, metodo: str, caplog):
    client, _, contas, _ = ambiente_conta
    ana = _cadastrar(client, email="ana@exemplo.org", nome="Ana")
    _cadastrar(client, email="bia@exemplo.org", nome="Bia")
    h = _auth(ana["token"])

    # Atualiza nome e e-mail (normalizado)
    r = getattr(client, metodo)("/conta/eu", headers=h, json={"nome": "  Ana Silva ", "email": "ANA.SILVA@EXEMPLO.ORG"})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["nome"] == "Ana Silva"
    assert corpo["email"] == "ana.silva@exemplo.org"
    assert corpo["consentimento_ativo"] is True
    assert corpo["consentimento_revogado_em"] is None

    # Persiste em GET /conta/eu
    eu = client.get("/conta/eu", headers=h).json()
    assert eu["nome"] == "Ana Silva" and eu["email"] == "ana.silva@exemplo.org"

    # E-mail pertencente a outra conta -> 409
    conflito = getattr(client, metodo)("/conta/eu", headers=h, json={"email": "BIA@exemplo.org"})
    assert conflito.status_code == 409

    # Senha atual incorreta -> 403
    errada = getattr(client, metodo)(
        "/conta/eu", headers=h, json={"senha_atual": "senha-errada", "nova_senha": NOVA_SENHA},
    )
    assert errada.status_code == 403

    # Troca de senha válida -> 200; senha antiga para de funcionar, nova entra; nada vaza em log/resposta
    with caplog.at_level(logging.DEBUG):
        trocada = getattr(client, metodo)(
            "/conta/eu", headers=h, json={"senha_atual": SENHA, "nova_senha": NOVA_SENHA},
        )
    assert trocada.status_code == 200
    assert SENHA not in trocada.text and NOVA_SENHA not in trocada.text
    assert SENHA not in caplog.text and NOVA_SENHA not in caplog.text

    assert client.post("/conta/login", json={"email": "ana.silva@exemplo.org", "senha": SENHA}).status_code == 401
    assert client.post("/conta/login", json={"email": "ana.silva@exemplo.org", "senha": NOVA_SENHA}).status_code == 200
    assert contas.por_email("ana.silva@exemplo.org") is not None


def test_editar_perfil_validacoes_schema_e_conta_sem_senha(ambiente_conta):
    client, _, contas, _ = ambiente_conta
    ana = _cadastrar(client)
    h = _auth(ana["token"])

    # extra="forbid"
    assert client.put("/conta/eu", headers=h, json={"nome": "Ana", "campo_extra": 1}).status_code == 422
    # nova_senha < 8 caracteres
    assert client.patch("/conta/eu", headers=h, json={"senha_atual": SENHA, "nova_senha": "curta"}).status_code == 422
    # Apenas uma das senhas informada
    assert client.put("/conta/eu", headers=h, json={"nova_senha": NOVA_SENHA}).status_code == 422
    assert client.put("/conta/eu", headers=h, json={"senha_atual": SENHA}).status_code == 422
    # Sem autenticação -> 401
    assert client.put("/conta/eu", json={"nome": "X"}).status_code == 401
    assert client.post("/conta/consentimento/revogar").status_code == 401

    # Conta sem senha local (ex.: Google-only) não pode trocar senha local -> 403
    conta_google = Conta(
        estudante_id="est-google",
        email="google@exemplo.org",
        nome="G",
        termo_versao=TERMO_VERSAO,
        consentido_em="2026-12-01T12:00:00+00:00",
        criado_em="2026-12-01T12:00:00+00:00",
        google_sub="sub-123",
    )
    contas._contas["est-google"] = (conta_google, None)  # type: ignore[assignment]
    tok_g, _ = contas.abrir_sessao("est-google", 2.0)
    r_g = client.patch("/conta/eu", headers=_auth(tok_g), json={"senha_atual": SENHA, "nova_senha": NOVA_SENHA})
    assert r_g.status_code == 403


# ------------------------------------------------------------------ 4. Revogação de consentimento e bloqueio de planos
def test_revogar_consentimento_persiste_e_bloqueia_plano_e_recalculo(ambiente_conta):
    client, _, _, maestro = ambiente_conta
    ana = _cadastrar(client, email="ana@exemplo.org")
    h_ana = _auth(ana["token"])

    eu_antes = client.get("/conta/eu", headers=h_ana)
    assert eu_antes.status_code == 200
    assert eu_antes.json()["consentimento_ativo"] is True
    assert eu_antes.json()["consentimento_revogado_em"] is None

    rev = client.post("/conta/consentimento/revogar", headers=h_ana)
    assert rev.status_code == 200, rev.text
    dados_rev = rev.json()
    assert dados_rev["consentimento_ativo"] is False
    assert dados_rev["consentimento_revogado_em"]

    eu_depois = client.get("/conta/eu", headers=h_ana).json()
    assert eu_depois["consentimento_ativo"] is False
    assert eu_depois["consentimento_revogado_em"] == dados_rev["consentimento_revogado_em"]

    # Geração e recálculo de plano são recusados com 403 claro, sem acionar o Maestro
    p1 = client.post("/fluxo/plano", headers=h_ana, json={})
    assert p1.status_code == 403
    assert "consentimento" in p1.json()["detail"].lower()

    p2 = client.post("/fluxo/plano/recalcular", headers=h_ana, json={})
    assert p2.status_code == 403
    assert "consentimento" in p2.json()["detail"].lower()
    assert maestro.chamadas == 0


def test_revogar_consentimento_via_repositorio_jornada_bloqueia_plano(monkeypatch: pytest.MonkeyPatch):
    """Valida a integração padrão (`get_repositorio_contas` -> `RepositorioContasJornada`) sem override de contas."""
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    repo_jornada = RepositorioJornadaSQLite(":memory:")
    servico = ServicoJornada(repositorio=repo_jornada)
    maestro = _MaestroSentinela()
    app.dependency_overrides[obter_servico] = lambda: servico
    app.dependency_overrides[get_maestro] = lambda: maestro
    try:
        with TestClient(app) as client:
            ana = _cadastrar(client, email="ana.jornada@exemplo.org")
            h = _auth(ana["token"])

            upd = client.patch("/conta/eu", headers=h, json={"nome": "Ana Jornada"})
            assert upd.status_code == 200 and upd.json()["nome"] == "Ana Jornada"

            rev = client.post("/conta/consentimento/revogar", headers=h)
            assert rev.status_code == 200 and rev.json()["consentimento_ativo"] is False
            assert rev.json()["lgpd_pendente"] is False

            assert client.post("/fluxo/plano", headers=h, json={}).status_code == 403
            assert client.post("/fluxo/plano/recalcular", headers=h, json={}).status_code == 403
            assert maestro.chamadas == 0
    finally:
        app.dependency_overrides.pop(obter_servico, None)
        app.dependency_overrides.pop(get_maestro, None)


# ------------------------------------------------------------------ 5. Integração real Postgres (CI)
@pytest.mark.skipif(
    not os.environ.get("RAG_TEST_DATABASE_URL"),
    reason="requer Postgres com pgvector (RAG_TEST_DATABASE_URL)",
)
def test_integracao_pg_real_editar_perfil_e_revogar_consentimento(monkeypatch: pytest.MonkeyPatch):
    import psycopg

    url = os.environ["RAG_TEST_DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("TRUNCATE app.documentos, app.estudantes, app.contas, auditoria.chamadas_llm CASCADE")

    monkeypatch.setattr(settings, "database_url", url)
    monkeypatch.setattr(settings, "auth_obrigatoria", True)

    maestro = _MaestroSentinela()
    app.dependency_overrides[get_maestro] = lambda: maestro
    try:
        with TestClient(app) as client:
            ana = _cadastrar(client, email="pg.ana@exemplo.org", nome="Ana PG")
            _cadastrar(client, email="pg.bia@exemplo.org", nome="Bia PG")
            h = _auth(ana["token"])

            # Atualiza nome, e-mail e senha no Postgres real
            r_ok = client.put(
                "/conta/eu",
                headers=h,
                json={
                    "nome": "Ana Atualizada",
                    "email": "PG.ANA.NOVA@exemplo.org",
                    "senha_atual": SENHA,
                    "nova_senha": NOVA_SENHA,
                },
            )
            assert r_ok.status_code == 200, r_ok.text
            assert r_ok.json()["nome"] == "Ana Atualizada"
            assert r_ok.json()["email"] == "pg.ana.nova@exemplo.org"

            # E-mail duplicado -> 409; senha atual errada -> 403
            assert client.patch("/conta/eu", headers=h, json={"email": "pg.bia@exemplo.org"}).status_code == 409
            assert (
                client.patch("/conta/eu", headers=h, json={"senha_atual": SENHA, "nova_senha": "outra-senha-99"})
                .status_code
                == 403
            )

            # Login com nova senha funciona
            assert client.post("/conta/login", json={"email": "pg.ana.nova@exemplo.org", "senha": NOVA_SENHA}).status_code == 200

            # Revogar consentimento persiste em app.contas e bloqueia planos
            rev = client.post("/conta/consentimento/revogar", headers=h)
            assert rev.status_code == 200, rev.text
            assert rev.json()["consentimento_ativo"] is False
            assert rev.json()["consentimento_revogado_em"]

            eu = client.get("/conta/eu", headers=h).json()
            assert eu["consentimento_ativo"] is False
            assert eu["consentimento_revogado_em"] == rev.json()["consentimento_revogado_em"]

            # Confirma persistência real via RepositorioContasPg
            conta_pg = RepositorioContasPg(url).por_id(ana["estudante_id"])
            assert conta_pg is not None and conta_pg[0].consentimento_revogado_em is not None

            assert client.post("/fluxo/plano", headers=h, json={}).status_code == 403
            assert client.post("/fluxo/plano/recalcular", headers=h, json={}).status_code == 403
            assert maestro.chamadas == 0
    finally:
        app.dependency_overrides.pop(get_maestro, None)


def test_exportacao_canonica_sem_credenciais_e_reaceite(ambiente_conta):
    from datetime import date

    from app.modules.agentes.contratos import CheckIn, Material, PropostaGrade
    from app.modules.estudante.modelos import (
        CompromissoFixo, CredencialAgenda, MetaEstudo, PerfilEstudante,
        RegistroCheckIn, RegistroHistoricoEstudo,
    )

    client, repo, _, _ = ambiente_conta
    sessao = _cadastrar(client)
    outra = _cadastrar(client, "bia@exemplo.org", "Bia")
    estudante = sessao["estudante_id"]
    headers = _auth(sessao["token"])
    dia = date(2026, 12, 7)
    repo.salvar_perfil(PerfilEstudante(estudante_id=estudante, nome="Ana"))
    material = Material(id="mat", titulo="Cálculo", disciplina="Matemática", horas_estimadas=2, prazo=dia, carga="alta", dificuldade=3)
    repo.salvar_materiais(estudante, [material])
    repo.salvar_materiais(outra["estudante_id"], [material.model_copy(update={"id": "alheio"})])
    repo.salvar_compromisso(CompromissoFixo(
        id="aula", estudante_id=estudante, titulo="Aula", dias_semana=[0], inicio="08:00", fim="09:00",
    ))
    repo.salvar_meta(MetaEstudo(id="meta", estudante_id=estudante, titulo="Estudar", horas_semanais_meta=2))
    repo.registrar_checkin(RegistroCheckIn(
        estudante_id=estudante, data_referencia=dia, indice_capacidade=0.7,
        checkin=CheckIn(energia=4, horas_sono=8, estresse=2),
    ))
    repo.registrar_sessao_estudo(RegistroHistoricoEstudo(
        id="sessao-estudo", estudante_id=estudante, material_id="mat", dia=dia, minutos_estudados=20,
    ))
    proposta = PropostaGrade.model_validate_json(
        (API_DIR / "tests/fixtures/proposta/valida.json").read_text(),
    )
    repo.salvar_plano_confirmado(proposta.model_copy(update={"estudante_id": estudante}))
    repo.salvar_credencial_agenda(CredencialAgenda(
        estudante_id=estudante, access_token="leitura-segredo", refresh_token="renovacao-segredo",
    ))

    assert client.get("/conta/exportacao").status_code == 401
    assert client.post("/conta/consentimento/revogar", headers=headers).status_code == 200
    resposta = client.get("/conta/exportacao", headers=headers)
    assert resposta.status_code == 200
    assert resposta.headers["Cache-Control"] == "no-store"
    dados = resposta.json()
    assert dados["conta"]["consentimento_ativo"] is False
    assert dados["perfil"]["nome"] == "Ana"
    assert [m["id"] for m in dados["materiais"]] == ["mat"]
    for campo in ("compromissos", "metas", "checkins", "historico_estudo", "planos_confirmados"):
        assert len(dados[campo]) == 1
    assert dados["agenda"] == {
        "leitura_conectada": True, "escrita_conectada": False, "provedor_escrita": "nenhum",
    }
    for segredo in ("senha_hash", "senha_sal", "access_token", "refresh_token", sessao["token"],
                    "leitura-segredo", "renovacao-segredo"):
        assert segredo not in resposta.text

    reaceite = "/conta/consentimento/aceitar"
    assert client.post(reaceite, headers=headers, json={"termo_versao": "antigo"}).status_code == 409
    atual = client.post(reaceite, headers=headers, json={"termo_versao": TERMO_VERSAO})
    assert atual.status_code == 200
    assert atual.json()["consentimento_ativo"] is True
    assert atual.json()["consentimento_revogado_em"] is None


def test_exportacao_inclui_mais_de_365_checkins(ambiente_conta):
    from datetime import date, timedelta

    from app.modules.agentes.contratos import CheckIn
    from app.modules.estudante.modelos import RegistroCheckIn

    client, repo, _, _ = ambiente_conta
    sessao = _cadastrar(client)
    datas = [date(2025, 12, 7) - timedelta(days=i) for i in range(370)]
    for dia in datas:
        repo.registrar_checkin(RegistroCheckIn(
            estudante_id=sessao["estudante_id"], data_referencia=dia, indice_capacidade=0.7,
            checkin=CheckIn(energia=4, horas_sono=8, estresse=2),
        ))

    resposta = client.get("/conta/exportacao", headers=_auth(sessao["token"]))
    assert resposta.status_code == 200
    assert [registro["data_referencia"] for registro in resposta.json()["checkins"]] == [
        dia.isoformat() for dia in datas
    ]


def test_aceitar_consentimento_ativo_preserva_data(ambiente_conta, monkeypatch):
    from datetime import timedelta

    from app.modules.conta import repositorio_memoria

    client, _, _, _ = ambiente_conta
    sessao = _cadastrar(client)
    headers = _auth(sessao["token"])
    original = client.get("/conta/eu", headers=headers).json()["consentido_em"]
    assert original

    nova_data = repositorio_memoria.agora() + timedelta(seconds=1)
    monkeypatch.setattr(repositorio_memoria, "agora", lambda: nova_data)
    resposta = client.post("/conta/consentimento/aceitar", headers=headers, json={"termo_versao": TERMO_VERSAO})
    assert resposta.status_code == 200
    assert resposta.json()["consentido_em"] == original
