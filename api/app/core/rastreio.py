"""Rastreamento e auditoria das chamadas de LLM ([0.6]).

Três peças, todas sem efeito no resultado da API (uma falha aqui vira aviso no log, nunca erro na resposta):

1. `request_id`: o middleware de `app/main.py` gera um por requisição (ou aceita o header `X-Request-ID`),
   devolve no header e o deixa num contextvar; toda chamada de LLM e todo log da requisição o carregam.
2. Tabela `auditoria.chamadas_llm` no Postgres (SQLite só nos testes): uma linha por chamada, gravada pelo callback
   `RegistradorChamadas`, que as fábricas de `rag/llm.py` plugam em todo modelo. Guarda agente, modelo, hash e
   texto do prompt, resposta bruta, se o JSON validou, latência, tokens e o estudante pseudonimizado.
   LGPD: e-mail, telefone, CPF e tokens são mascarados antes de gravar; o `estudante_id` vira um HMAC com sal;
   linhas mais velhas que `AUDITORIA_RETENCAO_DIAS` (padrão 90) são apagadas.
3. MLflow do Databricks: com `MLFLOW_TRACKING_URI=databricks`, o autolog do LangChain manda os traces para o
   experimento `MLFLOW_EXPERIMENTO` do workspace, com a mesma máscara de dados sensíveis e o `request_id`
   em cada span. Precisa do pacote `mlflow-tracing`; sem a variável, nada é enviado.
"""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from jsonschema.validators import validator_for
from langchain_core.callbacks import BaseCallbackHandler

from app.core.config import settings

logger = logging.getLogger("studybuddy.llm")

request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
estudante: contextvars.ContextVar[str | None] = contextvars.ContextVar("estudante", default=None)
conta_autenticada: contextvars.ContextVar[bool] = contextvars.ContextVar("conta_autenticada", default=False)

LIMITE_TEXTO = 20_000

# ---------------------------------------------------------------- dados sensíveis
_SENSIVEIS = [
    ("email", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("token", re.compile(r"\b(?:dapi[0-9a-f]{20,}|sk-[\w-]{16,}|gh[pousr]_\w{20,}|ya29\.[\w.-]{20,}|AIza[\w-]{30,})\b")),
    ("token", re.compile(r"(?i)\b(bearer|token|senha|password|api[_-]?key)\b\s*[:=]?\s*\S{6,}")),
    ("cpf", re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")),
    ("telefone", re.compile(r"(?<!\d)(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}(?!\d)")),
]


def mascarar(texto: str | None) -> str:
    """Troca dados pessoais e segredos por `[email]`, `[telefone]`, `[cpf]` e `[token]`."""
    if not texto:
        return ""
    for rotulo, padrao in _SENSIVEIS:
        texto = padrao.sub(f"[{rotulo}]", texto)
    return texto


_SAL_EFEMERO: bytes | None = None
_SAL_PG: tuple[str, bytes] | None = None  # (database_url, sal) lido de auditoria.parametros
_CHAVE_SAL = "sal_pseudonimo"


def _sal_efemero() -> bytes:
    global _SAL_EFEMERO
    if _SAL_EFEMERO is None:
        _SAL_EFEMERO = secrets.token_hex(32).encode()
    return _SAL_EFEMERO


def _sal_do_postgres() -> bytes:
    """Lê o sal de `auditoria.parametros`, criando-o na primeira vez (o mesmo para todas as réplicas da API)."""
    conn = _conectar_pg()
    try:
        with conn.transaction():
            conn.execute(
                "INSERT INTO auditoria.parametros (chave, valor) VALUES (%s, %s) ON CONFLICT (chave) DO NOTHING",
                (_CHAVE_SAL, secrets.token_hex(32)),
            )
            linha = conn.execute("SELECT valor FROM auditoria.parametros WHERE chave = %s", (_CHAVE_SAL,)).fetchone()
        return str(linha[0]).encode()
    finally:
        conn.close()


def _sal() -> bytes:
    """Sal do pseudônimo: AUDITORIA_SAL do .env; senão o guardado no Postgres; em memória só nos testes (SQLite)."""
    global _SAL_PG
    if settings.auditoria_sal:
        return settings.auditoria_sal.encode()
    if not _usar_pg():
        return _sal_efemero()
    url = settings.database_url.strip()
    if _SAL_PG is None or _SAL_PG[0] != url:
        try:
            _SAL_PG = (url, _sal_do_postgres())
        except Exception as erro:
            # Sem banco não há auditoria a gravar; o sal temporário só evita derrubar quem pede o pseudônimo
            logger.warning("sal da auditoria indisponível no Postgres (%s); usando um temporário", type(erro).__name__)
            return _sal_efemero()
    return _SAL_PG[1]


def pseudonimo(estudante_id: str | None) -> str | None:
    """HMAC-SHA256 com sal: o mesmo estudante tem sempre o mesmo pseudônimo, sem dar para voltar ao id."""
    if not estudante_id:
        return None
    return hmac.new(_sal(), estudante_id.encode(), hashlib.sha256).hexdigest()[:16]



def pseudonimo_para_exclusao_pg(conn, estudante_id: str) -> str | None:
    """Usa o mesmo sal persistente da gravação, dentro da transação de exclusão."""
    from psycopg.rows import tuple_row

    with conn.cursor(row_factory=tuple_row) as cur:
        existe = cur.execute("SELECT to_regclass('auditoria.chamadas_llm') IS NOT NULL").fetchone()[0]
        if not existe:
            return None
        if settings.auditoria_sal:
            sal = settings.auditoria_sal.encode()
        else:
            if not cur.execute("SELECT to_regclass('auditoria.parametros') IS NOT NULL").fetchone()[0]:
                return None
            linha = cur.execute(
                "SELECT valor FROM auditoria.parametros WHERE chave = %s", (_CHAVE_SAL,),
            ).fetchone()
            if linha is None:
                return None
            sal = linha[0].encode()
    return hmac.new(sal, estudante_id.encode(), hashlib.sha256).hexdigest()[:16]


def novo_request_id() -> str:
    return uuid.uuid4().hex[:16]


# ---------------------------------------------------------------- tabela chamada_llm
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS chamada_llm (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    momento TEXT NOT NULL,
    request_id TEXT,
    agente TEXT NOT NULL,
    modelo TEXT,
    prompt_hash TEXT NOT NULL,
    prompt TEXT,
    resposta_bruta TEXT,
    json_valido INTEGER,
    latencia_s REAL,
    tokens_entrada INTEGER,
    tokens_saida INTEGER,
    estudante_id TEXT,
    erro TEXT
);
CREATE INDEX IF NOT EXISTS chamada_llm_momento ON chamada_llm (momento);
CREATE INDEX IF NOT EXISTS chamada_llm_request ON chamada_llm (request_id);
"""
_ESQUEMA_PG = """
CREATE SCHEMA IF NOT EXISTS auditoria;
CREATE TABLE IF NOT EXISTS auditoria.chamadas_llm (
    id             BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    momento        TEXT NOT NULL,
    request_id     TEXT,
    agente         TEXT NOT NULL,
    modelo         TEXT,
    prompt_hash    TEXT NOT NULL,
    prompt         TEXT,
    resposta_bruta TEXT,
    json_valido    INTEGER,
    latencia_s     DOUBLE PRECISION,
    tokens_entrada INTEGER,
    tokens_saida   INTEGER,
    estudante_id   TEXT,
    erro           TEXT
);
CREATE INDEX IF NOT EXISTS ix_auditoria_chamadas_llm_momento ON auditoria.chamadas_llm (momento);
CREATE INDEX IF NOT EXISTS ix_auditoria_chamadas_llm_request ON auditoria.chamadas_llm (request_id);
CREATE INDEX IF NOT EXISTS ix_auditoria_chamadas_llm_estudante ON auditoria.chamadas_llm (estudante_id);
CREATE TABLE IF NOT EXISTS auditoria.parametros (
    chave     TEXT PRIMARY KEY,
    valor     TEXT NOT NULL,
    criado_em TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""
_trava = threading.Lock()
_preparado: set[str] = set()
_preparado_pg: set[str] = set()


def _usar_pg() -> bool:
    return bool(settings.database_url.strip())


def _conectar_pg():
    import psycopg

    url = settings.database_url.strip()
    conn = psycopg.connect(url, autocommit=False)
    try:
        if url not in _preparado_pg:
            with conn.transaction():
                existe = conn.execute("SELECT to_regclass('auditoria.parametros') IS NOT NULL").fetchone()[0]
                if not existe:
                    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('studybuddy:esquema-auditoria', 0))")
                    if not conn.execute("SELECT to_regclass('auditoria.parametros') IS NOT NULL").fetchone()[0]:
                        conn.execute(_ESQUEMA_PG)
                limite = (datetime.now(timezone.utc) - timedelta(days=settings.auditoria_retencao_dias)).isoformat()
                conn.execute("DELETE FROM auditoria.chamadas_llm WHERE momento < %s", (limite,))
            _preparado_pg.add(url)
    except BaseException:
        conn.close()
        raise
    return conn


def _conectar() -> sqlite3.Connection:
    """Abre o armazenamento SQLite de escrita usado nos testes."""
    caminho = Path(settings.auditoria_db)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(caminho, timeout=5)
    if str(caminho) not in _preparado:
        conn.executescript(_ESQUEMA)
        expurgar(conn)
        _preparado.add(str(caminho))
    return conn


def expurgar(conn: Any | None = None) -> int:
    """Apaga as chamadas mais velhas que a retenção. Roda ao abrir o banco pela primeira vez no processo."""
    limite = (datetime.now(timezone.utc) - timedelta(days=settings.auditoria_retencao_dias)).isoformat()
    if conn is None and _usar_pg():
        pg_conn = _conectar_pg()
        try:
            with pg_conn.transaction():
                apagadas = pg_conn.execute(
                    "DELETE FROM auditoria.chamadas_llm WHERE momento < %s", (limite,)
                ).rowcount
            return int(apagadas or 0)
        finally:
            pg_conn.close()
    propria = conn is None
    conn = conn or _conectar()
    try:
        apagadas = conn.execute("DELETE FROM chamada_llm WHERE momento < ?", (limite,)).rowcount
        conn.commit()
        return apagadas
    finally:
        if propria:
            conn.close()


def expurgar_estudante(estudante_id: str) -> int:
    """Apaga as chamadas de LLM de um estudante (pelo pseudônimo), na exclusão da conta ([8.3])."""
    if _usar_pg():
        pg_conn = _conectar_pg()
        try:
            with pg_conn.transaction():
                pseudo = pseudonimo_para_exclusao_pg(pg_conn, estudante_id)
                if pseudo is None:
                    return 0
                return int(
                    pg_conn.execute(
                        "DELETE FROM auditoria.chamadas_llm WHERE estudante_id = %s", (pseudo,)
                    ).rowcount or 0
                )
        finally:
            pg_conn.close()
    caminho = Path(settings.auditoria_db)
    with _trava:
        try:
            caminho.stat()
        except FileNotFoundError:
            return 0
        conn = sqlite3.connect(f"{caminho.resolve().as_uri()}?mode=rw", uri=True, timeout=5)
        try:
            with conn:
                if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'chamada_llm'").fetchone():
                    return 0
                return conn.execute(
                    "DELETE FROM chamada_llm WHERE estudante_id = ?", (pseudonimo(estudante_id),),
                ).rowcount
        finally:
            conn.close()


def registrar(*, agente: str, modelo: str | None, prompt: str, resposta: str | None, json_valido: bool | None,
              latencia_s: float | None, tokens_entrada: int | None = None, tokens_saida: int | None = None,
              erro: str | None = None) -> None:
    """Grava uma chamada e escreve um log em JSON (sem o texto). Nunca levanta exceção."""
    rid = request_id.get()
    linha = {
        "momento": datetime.now(timezone.utc).isoformat(), "request_id": rid, "agente": agente, "modelo": modelo,
        "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()[:16],
        "prompt": mascarar(prompt)[:LIMITE_TEXTO], "resposta_bruta": mascarar(resposta)[:LIMITE_TEXTO],
        "json_valido": None if json_valido is None else int(json_valido),
        "latencia_s": None if latencia_s is None else round(latencia_s, 3),
        "tokens_entrada": tokens_entrada, "tokens_saida": tokens_saida,
        "estudante_id": pseudonimo(estudante.get()), "erro": mascarar(erro)[:500] if erro else None,
    }
    logger.info(json.dumps({k: linha[k] for k in ("request_id", "agente", "modelo", "prompt_hash", "json_valido",
                                                  "latencia_s", "tokens_entrada", "tokens_saida", "erro")},
                           ensure_ascii=False))
    if not settings.auditoria_ativa:
        return
    try:
        with _trava:
            if _usar_pg():
                pg_conn = _conectar_pg()
                try:
                    cols = ", ".join(linha)
                    placeholders = ", ".join(["%s"] * len(linha))
                    with pg_conn.transaction():
                        if conta_autenticada.get() and pg_conn.execute(
                            "SELECT estudante_id FROM app.contas WHERE estudante_id = %s FOR UPDATE", (estudante.get(),),
                        ).fetchone() is None:
                            return
                        pg_conn.execute(
                            f"INSERT INTO auditoria.chamadas_llm ({cols}) VALUES ({placeholders})",
                            tuple(linha.values()),
                        )
                finally:
                    pg_conn.close()
            else:
                conn = _conectar()
                try:
                    conn.execute(f"INSERT INTO chamada_llm ({', '.join(linha)}) VALUES ({', '.join('?' * len(linha))})",
                                 tuple(linha.values()))
                    conn.commit()
                finally:
                    conn.close()
    except Exception as exc:  # auditoria nunca derruba a resposta
        destino = "auditoria.chamadas_llm" if _usar_pg() else settings.auditoria_db
        logger.warning("não consegui gravar a chamada de LLM em %s: %s", destino, exc)


# ---------------------------------------------------------------- callback do LangChain
def _texto_mensagens(messages: list[list[Any]]) -> str:
    return "\n".join(f"{getattr(m, 'type', 'msg')}: {getattr(m, 'content', m)}" for lote in messages for m in lote)


class RegistradorChamadas(BaseCallbackHandler):
    """Plugado em cada modelo pelas fábricas de `rag/llm.py`: registra início, fim e erro de cada chamada."""

    def __init__(self, agente: str) -> None:
        self.agente = agente
        self._abertas: dict[Any, tuple[float, str, str | None, bool, dict | None]] = {}

    def _abrir(self, run_id, prompt: str, invocation_params: dict | None, metadata: dict | None) -> None:
        params = invocation_params or {}
        modelo = params.get("model") or (metadata or {}).get("ls_model_name")
        formato, response_format = params.get("format"), params.get("response_format")
        esquema = formato if isinstance(formato, dict) else None
        if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
            esquema = response_format.get("json_schema", {}).get("schema")
        self._abertas[run_id] = (time.perf_counter(), prompt, modelo, bool(formato or response_format), esquema)

    def on_chat_model_start(self, serialized, messages, *, run_id, invocation_params=None, metadata=None, **kw):
        self._abrir(run_id, _texto_mensagens(messages), invocation_params, metadata)

    def on_llm_start(self, serialized, prompts, *, run_id, invocation_params=None, metadata=None, **kw):
        self._abrir(run_id, "\n".join(prompts), invocation_params, metadata)

    def on_llm_end(self, response, *, run_id, **kw):
        inicio, prompt, modelo, com_formato, esquema = self._abertas.pop(run_id, (None, "", None, False, None))
        geracao = response.generations[0][0] if response.generations and response.generations[0] else None
        mensagem = getattr(geracao, "message", None)
        texto = getattr(mensagem, "content", None) or (geracao.text if geracao else "")
        uso = getattr(mensagem, "usage_metadata", None) or {}
        json_valido, erro = None, None
        if com_formato:
            try:
                dados = json.loads(texto)
                json_valido = True
                if esquema and not validator_for(esquema)(esquema).is_valid(dados):
                    erro = "resposta_fora_do_esquema"
            except (TypeError, ValueError):
                json_valido = False
                erro = "json_malformado"
        registrar(agente=self.agente, modelo=modelo, prompt=prompt, resposta=str(texto), json_valido=json_valido,
                  latencia_s=None if inicio is None else time.perf_counter() - inicio,
                  tokens_entrada=uso.get("input_tokens"), tokens_saida=uso.get("output_tokens"), erro=erro)

    def on_llm_error(self, error, *, run_id, **kw):
        inicio, prompt, modelo, _, _ = self._abertas.pop(run_id, (None, "", None, False, None))
        registrar(agente=self.agente, modelo=modelo, prompt=prompt, resposta=None, json_valido=None,
                  latencia_s=None if inicio is None else time.perf_counter() - inicio, erro=repr(error))


def rastreado(agente: str):
    """Decorador das fábricas de modelo: pluga o `RegistradorChamadas` no modelo devolvido."""
    def decorar(fabrica):
        def construir(*args, **kwargs):
            modelo = fabrica(*args, **kwargs)
            try:
                modelo.callbacks = [*(modelo.callbacks or []), RegistradorChamadas(agente)]
            except Exception as exc:  # um modelo sem callbacks segue funcionando, só sem auditoria
                logger.warning("não consegui plugar a auditoria no modelo %s: %s", agente, exc)
            return modelo
        construir.__name__, construir.__doc__, construir.__wrapped__ = fabrica.__name__, fabrica.__doc__, fabrica
        return construir
    return decorar


# ---------------------------------------------------------------- MLflow do Databricks
def _mascarar_valor(valor: Any) -> Any:
    if isinstance(valor, str):
        return mascarar(valor)
    if isinstance(valor, dict):
        return {k: _mascarar_valor(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_mascarar_valor(v) for v in valor]
    if hasattr(valor, "content") and isinstance(getattr(valor, "content"), str):  # mensagens do LangChain
        return f"{getattr(valor, 'type', 'msg')}: {mascarar(valor.content)}"
    return valor


def mascarar_span(span) -> None:
    """Processador de spans do MLflow: aplica a mesma máscara da tabela e anota o `request_id` da requisição.

    Sem ele, o prompt iria para o Databricks com e-mail, CPF ou telefone que o estudante digitou.
    """
    try:
        if span.inputs is not None:
            span.set_inputs(_mascarar_valor(span.inputs))
        if span.outputs is not None:
            span.set_outputs(_mascarar_valor(span.outputs))
        if request_id.get():
            span.set_attribute("studybuddy.request_id", request_id.get())
    except Exception as exc:
        logger.warning("não consegui mascarar o span do MLflow: %s", exc)


def iniciar_mlflow() -> bool:
    """Liga o autolog do LangChain no MLflow quando `MLFLOW_TRACKING_URI` está definido. Devolve se ligou."""
    if not settings.mlflow_tracking_uri:
        return False
    try:
        import mlflow

        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
        mlflow.set_experiment(settings.mlflow_experimento)
        mlflow.tracing.configure(span_processors=[mascarar_span])
        mlflow.langchain.autolog()
        logger.info("traces do LangChain indo para o MLflow (%s, experimento %s)",
                    settings.mlflow_tracking_uri, settings.mlflow_experimento)
        return True
    except Exception as exc:
        logger.warning("MLflow não ligado (%s): a API segue sem traces", exc)
        return False
