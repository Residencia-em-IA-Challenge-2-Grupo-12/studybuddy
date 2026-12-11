"""Gates de integração da Jornada no PostgreSQL 17 com pgvector."""

import hmac
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
from urllib.parse import parse_qs, urlencode
from uuid import uuid4

import httpx
import psycopg
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.errors import CheckViolation, InsufficientPrivilege
from psycopg.types.json import Jsonb
from pydantic import SecretStr

from app.modules.conta.dominio import ContaIndisponivelError
from app.core import cifra, rastreio
from app.core.config import settings
from app.main import app
from app.modules.agenda_escrita.calendarpit import autorizar_calendarpit
from app.modules.agenda_escrita.claimed_calendar import ClaimedCalendar, ErroAgendaEscrita
from app.modules.agenda_escrita.contratos import AcaoAgenda, ApprovalClaim, PassoEscrita
from app.modules.agenda_escrita.write_gate import WriteGateError
from app.modules.estudante.modelos import CredencialAgenda
from app.modules.estudante.repositorio import TABELAS_DO_ESTUDANTE
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg
from app.modules.conta import exclusao_pg
from app import dependencias
from app.modules.jornada import schemas, service, travas_pg
from app.modules.jornada.criptografia import CriptografiaCredenciais
from app.modules.jornada.estado_pg import EstadoConcorrenteError, carregar_estado_pg, salvar_estado_pg
from app.modules.jornada.google_auth import GoogleAuth
from app.modules.jornada.repositorio import CredencialEscrita
from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres
from app.modules.jornada.service import RecursosExclusao, ServicoJornada
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector
from app.modules.multimodal.service import CachePaginasPendentes, PaginasPendentes
from app.modules.multimodal.leitor_pdf import PaginaPDFExtraida

from test_google_auth_lgpd import ProvedorGoogle, chaves  # noqa: F401


pytestmark = pytest.mark.skipif(
    not os.environ.get("RAG_TEST_DATABASE_URL"), reason="requer Postgres com pgvector",
)

AGORA = datetime(2026, 11, 30, 12, tzinfo=UTC)
SEMANA = "2026-11-30"
ATE = "2026-12-06"
SENHA = "senha-jornada-pg17"
CHAVE = "chave-jornada-pg17-com-mais-de-32-bytes"
PERFIL = {
    "cronotipo": "matutino",
    "sono": {"inicio": "23:00", "fim": "07:00"},
    "refeicoes": {"cafe": "08:00", "almoco": "12:00", "jantar": "19:00"},
}
MATERIAL = {
    "disciplina": "Matemática", "titulo": "Matrizes", "carga": "alta",
    "horas_estimadas": 1, "dificuldade": 3, "prazo": ATE,
}
CHECKIN = {"humor": 4, "estresse": 2, "qualidade_sono": 4, "fadiga": 2, "horas_sono": 8}
TEXTO = "Disciplina: Matemática\nTítulo: Matrizes\n".encode()
CALLBACK = "http://127.0.0.1:8123/callback"
GOOGLE_RW = "https://www.googleapis.com/auth/calendar.events"
GOOGLE_RO = "https://www.googleapis.com/auth/calendar.readonly"
SQL = Path(__file__).resolve().parents[2] / "scripts/sql"
SQL_AUDITORIA = SQL / "auditoria/001_chamadas_llm.sql"
FIXTURES = Path(__file__).with_name("fixtures")


@dataclass
class Banco:
    url: str
    emails: list[str] = field(default_factory=list)
    estudantes: set[str] = field(default_factory=set)
    estados_login: list[str] = field(default_factory=list)

    def conectar(self):
        return psycopg.connect(self.url, autocommit=True, connect_timeout=3, options="-c statement_timeout=12000")

    def linhas(self, comando, params=()):
        with self.conectar() as conn:
            return conn.execute(comando, params).fetchall()

    def executar(self, comando, params=()):
        with self.conectar() as conn:
            return conn.execute(comando, params).rowcount

    def contar(self, tabela, estudante_id):
        consulta = sql.SQL("SELECT count(*) FROM {} WHERE estudante_id = %s").format(
            sql.Identifier(*tabela.split(".")),
        )
        return self.linhas(consulta, (estudante_id,))[0][0]

    def email(self):
        email = f"pg17-{uuid4().hex}@example.org"
        self.emails.append(email)
        return email

    def limpar(self):
        with self.conectar() as conn, conn.transaction():
            for estado in self.estados_login:
                conn.execute("DELETE FROM app.jornada_oauth_login_estados WHERE state_hash = %s", (estado,))
            encontrados = conn.execute(
                "SELECT estudante_id FROM app.contas WHERE email = ANY(%s)", (self.emails,),
            ).fetchall()
            for estudante_id in self.estudantes | {eid for (eid,) in encontrados}:
                conn.execute("DELETE FROM auditoria.chamadas_llm WHERE estudante_id = %s",
                             (rastreio.pseudonimo(estudante_id),))
                for tabela in ("documentos", "eventos_produto", "estudantes", "contas", "jornada_exclusoes_pendentes"):
                    conn.execute(sql.SQL("DELETE FROM app.{} WHERE estudante_id = %s").format(sql.Identifier(tabela)),
                                 (estudante_id,))


@pytest.fixture
def pg(monkeypatch):
    banco = Banco(os.environ["RAG_TEST_DATABASE_URL"])
    with banco.conectar() as conn:
        assert conn.info.server_version // 10000 == 17
    with banco.conectar() as conn:
        assert conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
        if conn.execute("SELECT to_regclass('auditoria.chamadas_llm')").fetchone()[0] is None:
            conn.execute(SQL_AUDITORIA.read_text(encoding="utf-8"))
    monkeypatch.setattr(settings, "database_url", banco.url)
    monkeypatch.setattr(settings, "credenciais_chave", CHAVE)
    monkeypatch.setattr(settings, "auth_obrigatoria", True)
    monkeypatch.setattr(settings, "auditoria_ativa", False)
    monkeypatch.setattr(settings, "arquivo_max_bytes", 10 * 1024 * 1024)
    try:
        yield banco
    finally:
        banco.limpar()


@contextmanager
def cliente_pg(pg, monkeypatch, *, url=None):
    with monkeypatch.context() as mp:
        mp.setattr(settings, "database_url", url or pg.url)
        repo = RepositorioJornadaPostgres(url or pg.url, agora=lambda: AGORA)
        servico = ServicoJornada(repositorio=repo, agora=repo.agora)
        mp.setitem(app.dependency_overrides, dependencias.obter_servico, lambda: servico)
        with TestClient(app) as cliente:
            yield cliente, servico


@pytest.fixture
def jornada(pg, monkeypatch):
    with cliente_pg(pg, monkeypatch) as ambiente:
        yield ambiente


@dataclass(frozen=True)
class Sessao:
    estudante_id: str
    email: str
    token: str

    @property
    def headers(self):
        return {"Authorization": f"Bearer {self.token}"}


def requisicao(cliente, metodo, rota, sessao=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if sessao is not None:
        headers = sessao.headers | headers
    return cliente.request(metodo, f"/api/v1{rota}", headers=headers, **kwargs)


def sucesso(cliente, metodo, rota, sessao=None, *, status=200, **kwargs):
    resposta = requisicao(cliente, metodo, rota, sessao, **kwargs)
    assert resposta.status_code == status, resposta.text
    return resposta.json() if resposta.content else None


def assert_erro(resposta, status, codigo):
    assert resposta.status_code == status, resposta.text
    assert resposta.json()["erro"]["codigo"] == codigo, resposta.text


def cadastrar(pg, cliente, nome="Estudante PG"):
    credenciais = {"email": pg.email(), "senha": SENHA}
    lgpd = {"versao_termo": "v1", "aceito": True}
    conta = sucesso(cliente, "POST", "/auth/cadastro", status=201,
                    json=credenciais | {"nome": nome, "consentimento_lgpd": lgpd})
    pg.estudantes.add(conta["estudante_id"])
    login = sucesso(cliente, "POST", "/auth/login", json=credenciais)
    assert login["estudante_id"] == conta["estudante_id"]
    sessao = Sessao(conta["estudante_id"], credenciais["email"], login["token"])
    assert not sucesso(cliente, "POST", "/auth/lgpd/consentir", sessao, json=lgpd)["consentimento_lgpd_pendente"]
    return sessao


def upload(cliente, sessao, nome="ementa.txt", dados=TEXTO):
    return requisicao(cliente, "POST", "/materiais/extracoes", sessao, files={"arquivo": (nome, dados, "text/plain")})


def confirmar_material(cliente, sessao, extracao):
    candidato, = extracao["materiais"]
    entrada = {"id": candidato["id"], **MATERIAL}
    resposta = sucesso(cliente, "POST", "/materiais/confirmar", sessao,
                       json={"extracao_id": extracao["extracao_id"], "aprovado": True, "materiais": [entrada], "janelas": []})
    assert resposta["materiais"] == [entrada]
    return entrada


def previa(cliente, sessao):
    plano = sucesso(cliente, "POST", "/planos/previas", sessao,
                    json={"semana_inicio": SEMANA, "duracao_bloco_min": 30, "meta_horas_semana": 1})
    assert plano["validacao"]["status"] == "APROVADO", plano
    assert plano["proposta"]["blocos"]
    return plano


def confirmar(cliente, sessao, plano, *, sincronizar=False):
    return requisicao(cliente, "POST", f"/planos/{plano['previa_id']}/confirmar", sessao, json={
        "client_request_id": uuid4().hex, "revisao_entrada": plano["revisao_entrada"],
        "digest_agenda": plano["digest_agenda"], "aprovacao_humana_explicita": True,
        "sincronizar_agenda": sincronizar,
    })


def preparar_plano(cliente, sessao):
    sucesso(cliente, "PUT", "/eu/perfil", sessao, json=PERFIL)
    resposta = upload(cliente, sessao)
    assert resposta.status_code == 200, resposta.text
    extracao = resposta.json()
    material = confirmar_material(cliente, sessao, extracao)
    sucesso(cliente, "PUT", f"/checkins/diarios/{SEMANA}", sessao, json=CHECKIN)
    return extracao, material


def checkin_sessao(cliente, sessao, plano):
    bloco = plano["proposta"]["blocos"][0]["bloco_ocorrencia_id"]
    registro = sucesso(cliente, "PUT", f"/checkins/sessoes/{bloco}", sessao,
                       json={"status": "parcial", "minutos_reais": 15})
    assert registro["minutos_reais"] == 15 and registro["planejado_min"] > 0
    return registro


def versao(pg, estudante_id):
    return pg.linhas("SELECT versao_estado FROM app.contas WHERE estudante_id = %s", (estudante_id,))[0][0]


def esperar_bloqueio(pg, bloqueador, trecho):
    with pg.conectar() as observador:
        fim = monotonic() + 5
        while monotonic() < fim:
            bloqueados = observador.execute(
                "SELECT pid FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid)) AND query LIKE %s",
                (bloqueador, f"%{trecho}%"),
            ).fetchall()
            if bloqueados:
                return
            sleep(0.02)
    pytest.fail(f"Nenhuma sessão bloqueada por {bloqueador} ao executar {trecho}")


class PausaTransacao:
    def __init__(self):
        self.entrou = Event()
        self.liberada = Event()
        self.pid = None

    def bloquear(self, conn):
        self.pid = conn.info.backend_pid
        self.entrou.set()
        assert self.liberada.wait(timeout=10), "A transação não foi liberada"


@pytest.mark.parametrize("via_http", [False, True], ids=["repositorio", "http"])
def test_versao_otimista_com_duas_transacoes(pg, jornada, monkeypatch, via_http):
    cliente, servico = jornada
    repo = servico.repositorio
    sessao = cadastrar(pg, cliente)
    antes = versao(pg, sessao.estudante_id)
    pausa = PausaTransacao()
    avancar = repo.avancar_estado

    def avancar_e_pausar(conn, estudante_id):
        avancar(conn, estudante_id)
        if not pausa.entrou.is_set():
            pausa.bloquear(conn)

    monkeypatch.setattr(repo, "avancar_estado", avancar_e_pausar)

    def gravar(cronotipo):
        perfil = PERFIL | {"cronotipo": cronotipo}
        if via_http:
            return requisicao(cliente, "PUT", "/eu/perfil", sessao, json=perfil)
        aluno = carregar_estado_pg(repo, sessao.estudante_id, token=sessao.token)
        aluno.perfil = schemas.PerfilIn.model_validate(perfil)
        salvar_estado_pg(repo, aluno)

    with ThreadPoolExecutor(max_workers=2) as executor:
        primeira = executor.submit(gravar, "matutino")
        try:
            assert pausa.entrou.wait(timeout=5)
            segunda = executor.submit(gravar, "vespertino")
            esperar_bloqueio(pg, pausa.pid, "FOR UPDATE")
        finally:
            pausa.liberada.set()
        if via_http:
            assert primeira.result(timeout=5).status_code == 200
            assert_erro(segunda.result(timeout=5), 409, "ESTADO_CONCORRENTE")
        else:
            primeira.result(timeout=5)
            with pytest.raises(EstadoConcorrenteError):
                segunda.result(timeout=5)

    assert versao(pg, sessao.estudante_id) == antes + 1
    assert sucesso(cliente, "GET", "/eu", sessao)["perfil"]["cronotipo"] == "matutino"


@pytest.mark.parametrize("primeira_operacao", ["upload", "exclusao"])
def test_upload_e_exclusao_disputam_trava_da_conta(pg, jornada, monkeypatch, primeira_operacao):
    cliente, servico = jornada
    repo = servico.repositorio
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    aluno = carregar_estado_pg(repo, sessao.estudante_id, token=sessao.token)
    pausa = PausaTransacao()
    if primeira_operacao == "upload":
        metodo, original = "avancar_estado", repo.avancar_estado
        modulo = repo
    else:
        metodo, original = "_apagar_dados", exclusao_pg._apagar_dados
        modulo = exclusao_pg

    def pausar(conn, *args):
        resultado = original(conn, *args)
        pausa.bloquear(conn)
        return resultado

    monkeypatch.setattr(modulo, metodo, pausar)
    operacoes = {"upload": lambda: upload(cliente, sessao), "exclusao": lambda: requisicao(cliente, "DELETE", "/eu", sessao)}
    segunda_operacao = "exclusao" if primeira_operacao == "upload" else "upload"
    with ThreadPoolExecutor(max_workers=2) as executor:
        primeira = executor.submit(operacoes[primeira_operacao])
        try:
            assert pausa.entrou.wait(timeout=5)
            segunda = executor.submit(operacoes[segunda_operacao])
            esperar_bloqueio(pg, pausa.pid, "FOR UPDATE")
        finally:
            pausa.liberada.set()
        respostas = {primeira_operacao: primeira.result(timeout=5), segunda_operacao: segunda.result(timeout=5)}

    assert respostas["exclusao"].status_code == 204, respostas["exclusao"].text
    if primeira_operacao == "upload":
        assert respostas["upload"].status_code == 200, respostas["upload"].text
    else:
        assert_erro(respostas["upload"], 401, "SESSAO_INVALIDA")
    aluno.arquivos["tardio"] = ("ementa.txt", sha256(TEXTO).hexdigest(), len(TEXTO), AGORA.isoformat())
    with pytest.raises(ContaIndisponivelError):
        salvar_estado_pg(repo, aluno, upload=("tardio", TEXTO))
    for tabela in ("app.jornada_arquivos", "app.jornada_extracoes", "app.materiais"):
        assert pg.contar(tabela, sessao.estudante_id) == 0


def test_trava_agenda_em_outra_conexao_e_http(pg, jornada):
    cliente, servico = jornada
    repo = servico.repositorio
    sessao = cadastrar(pg, cliente)
    with repo.trava_agenda(sessao.estudante_id):
        with ThreadPoolExecutor(max_workers=2) as executor:
            def contender():
                with repo.trava_agenda(sessao.estudante_id):
                    pytest.fail("A trava já está em uso")

            erro_repo = executor.submit(contender)
            resposta = executor.submit(requisicao, cliente, "DELETE", "/agenda/conexao", sessao)
            with pytest.raises(WriteGateError):
                erro_repo.result(timeout=7)
            assert_erro(resposta.result(timeout=7), 409, "AGENDA_OCUPADA")
    sucesso(cliente, "DELETE", "/agenda/conexao", sessao, status=204)


def test_unlock_com_conexao_interrompida_preserva_erro_original(pg):
    chave = uuid4().hex
    with pg.conectar() as conn, pytest.raises(RuntimeError, match="erro original"):
        with travas_pg.travar_agenda(pg.url, chave):
            (pid,), = conn.execute(
                """SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted
                   AND classid::bigint = (hashtextextended(%s, 0) >> 32) & 4294967295
                   AND objid::bigint = hashtextextended(%s, 0) & 4294967295""",
                (f"studybuddy:jornada-agenda:{chave}",) * 2,
            ).fetchall()
            assert conn.execute("SELECT pg_terminate_backend(%s, 3000)", (pid,)).fetchone() == (True,)
            raise RuntimeError("erro original")
    with travas_pg.travar_agenda(pg.url, chave):
        pass


def test_upload_bytea_nome_limite_e_gravacoes_subsequentes(pg, jornada):
    cliente, servico = jornada
    sessao = cadastrar(pg, cliente)
    for nome in (b"nul\x00.txt", b"controle\x1f.txt", b"del\x7f.txt", b"..", b"x" * 301):
        multipart = (
            b'--pg17\r\nContent-Disposition: form-data; name="arquivo"; filename="' + nome
            + b'"\r\nContent-Type: text/plain\r\n\r\n' + TEXTO + b"\r\n--pg17--\r\n"
        )
        resposta = requisicao(cliente, "POST", "/materiais/extracoes", sessao, content=multipart,
                              headers={"Content-Type": "multipart/form-data; boundary=pg17"})
        assert_erro(resposta, 422, "ARQUIVO_INVALIDO")
        assert resposta.json()["erro"]["mensagem"] == "Informe um nome de arquivo válido."
    assert_erro(upload(cliente, sessao, dados=b"x" * (10 * 1024 * 1024 + 1)), 422, "ARQUIVO_INVALIDO")
    assert pg.contar("app.jornada_arquivos", sessao.estudante_id) == 0

    resposta = upload(cliente, sessao, nome="../../ementa.txt")
    assert resposta.status_code == 200, resposta.text
    documento = resposta.json()["documento"]
    assert documento["nome_arquivo"] == "ementa.txt"
    consulta = "SELECT arquivo_id, nome, conteudo, criado_em, xmin FROM app.jornada_arquivos WHERE estudante_id = %s"
    bruto = pg.linhas(consulta, (sessao.estudante_id,))
    assert bruto[0][:3] == (documento["id"], "ementa.txt", TEXTO)
    artefato = servico.carregar(sessao.estudante_id).arquivos[documento["id"]]
    criado_em = artefato[3]
    assert isinstance(criado_em, str) and datetime.fromisoformat(criado_em) == AGORA

    sucesso(cliente, "PUT", "/eu/perfil", sessao, json=PERFIL)
    sucesso(cliente, "PUT", f"/checkins/diarios/{SEMANA}", sessao, json=CHECKIN)
    assert pg.linhas(consulta, (sessao.estudante_id,)) == bruto


def test_chave_pg_obrigatoria_no_lifespan_e_compatibilidade_legada(pg, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", pg.url)
    monkeypatch.setenv("AUDITORIA_SAL", "sal-nao-e-chave")
    monkeypatch.setenv("CREDENCIAIS_CHAVE", "")
    monkeypatch.setattr(settings, "auditoria_sal", "sal-nao-e-chave")
    monkeypatch.setattr(settings, "credenciais_chave", "")
    monkeypatch.setattr(dependencias, "_servico_padrao", None)
    with pytest.raises(cifra.ChaveAusente, match="CREDENCIAIS_CHAVE"):
        CriptografiaCredenciais(postgres=True)
    with pytest.raises(cifra.ChaveAusente, match="CREDENCIAIS_CHAVE"):
        with TestClient(app):
            pytest.fail("A API iniciou sem a chave obrigatória")

    monkeypatch.setattr(settings, "credenciais_chave", CHAVE)
    cripto = CriptografiaCredenciais(postgres=True)
    segredo = SecretStr("secreto-pg17")
    cifrado = cripto.cifrar(segredo, estudante_id="estudante-a", finalidade="agenda")
    derivada = hmac.digest(CHAVE.encode(), b"studybuddy:jornada-aesgcm:v1", "sha256")
    assert AESGCM(derivada).decrypt(cifrado[:12], cifrado[12:], b'["estudante-a","agenda"]') == b"secreto-pg17"
    with pytest.raises(InvalidTag):
        cripto.decifrar(cifrado, estudante_id="estudante-b", finalidade="agenda")
    with pytest.raises(InvalidTag):
        cripto.decifrar(cifrado, estudante_id="estudante-a", finalidade="oauth")

    legado = cifra.cifrar("segredo-legado", contexto="agenda:estudante-a")
    assert legado.startswith("enc:v1:")
    assert cifra.decifrar(legado, contexto="agenda:estudante-a") == "segredo-legado"


def criar_claim(sessao, confirmacao, *, acoes=(), passos=(), status="enviado", claim_id=None):
    return ApprovalClaim(
        claim_id=claim_id or uuid4().hex, estudante_id=sessao.estudante_id, plano_id=confirmacao["plano_id"],
        secao="semana_atual", provedor="calendarpit", status=status, aprovacao_humana_explicita=True,
        revisao_entrada=1, digest_agenda="digest", acoes=acoes, passos=passos,
    )


def test_indice_rejeita_segundo_claim_enviado_concorrente(pg, jornada):
    cliente, servico = jornada
    repo = servico.repositorio
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    resposta = confirmar(cliente, sessao, previa(cliente, sessao))
    assert resposta.status_code == 200, resposta.text
    plano = resposta.json()
    primeiro = criar_claim(sessao, plano)
    segundo = criar_claim(sessao, plano)

    def inserir_segundo():
        with repo.conexao() as conn, conn.transaction():
            travas_pg.definir_titular(conn, sessao.estudante_id)
            repo.inserir_claim(conn, segundo, plano["versao_plano"])

    with ThreadPoolExecutor(max_workers=1) as executor:
        with repo.conexao() as conn, conn.transaction():
            travas_pg.definir_titular(conn, sessao.estudante_id)
            repo.inserir_claim(conn, primeiro, plano["versao_plano"])
            contender = executor.submit(inserir_segundo)
            esperar_bloqueio(pg, conn.info.backend_pid, "INSERT INTO app.jornada_claims_escrita")
        with pytest.raises(WriteGateError, match="reivindicação ativa"):
            contender.result(timeout=5)
    assert repo.obter_claim(sessao.estudante_id, primeiro.claim_id).status == "enviado"
    assert repo.obter_claim(sessao.estudante_id, segundo.claim_id) is None


def semear_documento(pg, estudante_id, *materiais):
    with pg.conectar() as conn, conn.transaction():
        conn.execute("INSERT INTO app.documentos (estudante_id, documento_id, arquivo) VALUES (%s, 'doc', 'aula.pdf')",
                     (estudante_id,))
        conn.execute(
            """INSERT INTO app.material_trechos (estudante_id, documento_id, pagina, chunk_id, arquivo, texto, embedding)
               VALUES (%s, 'doc', 1, 0, 'aula.pdf', 'Trecho vetorizado', %s::vector)""",
            (estudante_id, "[" + ",".join(["0.1"] * 1024) + "]"),
        )
        for material_id in materiais:
            conn.execute(
                "INSERT INTO app.documento_materiais (estudante_id, material_id, documento_id) VALUES (%s, %s, 'doc')",
                (estudante_id, material_id),
            )


def test_constraints_e_triggers_de_minutos_lgpd_e_consentimento(pg, jornada):
    cliente, _ = jornada
    eid = cadastrar(pg, cliente).estudante_id
    with pg.conectar() as conn, conn.transaction():
        conn.execute(
            """INSERT INTO app.historico_estudo (estudante_id, id, material_id, dia, minutos_estudados, planejado_min)
               VALUES (%s, 'historico', 'material', %s, 10, 30)""", (eid, SEMANA),
        )
        conn.execute(
            """INSERT INTO app.jornada_checkins_sessoes
               (estudante_id, bloco_ocorrencia_id, minutos_reais, planejado_min, checkin_json)
               VALUES (%s, 'bloco', 10, 30, '{}')""", (eid,),
        )
        for tabela, minutos in (("historico_estudo", "minutos_estudados"), ("jornada_checkins_sessoes", "minutos_reais")):
            atualizar = sql.SQL(
                "UPDATE app.{} SET planejado_min = {}, {} = 20 WHERE estudante_id = %s RETURNING planejado_min, {}",
            )
            campo = sql.Identifier(minutos)
            with pytest.raises(CheckViolation) as falha, conn.transaction():
                conn.execute(atualizar.format(sql.Identifier(tabela), sql.Literal(31), campo, campo), (eid,))
            assert falha.value.sqlstate == "23514" and "planejado_min" in str(falha.value)
            assert conn.execute(atualizar.format(sql.Identifier(tabela), sql.Literal(30), campo, campo),
                                (eid,)).fetchone() == (30, 20)

        for coluna in ("termo_versao", "consentido_em"):
            with pytest.raises(CheckViolation) as falha, conn.transaction():
                conn.execute(sql.SQL("UPDATE app.contas SET {} = NULL WHERE estudante_id = %s").format(
                    sql.Identifier(coluna),
                ), (eid,))
            assert falha.value.diag.constraint_name == "ck_contas_lgpd"
        with pytest.raises(CheckViolation) as falha, conn.transaction():
            conn.execute(
                """INSERT INTO app.jornada_consentimentos_llm (estudante_id, ordem, consentido, versao_termo, registrado_em)
                   VALUES (%s, -1, true, 'v1', %s)""", (eid, AGORA),
            )
        assert falha.value.diag.constraint_name == "jornada_consentimentos_llm_ordem_check"


def test_perfil_legado_sem_cafe_ou_com_horario_invalido(pg, jornada):
    cliente, _ = jornada
    sessao = cadastrar(pg, cliente)
    sucesso(cliente, "PUT", "/eu/perfil", sessao, json=PERFIL)
    pg.executar("UPDATE app.estudantes SET refeicao_cafe = NULL WHERE estudante_id = %s", (sessao.estudante_id,))
    assert sucesso(cliente, "GET", "/eu", sessao)["perfil"]["refeicoes"]["cafe"] == "07:00:00"
    pg.executar("UPDATE app.estudantes SET sono_inicio = 'invalido' WHERE estudante_id = %s", (sessao.estudante_id,))
    resposta = sucesso(cliente, "GET", "/eu", sessao)
    assert resposta["perfil"] is None
    assert "PERFIL" in {pendencia["codigo"] for pendencia in resposta["pendencias"]}
    sucesso(cliente, "PUT", "/eu/perfil", sessao, json=PERFIL)
    assert sucesso(cliente, "GET", "/eu", sessao)["perfil"]["refeicoes"]["cafe"] == "08:00:00"


def test_escrita_dirigida_preserva_documento_e_trechos_compartilhados(pg, jornada):
    cliente, _ = jornada
    sessao = cadastrar(pg, cliente)
    eid = sessao.estudante_id
    alvo, irmao = [
        sucesso(cliente, "POST", "/materiais", sessao, json=MATERIAL | {"titulo": titulo}, status=201)
        for titulo in ("Matrizes I", "Matrizes II")
    ]
    semear_documento(pg, eid, alvo["id"], irmao["id"])
    consultas = (
        "SELECT documento_id, arquivo, xmin FROM app.documentos WHERE estudante_id = %s",
        "SELECT documento_id, texto, xmin FROM app.material_trechos WHERE estudante_id = %s",
        "SELECT titulo, xmin FROM app.materiais WHERE estudante_id = %s AND titulo = 'Matrizes II'",
    )
    antes = [pg.linhas(consulta, (eid,)) for consulta in consultas]
    sucesso(cliente, "PUT", f"/materiais/{alvo['id']}", sessao, json=MATERIAL | {"titulo": "Matrizes revisadas"})
    assert pg.contar("app.documento_materiais", eid) == 2
    assert [pg.linhas(consulta, (eid,)) for consulta in consultas] == antes

    sucesso(cliente, "DELETE", f"/materiais/{alvo['id']}", sessao, status=204)
    assert pg.linhas("SELECT material_id FROM app.documento_materiais WHERE estudante_id = %s", (eid,)) == [(irmao["id"],)]
    assert [pg.linhas(consulta, (eid,)) for consulta in consultas] == antes


class CalendarPitHTTP:
    def __init__(self):
        self.eventos = {}
        self.estado = None
        self.operacoes = []

    def responder(self, pedido):
        rota = pedido.url.path
        metodo = pedido.method
        self.operacoes.append((metodo, rota))
        if rota == "/oauth/authorize":
            if metodo == "GET":
                self.estado = pedido.url.params["state"]
                return httpx.Response(200, text='<input name="consent" value="consentimento">')
            campos = parse_qs(pedido.content.decode())
            assert campos["consent"] == ["consentimento"] and campos["decision"] == ["approve"]
            retorno = urlencode({"code": "codigo-calendarpit", "state": self.estado})
            return httpx.Response(302, headers={"Location": f"{CALLBACK}?{retorno}"})
        if rota == "/oauth/token":
            assert parse_qs(pedido.content.decode())["code"] == ["codigo-calendarpit"]
            return httpx.Response(200, json={"access_token": "token-calendarpit-pg17"})

        assert pedido.headers["Authorization"] == "Bearer token-calendarpit-pg17"
        prefixo, calendario, eventos, *identificadores = rota.removeprefix("/calendar/v3/").split("/")
        assert (prefixo, eventos) == ("calendars", "events")
        calendario_eventos = self.eventos.setdefault(calendario, {})
        if not identificadores:
            if metodo == "GET":
                return httpx.Response(200, json={"items": list(calendario_eventos.values())})
            assert metodo == "POST"
            corpo = json.loads(pedido.content)
            id_evento = corpo["id"]
            if id_evento in calendario_eventos:
                return httpx.Response(409)
        else:
            id_evento, = identificadores
            anterior = calendario_eventos.get(id_evento)
            if anterior is None:
                return httpx.Response(404)
            if metodo == "GET":
                return httpx.Response(200, json=anterior)
            assert pedido.headers["If-Match"] == anterior["etag"]
            if metodo == "DELETE":
                del calendario_eventos[id_evento]
                return httpx.Response(204)
            assert metodo == "PATCH"
            corpo = anterior | json.loads(pedido.content)
        evento = corpo | {"etag": f'"v{len(self.operacoes)}"'}
        calendario_eventos[id_evento] = evento
        return httpx.Response(200, json=evento)


@pytest.fixture
def calendarpit(monkeypatch):
    provedor = CalendarPitHTTP()
    transporte = httpx.MockTransport(provedor.responder)
    monkeypatch.setattr(settings, "calendarpit_origin", "http://127.0.0.1:4173")
    monkeypatch.setattr(service, "autorizar_calendarpit", partial(autorizar_calendarpit, transport=transporte))
    monkeypatch.setattr(service, "ClaimedCalendar", partial(ClaimedCalendar, transport=transporte))
    return provedor


def conectar_calendarpit(cliente, sessao):
    usuario = uuid4().hex
    resultado = sucesso(cliente, "POST", "/agenda/calendarpit/conectar", sessao, json={
        "estudante_sintetico": usuario, "client_id": "cliente-ci", "client_secret": "segredo-ci", "redirect_uri": CALLBACK,
    })
    assert resultado == {"provedor_agenda": "calendarpit"}
    return f"{usuario}-calendar"


def sincronizar_plano(cliente, sessao):
    resposta = confirmar(cliente, sessao, previa(cliente, sessao), sincronizar=True)
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["reivindicacao_escrita"]["status"] == "sincronizado", resposta.text
    return sucesso(cliente, "GET", "/planos", sessao, params={"semana": SEMANA})


def url_papel_aplicacao(pg):
    return make_conninfo(pg.url, user="studybuddy_app", password="studybuddy_app")


@pytest.fixture
def google(monkeypatch, chaves):
    monkeypatch.setattr(settings, "google_oauth_client_id", "aplicacao")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "segredo-do-cliente")
    monkeypatch.setattr(settings, "google_oauth_redirect_uri", CALLBACK)
    monkeypatch.setattr(settings, "google_calendar_rw_redirect_uri", CALLBACK)
    monkeypatch.setattr(settings, "google_calendar_rw_escopo", GOOGLE_RW)
    monkeypatch.setattr(settings, "google_oauth_frontend_url", "")
    return ProvedorGoogle(chaves)


def entrar_google(pg, cliente, provedor, email):
    inicio = sucesso(cliente, "GET", "/auth/google/iniciar")
    estado = provedor.iniciar(inicio["url_autorizacao"])
    pg.estados_login.append(sha256(estado.encode()).hexdigest())
    provedor.claims.update(sub=f"sub-{email}", email=email, name="Estudante PG")
    codigo = sucesso(cliente, "GET", "/auth/google/callback", params={"state": estado, "code": "codigo-google"})
    login = sucesso(cliente, "POST", "/auth/google/trocar", json=codigo)
    assert_erro(requisicao(cliente, "POST", "/auth/google/trocar", json=codigo), 400, "GOOGLE_OAUTH")
    return Sessao(login["estudante_id"], email, login["token"])


def iniciar_oauth_agenda(cliente, sessao):
    inicio = sucesso(cliente, "GET", "/agenda/google/iniciar", sessao)
    assert "state=" in inicio["url_autorizacao"]


def semear_janela(pg, sessao, extracao):
    janela = {
        "janela": {"dia": ATE, "inicio": "11:00", "fim": "12:00"},
        "tipo": "ocupado", "descricao": "Revisão", "evidencia": {"pagina": 1, "trecho": "Revisão"}, "confianca": 0.9,
    }
    revisao = {campo: janela[campo] for campo in ("janela", "tipo", "descricao")} | {"indice": 0}
    with pg.conectar() as conn, conn.transaction():
        chaves = (sessao.estudante_id, extracao["extracao_id"])
        conn.execute(
            """UPDATE app.jornada_extracoes SET extracao_json = jsonb_set(extracao_json, '{janelas}', %s),
                   confirmacao_json = jsonb_set(jsonb_set(confirmacao_json, '{0,janelas}', %s), '{1,janelas}', %s)
               WHERE estudante_id = %s AND extracao_id = %s""",
            (Jsonb([janela]), Jsonb([revisao]), Jsonb([janela]), *chaves),
        )
        conn.execute(
            """INSERT INTO app.jornada_janelas_extraidas (estudante_id, extracao_id, janela_id, janela_json)
               VALUES (%s, %s, '0', %s)""", (*chaves, Jsonb(janela)),
        )


TABELAS_RLS = (
    *TABELAS_DO_ESTUDANTE,
    "documentos", "documento_materiais", "material_trechos",
    "jornada_oauth_agenda_estados", "jornada_credenciais_escrita", "jornada_consentimentos_llm",
    "jornada_compromissos", "jornada_arquivos", "jornada_extracoes", "jornada_janelas_extraidas",
    "jornada_fontes_materiais", "jornada_checkins_diarios", "jornada_checkins_sessoes", "jornada_previas",
    "jornada_planos", "jornada_confirmacoes", "jornada_conversas", "jornada_turnos", "jornada_claims_escrita",
)


def verificar_rls(url, titular, outro):
    with psycopg.connect(url, connect_timeout=3) as conn, conn.transaction():
        assert conn.execute(
            "SELECT rolname, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls "
            "FROM pg_roles WHERE rolname = current_user",
        ).fetchone() == ("studybuddy_app", True, False, False, False, False)
        for tabela in TABELAS_RLS:
            consulta = sql.SQL("SELECT count(*) FROM app.{}").format(sql.Identifier(tabela))
            assert conn.execute(consulta).fetchone() == (0,), tabela
        conn.execute(sql.SQL("SET LOCAL app.estudante_id = {}").format(sql.Literal(titular)))
        for tabela in TABELAS_RLS:
            consulta = sql.SQL("SELECT count(*) FROM app.{} WHERE estudante_id = %s").format(sql.Identifier(tabela))
            assert conn.execute(consulta, (titular,)).fetchone()[0] > 0, tabela
            assert conn.execute(consulta, (outro,)).fetchone() == (0,), tabela
            mover_linha = sql.SQL("UPDATE app.{} SET estudante_id = %s WHERE estudante_id = %s").format(
                sql.Identifier(tabela),
            )
            with pytest.raises(InsufficientPrivilege, match="row-level security"), conn.transaction():
                conn.execute(mover_linha, (outro, titular))

        for comando, params in (
            ("""INSERT INTO app.jornada_consentimentos_llm (estudante_id, ordem, consentido, versao_termo, registrado_em)
                VALUES (%s, 42, true, 'v1', %s)""", (outro, AGORA)),
            ("""UPDATE app.jornada_consentimentos_llm SET estudante_id = %s, ordem = 42
                WHERE estudante_id = %s AND ordem = 0""", (outro, titular)),
        ):
            with pytest.raises(InsufficientPrivilege, match="row-level security") as falha, conn.transaction():
                conn.execute(comando, params)
            assert falha.value.sqlstate == "42501"
        assert conn.execute(
            "UPDATE app.jornada_consentimentos_llm SET consentido = false WHERE estudante_id = %s", (outro,),
        ).rowcount == 0


def test_crud_http_e_with_check_com_login_nobypassrls(pg, monkeypatch, calendarpit, google):
    url = url_papel_aplicacao(pg)
    cache = CachePaginasPendentes()
    monkeypatch.setitem(app.dependency_overrides, dependencias.get_cache_paginas, lambda: cache)
    with cliente_pg(pg, monkeypatch, url=url) as (cliente, servico):
        monkeypatch.setattr(servico, "google_auth", GoogleAuth(servico.repositorio, transport=httpx.MockTransport(google)))
        estudantes = []
        materias = []
        for nome in ("Estudante A", "Estudante B"):
            local = cadastrar(pg, cliente, nome)
            sessao = entrar_google(pg, cliente, google, local.email)
            assert sessao.estudante_id == local.estudante_id
            lgpd = {"aceito": True, "versao_termo": "v1"}
            sucesso(cliente, "POST", "/auth/lgpd/consentir", sessao, json=lgpd)
            extracao, material = preparar_plano(cliente, sessao)
            compromisso = {"dia": SEMANA, "inicio": "08:00:00", "fim": "10:00:00"}
            compromissos = {"compromissos": [compromisso], "sem_compromissos_fixos": False}
            sucesso(cliente, "PUT", "/eu/compromissos", sessao, json=compromissos)
            assert sucesso(cliente, "GET", "/eu/compromissos", sessao) == compromissos
            sucesso(cliente, "PUT", "/eu/consentimentos/llm", sessao, json={"consentido": True, "versao_termo": "v1"})
            iniciar_oauth_agenda(cliente, sessao)
            conectar_calendarpit(cliente, sessao)
            plano = sincronizar_plano(cliente, sessao)
            checkin_sessao(cliente, sessao, plano)
            turno = sucesso(cliente, "POST", "/mentor/turnos", sessao,
                            json={"client_turn_id": "turno-1", "acao": "mensagem", "texto": "Como estudar?"})
            assert turno["tipo"] == "resposta"
            semear_janela(pg, sessao, extracao)
            semear_documento(pg, sessao.estudante_id, material["id"])
            fluxo = cliente.get("/fluxo/perfil", headers=sessao.headers)
            assert fluxo.status_code == 200 and fluxo.json()["estudante_id"] == sessao.estudante_id
            criado = cliente.post("/fluxo/materiais/itens", headers=sessao.headers, json=MATERIAL)
            assert criado.status_code == 201, criado.text
            id_legado = criado.json()["id"]
            atualizado = cliente.put(
                f"/fluxo/materiais/{id_legado}", headers=sessao.headers, json=MATERIAL | {"titulo": "Revisão"},
            )
            assert atualizado.status_code == 200 and atualizado.json()["titulo"] == "Revisão", atualizado.text
            assert cliente.delete(f"/fluxo/materiais/{id_legado}", headers=sessao.headers).status_code == 204
            assert pg.contar("app.documento_materiais", sessao.estudante_id) == 1
            assert pg.contar("app.material_trechos", sessao.estudante_id) == 1
            cache.guardar(sessao.estudante_id, PaginasPendentes("pendente", "aula.pdf", "", ()))
            evento = cliente.post("/metricas/eventos", headers=sessao.headers, json={"nome": "checkin_exibido"})
            assert evento.status_code == 204, evento.text
            resumo = cliente.get("/metricas/resumo", headers=sessao.headers)
            assert resumo.status_code == 200 and resumo.json()["checkins"]["exibidos"] == 1, resumo.text
            semear_dados_legados(pg, sessao.estudante_id, material["id"])
            RepositorioEstudantePg(url).salvar_credencial_agenda(CredencialAgenda(
                estudante_id=sessao.estudante_id, access_token="token-leitura-fixture", escopo=GOOGLE_RO,
            ))
            estudantes.append(sessao)
            materias.append(material)

        a, b = estudantes
        for sessao, outra, material, material_alheio in ((a, b, *materias), (b, a, *reversed(materias))):
            assert sucesso(cliente, "GET", "/eu", sessao)["estudante_id"] == sessao.estudante_id
            assert sucesso(cliente, "GET", "/materiais", sessao) == [material]
            assert_erro(requisicao(cliente, "DELETE", f"/materiais/{material_alheio['id']}", sessao),
                        404, "NAO_ENCONTRADO")
            verificar_rls(url, sessao.estudante_id, outra.estudante_id)

        for sessao in estudantes:
            sucesso(cliente, "DELETE", "/eu", sessao, status=204)
            assert cache.ler(sessao.estudante_id, "pendente") is None
            assert_erro(requisicao(cliente, "GET", "/eu", sessao), 401, "SESSAO_INVALIDA")
            assert all(pg.contar(f"app.{tabela}", sessao.estudante_id) == 0 for tabela in TABELAS_RLS)


def semear_dados_legados(pg, eid, material_id):
    with pg.conectar() as conn, conn.transaction():
        conn.execute("INSERT INTO app.maestro_sessoes (estudante_id, sessao_id) VALUES (%s, 's1')", (eid,))
        conn.execute("""INSERT INTO app.maestro_mensagens (estudante_id, sessao_id, papel, texto)
                        VALUES (%s, 's1', 'estudante', 'Como estudar?')""", (eid,))
        conn.execute(
            """INSERT INTO app.notificacoes (estudante_id, notificacao_id, tipo, data_referencia, intencao, mensagem)
               VALUES (%s, 'n1', 'checkin_matinal', %s, 'check-in', 'Bom dia')""", (eid, SEMANA),
        )
        conn.execute(
            """INSERT INTO app.metas_estudo (estudante_id, id, titulo, horas_semanais_meta)
               VALUES (%s, 'meta', 'Estudar', 1)""", (eid,),
        )
        conn.execute(
            """INSERT INTO app.checkins (estudante_id, data_referencia, energia, horas_sono, estresse,
                                         indice_capacidade, criado_em)
               VALUES (%s, %s, 4, 8, 2, 0.8, %s)""", (eid, SEMANA, AGORA.isoformat()),
        )
        conn.execute(
            """INSERT INTO app.historico_estudo (estudante_id, id, material_id, dia, minutos_estudados, planejado_min)
               VALUES (%s, 'historico', %s, %s, 15, 30)""", (eid, material_id, SEMANA),
        )
        conn.execute(
            """INSERT INTO app.compromissos_fixos (estudante_id, id, titulo, dias_semana, inicio, fim)
               VALUES (%s, 'compromisso', 'Aula', '[0]', '08:00', '10:00')""", (eid,),
        )
        conn.execute(
            """INSERT INTO app.contextos_snapshot (estudante_id, semana_inicio, contexto_json, atualizado_em)
               VALUES (%s, %s, '{}', %s)""", (eid, SEMANA, AGORA.isoformat()),
        )
        conn.execute(
            """INSERT INTO app.planos_confirmados (estudante_id, semana_inicio, proposta_json, confirmado_em)
               VALUES (%s, %s, '{}', %s)""", (eid, SEMANA, AGORA.isoformat()),
        )


def test_exclusao_lgpd_reverte_falha_tardia_e_retoma_revogacoes_sem_conexao(
    pg, jornada, monkeypatch, calendarpit, google,
):
    cliente, servico = jornada
    repo = servico.repositorio
    sessao = cadastrar(pg, cliente)
    eid = sessao.estudante_id
    extracao, material = preparar_plano(cliente, sessao)
    compromisso = {"dia": SEMANA, "inicio": "08:00", "fim": "10:00"}
    sucesso(cliente, "PUT", "/eu/compromissos", sessao,
            json={"compromissos": [compromisso], "sem_compromissos_fixos": False})
    sucesso(cliente, "PUT", "/eu/consentimentos/llm", sessao, json={"consentido": False, "versao_termo": "v1"})
    conectar_calendarpit(cliente, sessao)
    plano = sincronizar_plano(cliente, sessao)
    checkin_sessao(cliente, sessao, plano)
    sucesso(cliente, "POST", "/mentor/turnos", sessao, json={
        "acao": "mensagem", "client_turn_id": "turno-lgpd", "texto": "Como estudar?",
    })
    semear_janela(pg, sessao, extracao)
    semear_documento(pg, eid, material["id"])
    semear_dados_legados(pg, eid, material["id"])
    RepositorioEstudantePg(pg.url).registrar_evento(eid, "checkin_exibido")
    with repo.escrita(eid) as (conn, conta):
        repo._emitir_troca(conn, conta)
    RepositorioEstudantePg(pg.url).salvar_credencial_agenda(CredencialAgenda(
        estudante_id=eid, access_token="acesso-leitura", refresh_token="refresh-leitura", escopo=GOOGLE_RO,
    ))
    repo.salvar_credencial_escrita(CredencialEscrita(
        eid, "google_calendar", "primary", SecretStr("acesso-escrita"), GOOGLE_RW,
        refresh_token=SecretStr("refresh-escrita"),
    ))
    iniciar_oauth_agenda(cliente, sessao)
    pseudo = rastreio.pseudonimo(eid)
    pg.executar(
        """INSERT INTO auditoria.chamadas_llm (estudante_id, momento, agente, prompt_hash)
           VALUES (%s, %s, 'teste-pg17', 'hash')""", (pseudo, AGORA.isoformat()),
    )

    tabelas = (
        *exclusao_pg.TABELAS_OPERACIONAIS_PG, "app.contas", "app.sessoes", "app.jornada_oauth_trocas",
        *(f"app.{nome}" for nome in TABELAS_RLS),
    )

    def contagens():
        return {tabela: pg.contar(tabela, eid) for tabela in tabelas} | {
            "auditoria.chamadas_llm": pg.contar("auditoria.chamadas_llm", pseudo),
        }

    def pendencias():
        return pg.linhas(
            """SELECT tipo, alvo_id, segredo_enc FROM app.jornada_exclusoes_pendentes
               WHERE estudante_id = %s ORDER BY tipo""", (eid,),
        )

    def excluir(senha=SENHA, titular=sessao):
        return cliente.request("DELETE", "/conta", headers=titular.headers, json={"senha": senha})

    assert not [tabela for tabela, total in contagens().items() if total == 0]
    assert not pendencias()

    incorreta = excluir(senha="senha-errada")
    assert incorreta.status_code == 403 and "Senha incorreta" in incorreta.json()["detail"]

    # A sessão passa pelo middleware e é revogada antes de o DELETE obter o lock da conta.
    sessao_extra = sucesso(cliente, "POST", "/auth/login", json={"email": sessao.email, "senha": SENHA})
    apagar_conta = servico.apagar_conta
    with monkeypatch.context() as mp:
        def revogar_e_apagar(*args, **kwargs):
            repo.revogar_sessao(sessao_extra["token"])
            return apagar_conta(*args, **kwargs)

        mp.setattr(servico, "apagar_conta", revogar_e_apagar)
        invalida = excluir(titular=Sessao(eid, sessao.email, sessao_extra["token"]))
        assert invalida.status_code == 401 and invalida.headers["WWW-Authenticate"] == "Bearer"
        assert invalida.json()["detail"] == "Sessão inválida ou expirada."

    antes = contagens()
    apagar_dados = exclusao_pg._apagar_dados
    revogacoes = []
    abertas = set()
    conectar = repo.conexao

    @contextmanager
    def rastrear_conexoes():
        with conectar() as conn:
            abertas.add(conn)
            try:
                yield conn
            finally:
                abertas.remove(conn)

    def revogar(token):
        assert not abertas
        assert pg.contar("app.contas", eid) == 0
        assert pg.contar("auditoria.chamadas_llm", pseudo) == 0
        revogacoes.append(token.get_secret_value())
        return False

    monkeypatch.setattr(repo, "conexao", rastrear_conexoes)
    monkeypatch.setattr(servico.google_auth, "revogar_token", revogar)
    with monkeypatch.context() as mp:
        def falhar_apos_deletes(conn, estudante_id, pseudonimo):
            assert apagar_dados(conn, estudante_id, pseudonimo)[1:] == (True, 1)
            assert conn.execute("SELECT 1 FROM app.contas WHERE estudante_id = %s", (eid,)).fetchone() is None
            assert len(conn.execute(
                "SELECT 1 FROM app.jornada_exclusoes_pendentes WHERE estudante_id = %s", (eid,),
            ).fetchall()) == 2
            conn.execute("SELECT 1 / 0")

        mp.setattr(exclusao_pg, "_apagar_dados", falhar_apos_deletes)
        falha = excluir()
        assert falha.status_code == 500 and falha.json()["codigo"] == "erro_interno"
    assert contagens() == antes
    assert not pendencias() and not revogacoes
    sucesso(cliente, "GET", "/eu", sessao)

    excluida = excluir()
    assert excluida.status_code == 200, excluida.text
    assert excluida.json()["colecao_de_materiais_apagada"] and excluida.json()["chamadas_de_llm_apagadas"] == 1
    assert not any(contagens().values())
    assert_erro(requisicao(cliente, "GET", "/eu", sessao), 401, "SESSAO_INVALIDA")
    assert excluir().status_code == 401
    assert revogacoes == ["refresh-leitura", "refresh-escrita"]
    staged = pendencias()
    assert len(staged) == 2
    for (tipo, alvo_id, cifrado), token in zip(staged, revogacoes, strict=True):
        assert token.encode() not in cifrado
        assert repo._cripto.decifrar(cifrado, estudante_id=eid, finalidade=f"{tipo}:{alvo_id}").get_secret_value() == token

    def progredir_e_falhar(token):
        revogar(token)
        if token.get_secret_value() == "refresh-escrita":
            raise RuntimeError("provedor interrompido")
        return True

    monkeypatch.setattr(servico.google_auth, "revogar_token", progredir_e_falhar)
    recursos = RecursosExclusao(lambda _: 0)
    with pytest.raises(RuntimeError, match="provedor interrompido"):
        servico.retomar_exclusoes_pendentes(recursos)
    assert pendencias() == staged[1:]

    def concluir(token):
        revogar(token)
        return True

    monkeypatch.setattr(servico.google_auth, "revogar_token", concluir)
    servico.retomar_exclusoes_pendentes(recursos)
    assert not pendencias()
    assert revogacoes == ["refresh-leitura", "refresh-escrita", "refresh-leitura", "refresh-escrita", "refresh-escrita"]


def test_sessao_com_fuso_e_troca_oauth_atomica_e_expirada(pg, jornada):
    cliente, servico = jornada
    sessao = cadastrar(pg, cliente)
    repo = servico.repositorio
    offset_oeste = timezone(timedelta(hours=-4))
    offset_leste = timezone(timedelta(hours=3))
    consulta = "UPDATE app.sessoes SET expira_em = %s WHERE estudante_id = %s"
    valida = (AGORA + timedelta(seconds=1)).astimezone(offset_oeste).isoformat()
    expirada = (AGORA - timedelta(seconds=1)).astimezone(offset_leste).isoformat()
    pg.executar(consulta, (valida, sessao.estudante_id))
    sucesso(cliente, "GET", "/eu", sessao)
    pg.executar(consulta, (expirada, sessao.estudante_id))
    assert_erro(requisicao(cliente, "GET", "/eu", sessao), 401, "SESSAO_INVALIDA")

    def emitir():
        return repo.emitir_troca_google(
            sub=f"sub-{sessao.email}", email=sessao.email, nome="Estudante PG", email_verificado=True,
        ).get_secret_value()

    codigo = emitir()
    antes = pg.contar("app.sessoes", sessao.estudante_id)
    simultaneas = Barrier(2, timeout=5)

    def trocar():
        simultaneas.wait()
        return repo.trocar_codigo_por_sessao(codigo)

    with ThreadPoolExecutor(max_workers=2) as executor:
        trocas = [executor.submit(trocar) for _ in range(2)]
        resultados = [troca.result(timeout=5) for troca in trocas]
    emitida, = [resultado for resultado in resultados if resultado is not None]
    assert emitida.estudante_id == sessao.estudante_id
    assert pg.contar("app.sessoes", sessao.estudante_id) == antes + 1
    assert repo.trocar_codigo_por_sessao(codigo) is None

    codigo_expirado = emitir()
    codigo_hash = sha256(codigo_expirado.encode()).hexdigest()
    pg.executar("UPDATE app.jornada_oauth_trocas SET expira_em = %s WHERE codigo_hash = %s", (AGORA, codigo_hash))
    assert_erro(requisicao(cliente, "POST", "/auth/google/trocar", json={"codigo": codigo_expirado}), 400, "GOOGLE_OAUTH")
    assert pg.linhas("SELECT consumido_em FROM app.jornada_oauth_trocas WHERE codigo_hash = %s", (codigo_hash,)) == [(None,)]
    assert pg.contar("app.sessoes", sessao.estudante_id) == antes + 1


def acao_agenda():
    return AcaoAgenda(acao_id="criar", tipo="create", calendar_id="calendario", event_id="evento", payload={"id": "evento"})


def test_claim_jsonb_append_e_consentimentos_na_ordem_declarada(pg, jornada):
    cliente, servico = jornada
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    repo = servico.repositorio
    eid = sessao.estudante_id
    resposta = confirmar(cliente, sessao, previa(cliente, sessao))
    assert resposta.status_code == 200, resposta.text
    plano = resposta.json()

    vazio = criar_claim(sessao, plano)
    with repo.escrita(eid) as (conn, _):
        repo.inserir_claim(conn, vazio, plano["versao_plano"])
    assert repo.registrar_passo_claim(eid, vazio.claim_id, None, status_anterior="enviado", status="sincronizado",
                                      etag_verificado=True)
    vazio = repo.obter_claim(eid, vazio.claim_id)
    assert vazio.status == "sincronizado" and vazio.etag_verificado and vazio.acoes == vazio.passos == ()

    acao = acao_agenda()
    com_acao = criar_claim(sessao, plano, acoes=(acao,))
    with repo.escrita(eid) as (conn, _):
        repo.inserir_claim(conn, com_acao, plano["versao_plano"])
    for passo in (None, PassoEscrita(acao_id="outra", status="enviado")):
        assert not repo.registrar_passo_claim(eid, com_acao.claim_id, passo, status_anterior="enviado", status="enviado",
                                              etag_verificado=False)
    passos = tuple(PassoEscrita(acao_id=acao.acao_id, status=status) for status in ("enviado", "sincronizado"))
    for passo in passos:
        assert repo.registrar_passo_claim(eid, com_acao.claim_id, passo, status_anterior="enviado", status=passo.status,
                                          etag_verificado=passo.status == "sincronizado")
    assert repo.obter_claim(eid, com_acao.claim_id).passos == passos
    assert pg.linhas("SELECT passos_json FROM app.jornada_claims_escrita WHERE claim_id = %s",
                     (com_acao.claim_id,)) == [([passo.model_dump() for passo in passos],)]

    for ordem, consentido, termo, instante in ((2, True, "v3", AGORA), (0, True, "v1", AGORA + timedelta(days=1)),
                                               (1, False, "v2", AGORA - timedelta(days=1))):
        pg.executar(
            """INSERT INTO app.jornada_consentimentos_llm (estudante_id, ordem, consentido, versao_termo, registrado_em)
               VALUES (%s, %s, %s, %s, %s)""", (eid, ordem, consentido, termo, instante),
        )
    assert [consentimento.versao_termo for consentimento in servico.carregar(eid).consentimentos] == ["v1", "v2", "v3"]
    assert sucesso(cliente, "GET", "/eu", sessao)["consentimento_llm"] is True


def semear_claim_abandonado(cliente, servico, sessao, *, sincronizado=False, status="enviado"):
    resposta = confirmar(cliente, sessao, previa(cliente, sessao))
    assert resposta.status_code == 200, resposta.text
    plano = resposta.json()
    acao = acao_agenda()
    passos = (PassoEscrita(acao_id=acao.acao_id, status="sincronizado"),) if sincronizado else ()
    claim = criar_claim(sessao, plano, claim_id=plano["reivindicacao_escrita"]["claim_id"],
                        acoes=(acao,), passos=passos, status=status)
    repo = servico.repositorio
    with repo.escrita(sessao.estudante_id) as (conn, _):
        repo.inserir_claim(conn, claim, plano["versao_plano"])
    return claim


@pytest.mark.parametrize("sincronizado, status_esperado", [(False, "erro"), (True, "falha_parcial")])
def test_confirmacao_recupera_claim_enviado_abandonado(pg, jornada, calendarpit, sincronizado, status_esperado):
    cliente, servico = jornada
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    calendario = conectar_calendarpit(cliente, sessao)
    abandonado = semear_claim_abandonado(cliente, servico, sessao, sincronizado=sincronizado)
    pg.executar("UPDATE app.jornada_claims_escrita SET atualizado_em = %s WHERE claim_id = %s",
                (AGORA - timedelta(hours=1), abandonado.claim_id))
    lido = sucesso(cliente, "GET", "/planos", sessao, params={"semana": SEMANA})
    assert lido["reivindicacao_escrita"]["status"] == status_esperado
    assert servico.repositorio.obter_claim(sessao.estudante_id, abandonado.claim_id).status == "enviado"

    novo = sincronizar_plano(cliente, sessao)
    assert novo["versao_plano"] == 2
    assert calendarpit.eventos[calendario]
    atual = servico.repositorio.obter_claim(sessao.estudante_id, abandonado.claim_id)
    assert atual.status == status_esperado and atual.passos == abandonado.passos
    assert pg.linhas("SELECT atualizado_em FROM app.jornada_claims_escrita WHERE claim_id = %s",
                     (abandonado.claim_id,)) == [(AGORA,)]
    assert servico.repositorio.obter_claim(sessao.estudante_id, novo["reivindicacao_escrita"]["claim_id"]).status == "sincronizado"


def test_confirmacao_sem_novo_claim_encerra_pendente_sem_avancar_versao_duas_vezes(pg, jornada):
    cliente, servico = jornada
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    pendente = semear_claim_abandonado(cliente, servico, sessao, status="pendente")
    repo = servico.repositorio
    aluno_antigo = servico.carregar(sessao.estudante_id)
    plano = previa(cliente, sessao)
    antes = versao(pg, sessao.estudante_id)
    with repo.trava_agenda(sessao.estudante_id):
        with pytest.raises(EstadoConcorrenteError):
            salvar_estado_pg(repo, aluno_antigo, encerrar_claims_abandonados=True)
        assert repo.obter_claim(sessao.estudante_id, pendente.claim_id).status == "pendente"

        aluno = servico.carregar(sessao.estudante_id)
        claim_invalido = pendente.model_copy(update={"status": "sincronizado"})
        with pytest.raises(ValueError, match="Estado inicial do claim inválido"):
            salvar_estado_pg(repo, aluno, claim=(claim_invalido, 1), encerrar_claims_abandonados=True)
        assert repo.obter_claim(sessao.estudante_id, pendente.claim_id).status == "pendente"
    assert versao(pg, sessao.estudante_id) == antes

    resposta = confirmar(cliente, sessao, plano, sincronizar=True)
    assert resposta.status_code == 200, resposta.text
    assert resposta.json()["reivindicacao_escrita"]["status"] == "erro"
    assert repo.obter_claim(sessao.estudante_id, pendente.claim_id).status == "erro"
    assert pg.contar("app.jornada_claims_escrita", sessao.estudante_id) == 1
    assert versao(pg, sessao.estudante_id) == antes + 1


@pytest.mark.parametrize("passos_antes_da_falha, status_esperado", [(0, "erro"), (1, "falha_parcial")])
def test_erro_apos_persistir_claim_encerra_enviado_imediatamente(
    pg, jornada, calendarpit, monkeypatch, passos_antes_da_falha, status_esperado,
):
    cliente, servico = jornada
    repo = servico.repositorio
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    conectar_calendarpit(cliente, sessao)
    plano = previa(cliente, sessao)
    assert len(plano["proposta"]["blocos"]) > passos_antes_da_falha
    registrar = repo.registrar_passo_claim
    sincronizados = []

    def falhar(estudante_id, claim_id, passo, **kwargs):
        assert repo.obter_claim(estudante_id, claim_id).status == "enviado"
        if len(sincronizados) == passos_antes_da_falha:
            raise ErroAgendaEscrita("Falha após persistir a reivindicação.")
        atualizado = registrar(estudante_id, claim_id, passo, **kwargs)
        if atualizado and passo.status == "sincronizado":
            sincronizados.append(passo)
        return atualizado

    monkeypatch.setattr(repo, "registrar_passo_claim", falhar)
    antes = versao(pg, sessao.estudante_id)
    resposta = confirmar(cliente, sessao, plano, sincronizar=True)
    assert resposta.status_code == 200, resposta.text
    claim = resposta.json()["reivindicacao_escrita"]
    assert claim["status"] == status_esperado
    salvo = repo.obter_claim(sessao.estudante_id, claim["claim_id"])
    assert salvo.status == status_esperado
    assert [passo for passo in salvo.passos if passo.status == "sincronizado"] == sincronizados
    depois = versao(pg, sessao.estudante_id)
    assert depois == antes + 2 + 2 * passos_antes_da_falha
    assert repo.encerrar_claim_ativo(sessao.estudante_id, claim["claim_id"]) is None
    assert versao(pg, sessao.estudante_id) == depois


def test_delete_eu_remove_claim_enviado_sem_lock_de_agenda(pg, jornada):
    cliente, servico = jornada
    sessao = cadastrar(pg, cliente)
    preparar_plano(cliente, sessao)
    claim = semear_claim_abandonado(cliente, servico, sessao)
    assert servico.repositorio.obter_claim(sessao.estudante_id, claim.claim_id).status == "enviado"
    sucesso(cliente, "DELETE", "/eu", sessao, status=204)
    assert pg.contar("app.jornada_claims_escrita", sessao.estudante_id) == 0


@contextmanager
def banco_temporario(pg):
    nome = f"jornada_pg17_{uuid4().hex}"
    banco = sql.Identifier(nome)
    with pg.conectar() as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(banco))
        try:
            yield Banco(make_conninfo(pg.url, dbname=nome))
        finally:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(banco))


def test_migracoes_idempotentes_e_auditoria_sem_tabela_parametros(pg, monkeypatch):
    with banco_temporario(pg) as isolado, isolado.conectar() as conn:
        for _ in range(2):
            for arquivo in sorted((SQL / "app").glob("*.sql")):
                conn.execute(arquivo.read_text(encoding="utf-8"))
        assert conn.execute(
            """SELECT to_regclass('app.material_trechos'), to_regclass('app.estudantes'),
                      to_regclass('app.jornada_claims_escrita')""",
        ).fetchone() == ("app.material_trechos", "app.estudantes", "app.jornada_claims_escrita")
        conn.execute(SQL_AUDITORIA.read_text(encoding="utf-8"))
        assert conn.execute(
            "SELECT to_regclass('auditoria.chamadas_llm'), to_regclass('auditoria.parametros')",
        ).fetchone() == ("auditoria.chamadas_llm", None)
        monkeypatch.setattr(settings, "auditoria_sal", "")
        with conn.transaction():
            assert rastreio.pseudonimo_para_exclusao_pg(conn, "estudante") is None
            assert conn.execute("SELECT 1").fetchone() == (1,)


def test_jornada_e2e_146_com_calendarpit_e_estado_recarregado(pg, jornada, calendarpit):
    cliente, _ = jornada
    sessao = cadastrar(pg, cliente)
    extracao, material = preparar_plano(cliente, sessao)
    calendario = conectar_calendarpit(cliente, sessao)
    plano = sincronizar_plano(cliente, sessao)
    checkin = checkin_sessao(cliente, sessao, plano)

    with TestClient(app) as novo_cliente:
        atual = sucesso(novo_cliente, "GET", "/eu", sessao)
        assert atual["estudante_id"] == sessao.estudante_id and atual["agenda_conectada"]
        assert atual["perfil"]["refeicoes"]["cafe"] == "08:00:00"
        assert "CHECKIN_DIARIO" not in {pendencia["codigo"] for pendencia in atual["pendencias"]}
        exportacao = sucesso(novo_cliente, "GET", "/eu/exportacao", sessao)
        assert exportacao["materiais"] == [material] and exportacao["planos"] == [plano]
        checkins = sucesso(novo_cliente, "GET", "/checkins", sessao, params={"de": SEMANA, "ate": ATE})
        assert checkins["diarios"][0]["data"] == SEMANA and checkins["sessoes"] == [checkin]

    assert [evento["extendedProperties"]["private"]["studybuddyBlocoId"]
            for evento in calendarpit.eventos[calendario].values()] == [
        bloco["bloco_ocorrencia_id"] for bloco in plano["proposta"]["blocos"]
    ]
    assert pg.linhas("SELECT conteudo FROM app.jornada_arquivos WHERE estudante_id = %s AND arquivo_id = %s",
                     (sessao.estudante_id, extracao["extracao_id"])) == [(TEXTO,)]


def test_upgrade_incremental_preserva_contas_sessoes_documentos_e_eventos(pg):
    with banco_temporario(pg) as isolado, isolado.conectar() as conn:
        for arquivo in (
            SQL / "app/001_material_trechos.sql",
            FIXTURES / "002_estudantes_e_contas_r1.sql",
            FIXTURES / "003_eventos_produto_r1.sql",
        ):
            conn.execute(arquivo.read_text(encoding="utf-8"))
        conn.execute(
            """INSERT INTO app.estudantes
                 (estudante_id, nome, cronotipo, sono_inicio, sono_fim, refeicao_almoco, refeicao_jantar, atualizado_em)
               VALUES ('legado', 'Ana', 'matutino', '22:00', '07:00', '12:00', '19:00', '2026-12-01')"""
        )
        conn.execute(
            """INSERT INTO app.contas (estudante_id, email, senha_hash, nome, termo_versao, consentido_em, criado_em)
               VALUES ('legado', 'legado@example.org', 'hash-fixture', 'Ana', 'v1', '2026-12-01', '2026-12-01');
               INSERT INTO app.sessoes VALUES ('hash-sessao-fixture', 'legado', '2099-01-01');
               INSERT INTO app.materiais (estudante_id, id, disciplina, titulo, carga, horas_estimadas, dificuldade)
                   VALUES ('legado', 'material', 'Matemática', 'Álgebra', 'alta', 1, 3);
               INSERT INTO app.historico_estudo (estudante_id, id, material_id, dia, minutos_estudados)
                   VALUES ('legado', 'sessao', 'material', '2026-12-01', 25);
               INSERT INTO app.documentos (estudante_id, documento_id, arquivo)
                   VALUES ('legado', 'doc', 'matrizes.txt');
               INSERT INTO app.documento_materiais VALUES ('legado', 'material', 'doc');
               INSERT INTO app.eventos_produto (estudante_id, nome, criado_em)
                   VALUES ('legado', 'checkin_exibido', '2026-12-01');"""
        )
        arquivos = sorted((SQL / "app").glob("*.sql"))[1:]
        for _ in range(2):
            for arquivo in arquivos:
                conn.execute(arquivo.read_text(encoding="utf-8"))
        # A auditoria chega depois dos grants, como no Makefile e no CI.
        for arquivo in sorted((SQL / "auditoria").glob("*.sql")):
            conn.execute(arquivo.read_text(encoding="utf-8"))

        with psycopg.connect(url_papel_aplicacao(isolado)) as aplicacao, aplicacao.transaction():
            travas_pg.definir_titular(aplicacao, "legado")
            assert aplicacao.execute("SELECT nome, fuso_horario FROM app.estudantes").fetchone() == (
                "Ana", "America/Sao_Paulo",
            )
            assert aplicacao.execute(
                "SELECT senha_hash, termo_versao, atualizado_em, google_sub FROM app.contas",
            ).fetchone() == ("hash-fixture", "v1", "2026-12-01", None)
            assert aplicacao.execute("SELECT token_hash, autenticado_em FROM app.sessoes").fetchone() == (
                "hash-sessao-fixture", None,
            )
            assert aplicacao.execute("SELECT minutos_estudados, planejado_min FROM app.historico_estudo").fetchone() == (
                25, None,
            )
            assert aplicacao.execute("SELECT material_id, documento_id FROM app.documento_materiais").fetchone() == (
                "material", "doc",
            )
            assert aplicacao.execute("SELECT nome FROM app.eventos_produto").fetchone() == ("checkin_exibido",)
            assert aplicacao.execute(
                "SELECT has_table_privilege('auditoria.chamadas_llm', 'INSERT'), "
                "has_sequence_privilege(pg_get_serial_sequence('auditoria.chamadas_llm', 'id'), 'USAGE')"
            ).fetchone() == (True, True)


@pytest.mark.parametrize("chave", ["x" * 31, "á" * 15])
def test_chave_curta_falha_no_postgres_antes_de_abrir_conexao(pg, monkeypatch, chave):
    monkeypatch.setattr(settings, "credenciais_chave", chave)
    with pytest.raises(ValueError, match=r"32 bytes UTF-8.*secrets.token_urlsafe\(32\)"):
        with TestClient(app):
            pytest.fail("A API iniciou com a chave curta")


def test_limite_bytea_imposto_pelo_postgres(pg, jornada):
    cliente, _ = jornada
    sessao = cadastrar(pg, cliente)
    with pg.conectar() as conn, pytest.raises(CheckViolation) as erro:
        conn.execute(
            """INSERT INTO app.jornada_arquivos
                   (estudante_id, arquivo_id, nome, sha256, tamanho_bytes, criado_em, conteudo)
               VALUES (%s, 'grande', 'arquivo.txt', 'hash-fixture', %s, %s, %s)""",
            (sessao.estudante_id, 10485761, AGORA, b"x" * 10485761),
        )
    assert erro.value.diag.constraint_name == "ck_jornada_arquivos_limite_conteudo"


def test_confirmacao_multimodal_em_voo_perde_para_exclusao_da_conta(pg, monkeypatch):
    url = url_papel_aplicacao(pg)
    inicio_embedding, liberar_embedding = Event(), Event()

    class EmbeddingPausado:
        def embed_documents(self, textos):
            inicio_embedding.set()
            assert liberar_embedding.wait(timeout=10)
            return [[0.1] * 1024 for _ in textos]

    vetorial = RepositorioMateriaisPgvector(database_url=url, embedding_function=EmbeddingPausado())
    cache = CachePaginasPendentes()
    monkeypatch.setitem(app.dependency_overrides, dependencias.get_cache_paginas, lambda: cache)
    monkeypatch.setitem(app.dependency_overrides, dependencias.get_repositorio_vetorial, lambda: vetorial)
    with cliente_pg(pg, monkeypatch, url=url) as (cliente, _):
        sessao = cadastrar(pg, cliente)
        cache.guardar(
            sessao.estudante_id, PaginasPendentes("corrida", "arquivo.txt", "", (PaginaPDFExtraida(numero=1, texto="Álgebra"),)),
        )
        cache.guardar("outra-conta", PaginasPendentes("corrida", "arquivo.txt", "", ()))
        dados = {"documento": {"id": "corrida", "estudante_id": sessao.estudante_id, "nome_arquivo": "arquivo.txt",
                               "tipo": "texto", "hash": "hash-fixture"}, "materiais": [], "janelas": []}
        with ThreadPoolExecutor(max_workers=1) as pool:
            confirmacao = pool.submit(cliente.post, "/multimodal/confirmar", json=dados, headers=sessao.headers)
            try:
                assert inicio_embedding.wait(timeout=5), confirmacao.result(timeout=1).text
                exclusao = cliente.request("DELETE", "/conta", json={"senha": SENHA}, headers=sessao.headers)
                assert exclusao.status_code == 200, exclusao.text
                assert cache.ler(sessao.estudante_id, "corrida") is None
                assert cache.ler("outra-conta", "corrida") is not None
            finally:
                liberar_embedding.set()
            resposta = confirmacao.result(timeout=5)
            assert resposta.status_code == 401, resposta.text
        for tabela in ("app.documentos", "app.documento_materiais", "app.material_trechos"):
            assert pg.contar(tabela, sessao.estudante_id) == 0


def test_retomada_descarta_segredos_invalidos_e_vencidos_aplica_orcamento(pg, monkeypatch, caplog):
    repo = RepositorioJornadaPostgres(url_papel_aplicacao(pg))
    agora = datetime.now(UTC)
    titulares = [f"pendente-{uuid4().hex}" for _ in range(4)]
    pg.estudantes.update(titulares)
    tipo = "revogar_google_rw"
    for titular, alvo, criado_em, invalido in (
        (titulares[0], "antigo", agora - timedelta(days=8), False),
        (titulares[1], "invalido", agora - timedelta(days=2), True),
        (titulares[2], "primeiro", agora - timedelta(days=1), False),
        (titulares[3], "segundo", agora, False),
    ):
        segredo = repo._cripto.cifrar(SecretStr(alvo), estudante_id=titular, finalidade=f"{tipo}:{alvo}")
        pg.executar(
            """INSERT INTO app.jornada_exclusoes_pendentes (estudante_id, tipo, alvo_id, segredo_enc, criado_em)
               VALUES (%s, %s, %s, %s, %s)""",
            (titular, tipo, alvo, b"cifra-invalida" if invalido else segredo, criado_em),
        )
    revogados = []
    relogio = [10]

    def revogar(token):
        revogados.append(token.get_secret_value())
        relogio[0] += 2
        return True

    monkeypatch.setattr(exclusao_pg, "monotonic", lambda: relogio[0])
    exclusao_pg.retomar_revogacoes_pg(repo, revogar, max_estudantes=2, max_segundos=10)
    assert revogados == []
    assert [pg.contar("app.jornada_exclusoes_pendentes", titular) for titular in titulares] == [0, 0, 1, 1]
    assert "descartada após sete dias" in caplog.text
    assert "descartada por falha de decifragem" in caplog.text
    exclusao_pg.retomar_revogacoes_pg(repo, revogar, max_estudantes=10, max_segundos=1)
    assert revogados == ["primeiro"]
    assert pg.contar("app.jornada_exclusoes_pendentes", titulares[3]) == 1


def test_lifespan_libera_api_com_revogacao_em_curso(pg, monkeypatch):
    from app import main as app_main

    repo = RepositorioJornadaPostgres(pg.url)
    servico = ServicoJornada(repositorio=repo)
    iniciou, liberar, terminou = Event(), Event(), Event()

    def retomar(_recursos):
        iniciou.set()
        liberar.wait(timeout=5)
        terminou.set()

    monkeypatch.setattr(app_main, "ORCAMENTO_RETOMADA_SEGUNDOS", 0.1)
    monkeypatch.setattr(servico, "retomar_exclusoes_pendentes", retomar)
    monkeypatch.setitem(app.dependency_overrides, dependencias.obter_servico, lambda: servico)
    try:
        with TestClient(app):
            assert iniciou.wait(timeout=1)
            assert not terminou.is_set()
    finally:
        liberar.set()
    assert terminou.wait(timeout=1)
