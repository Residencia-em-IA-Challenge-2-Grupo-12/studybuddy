"""Rastreamento e auditoria das chamadas de LLM ([0.6]). Sem Ollama: o modelo é um chat falso do LangChain."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from app.core import rastreio
from app.core.config import settings
from app.main import app

# Token falso montado em tempo de execução: um literal no formato do Databricks dispara o secret scanning
TOKEN_FALSO = "dapi" + "0123456789abcdef" * 2
SENSIVEL = ("Sou a ana.souza@gmail.com, CPF 123.456.789-09, tel (11) 98765-4321, "
            f"token {TOKEN_FALSO}, Bearer abcdefghijklmnop")


def _linhas() -> list[dict]:
    conn = sqlite3.connect(settings.auditoria_db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM chamada_llm ORDER BY id")]
    finally:
        conn.close()


def _modelo(respostas, agente="analysis"):
    return rastreio.rastreado(agente)(lambda: FakeListChatModel(responses=respostas))()


def test_mascara_email_cpf_telefone_e_tokens():
    texto = rastreio.mascarar(SENSIVEL)
    for vazado in ("ana.souza", "123.456.789", "98765", "dapi0123", "abcdefghijklmnop"):
        assert vazado not in texto
    assert "[email]" in texto and "[cpf]" in texto and "[telefone]" in texto and "[token]" in texto


def test_texto_de_estudo_sem_dado_pessoal_fica_intacto():
    texto = "Revisar cálculo das 08:00 às 09:30, 25 min de foco e 5 de pausa, prova em 12/12."
    assert rastreio.mascarar(texto) == texto


def test_chamada_do_modelo_vira_linha_sem_dado_sensivel(caplog):
    caplog.set_level("INFO", logger="studybuddy.llm")
    tokens = rastreio.request_id.set("req-1"), rastreio.estudante.set("estudante-42")
    try:
        assert _modelo([f'{{"ok": true, "eco": "{SENSIVEL}"}}']).invoke(SENSIVEL).content
    finally:
        rastreio.request_id.reset(tokens[0])
        rastreio.estudante.reset(tokens[1])
    [linha] = _linhas()
    assert linha["agente"] == "analysis" and linha["request_id"] == "req-1" and linha["latencia_s"] >= 0
    assert len(linha["prompt_hash"]) == 16
    assert linha["estudante_id"] == rastreio.pseudonimo("estudante-42") != "estudante-42"
    guardado = " ".join(str(v) for v in linha.values()) + caplog.text
    for vazado in ("ana.souza", "123.456.789", "98765-4321", "dapi0123", "abcdefghijklmnop", "estudante-42"):
        assert vazado not in guardado


def test_json_valido_so_e_medido_quando_o_modelo_pede_formato():
    _modelo(["texto livre"]).invoke("oi")
    assert _linhas()[-1]["json_valido"] is None
    handler = rastreio.RegistradorChamadas("guardrails")
    for bruto, esperado in (('{"permitido": true}', 1), ("não é json", 0)):
        rid = uuid4()
        handler.on_chat_model_start({}, [[HumanMessage("x")]], run_id=rid,
                                    invocation_params={"model": "m", "format": "json"})
        handler.on_llm_end(LLMResult(generations=[[ChatGeneration(message=AIMessage(bruto))]]), run_id=rid)
        linha = _linhas()[-1]
        assert linha["json_valido"] == esperado and linha["modelo"] == "m"


def test_erro_do_modelo_tambem_e_registrado():
    h, rid = rastreio.RegistradorChamadas("communication"), uuid4()
    h.on_llm_start({}, ["prompt"], run_id=rid, invocation_params={"model": "qwen3:8b"})
    h.on_llm_error(TimeoutError("Ollama demorou"), run_id=rid)
    linha = _linhas()[-1]
    assert linha["erro"].startswith("TimeoutError") and linha["resposta_bruta"] == ""


def test_expurgo_apaga_o_que_passou_da_retencao(monkeypatch):
    rastreio.registrar(agente="a", modelo="m", prompt="p", resposta="r", json_valido=None, latencia_s=0.1)
    velho = (datetime.now(timezone.utc) - timedelta(days=settings.auditoria_retencao_dias + 1)).isoformat()
    conn = sqlite3.connect(settings.auditoria_db)
    conn.execute("UPDATE chamada_llm SET momento = ?", (velho,))
    conn.commit()
    conn.close()
    assert rastreio.expurgar() == 1 and _linhas() == []


def test_falha_ao_gravar_nao_derruba_a_chamada(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "auditoria_db", tmp_path / "nao_existe" / "auditoria.db")
    assert _modelo(["ok"]).invoke("oi").content == "ok"


def test_auditoria_desligada_nao_grava(monkeypatch):
    monkeypatch.setattr(settings, "auditoria_ativa", False)
    _modelo(["ok"]).invoke("oi")
    assert not settings.auditoria_db.exists()


def test_request_id_volta_no_header_e_aceita_o_do_cliente():
    cliente = TestClient(app)
    gerado = cliente.get("/health").headers["X-Request-ID"]
    assert len(gerado) == 16
    assert cliente.get("/health", headers={"X-Request-ID": "meu-id"}).headers["X-Request-ID"] == "meu-id"


def test_sem_tracking_uri_o_mlflow_nao_e_ligado():
    assert rastreio.iniciar_mlflow() is False


def test_fabricas_de_llm_plugam_o_registrador():
    from app.modules.rag import llm

    modelo = llm.triagem()
    assert any(isinstance(c, rastreio.RegistradorChamadas) and c.agente == "triagem" for c in modelo.callbacks)


class _SpanFalso:
    def __init__(self, inputs, outputs):
        self.inputs, self.outputs, self.atributos = inputs, outputs, {}

    def set_inputs(self, v):
        self.inputs = v

    def set_outputs(self, v):
        self.outputs = v

    def set_attribute(self, k, v):
        self.atributos[k] = v


def test_span_do_mlflow_sai_mascarado_e_com_request_id():
    span = _SpanFalso({"messages": [[HumanMessage(SENSIVEL)]]}, {"texto": "ok, ana.souza@gmail.com"})
    token = rastreio.request_id.set("req-9")
    try:
        rastreio.mascarar_span(span)
    finally:
        rastreio.request_id.reset(token)
    assert "ana.souza" not in str(span.inputs) + str(span.outputs) and "[cpf]" in str(span.inputs)
    assert span.atributos == {"studybuddy.request_id": "req-9"}


class _ParametrosPgFalso:
    """Simula `auditoria.parametros` (INSERT ... ON CONFLICT DO NOTHING + SELECT) num dicionário compartilhado."""

    def __init__(self, tabela: dict[str, str]):
        self.tabela = tabela
        self.fechada = False

    @contextmanager
    def transaction(self):
        yield

    def execute(self, sql: str, params=()):
        resultado = SimpleNamespace(fetchone=lambda: None)
        if sql.startswith("INSERT INTO auditoria.parametros"):
            self.tabela.setdefault(params[0], params[1])
        elif sql.startswith("SELECT valor FROM auditoria.parametros"):
            valor = self.tabela.get(params[0])
            resultado = SimpleNamespace(fetchone=lambda: (valor,) if valor is not None else None)
        return resultado

    def close(self):
        self.fechada = True


def test_sal_sem_env_fica_no_postgres_e_o_pseudonimo_sobrevive_a_reinicio(monkeypatch):
    tabela: dict[str, str] = {}
    monkeypatch.setattr(settings, "auditoria_sal", "")
    monkeypatch.setattr(settings, "database_url", "postgresql://fake/studybuddy")
    monkeypatch.setattr(rastreio, "_conectar_pg", lambda: _ParametrosPgFalso(tabela))
    monkeypatch.setattr(rastreio, "_SAL_PG", None)
    monkeypatch.setattr(rastreio, "_SAL_EFEMERO", None)

    antes = rastreio.pseudonimo("est-1")
    # "Reinício": some o cache em memória, fica só o que está no banco
    monkeypatch.setattr(rastreio, "_SAL_PG", None)
    monkeypatch.setattr(rastreio, "_SAL_EFEMERO", None)
    depois = rastreio.pseudonimo("est-1")

    assert antes == depois
    assert list(tabela) == ["sal_pseudonimo"]


def test_sal_com_postgres_fora_do_ar_nao_derruba_o_pseudonimo(monkeypatch):
    def _falhar():
        raise OSError("sem banco")

    monkeypatch.setattr(settings, "auditoria_sal", "")
    monkeypatch.setattr(settings, "database_url", "postgresql://fake/studybuddy")
    monkeypatch.setattr(rastreio, "_conectar_pg", _falhar)
    monkeypatch.setattr(rastreio, "_SAL_PG", None)

    assert rastreio.pseudonimo("est-1")
    assert rastreio._SAL_PG is None  # tenta o banco de novo na próxima chamada
