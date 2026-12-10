"""Rastreamento e auditoria das chamadas de LLM ([0.6]).

Três peças, todas sem efeito no resultado da API (uma falha aqui vira aviso no log, nunca erro na resposta):

1. `request_id`: o middleware de `app/main.py` gera um por requisição (ou aceita o header `X-Request-ID`),
   devolve no header e o deixa num contextvar; toda chamada de LLM e todo log da requisição o carregam.
2. Tabela `auditoria.chamadas_llm` no Postgres (em memória sem `DATABASE_URL`): uma linha por chamada, gravada pelo callback
   `RegistradorChamadas`, que as fábricas de `app/infra/llm.py` plugam em todo modelo. Guarda agente, modelo, hash e
   texto do prompt, resposta bruta, se o JSON validou, latência, tokens e o estudante pseudonimizado.
   LGPD: e-mail, telefone, CPF e tokens são mascarados antes de gravar; o `estudante_id` vira um HMAC com sal;
   linhas mais velhas que `AUDITORIA_RETENCAO_DIAS` (padrão 90) são apagadas.
3. MLflow do Databricks: em `app/infra/observabilidade.py`, com a mesma máscara de dados sensíveis.

O armazenamento (Postgres ou memória) fica em `app/infra/auditoria.py`; aqui se monta a linha e se mascara.
"""

from __future__ import annotations

import contextvars
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from jsonschema.validators import validator_for
from langchain_core.callbacks import BaseCallbackHandler

from app.core.config import settings
from app.infra import auditoria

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
_SAL_GUARDADO: tuple[str, bytes] | None = None  # (database_url, sal) lido de auditoria.parametros
_CHAVE_SAL = "sal_pseudonimo"


def _sal_efemero() -> bytes:
    global _SAL_EFEMERO
    if _SAL_EFEMERO is None:
        _SAL_EFEMERO = secrets.token_hex(32).encode()
    return _SAL_EFEMERO


def _sal() -> bytes:
    """Sal do pseudônimo: AUDITORIA_SAL do .env; senão o guardado em `auditoria.parametros` (o mesmo em todas
    as réplicas); sem banco, um temporário do processo."""
    global _SAL_GUARDADO
    if settings.auditoria_sal:
        return settings.auditoria_sal.encode()
    url = settings.database_url.strip()
    if not url:
        return _sal_efemero()
    if _SAL_GUARDADO is None or _SAL_GUARDADO[0] != url:
        try:
            _SAL_GUARDADO = (url, auditoria.armazem().sal(_CHAVE_SAL, secrets.token_hex(32)).encode())
        except Exception as erro:
            # Sem banco não há auditoria a gravar; o sal temporário só evita derrubar quem pede o pseudônimo
            logger.warning("sal da auditoria indisponível no Postgres (%s); usando um temporário", type(erro).__name__)
            return _sal_efemero()
    return _SAL_GUARDADO[1]


def pseudonimo(estudante_id: str | None) -> str | None:
    """HMAC-SHA256 com sal: o mesmo estudante tem sempre o mesmo pseudônimo, sem dar para voltar ao id."""
    if not estudante_id:
        return None
    return hmac.new(_sal(), estudante_id.encode(), hashlib.sha256).hexdigest()[:16]



def pseudonimo_para_exclusao_pg(conn, estudante_id: str) -> str | None:
    """Usa o mesmo sal persistente da gravação, dentro da transação de exclusão."""
    sal = auditoria.sal_para_exclusao_pg(conn, _CHAVE_SAL, configurado=settings.auditoria_sal)
    return hmac.new(sal, estudante_id.encode(), hashlib.sha256).hexdigest()[:16] if sal else None


def novo_request_id() -> str:
    return uuid.uuid4().hex[:16]


# ---------------------------------------------------------------- gravação
_expurgado: set[str] = set()  # retenção aplicada uma vez por processo e banco


def _limite_retencao() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=settings.auditoria_retencao_dias)).isoformat()


def expurgar() -> int:
    """Apaga as chamadas mais velhas que a retenção. Roda também na primeira gravação do processo."""
    return auditoria.armazem().expurgar_antes_de(_limite_retencao())


def expurgar_estudante(estudante_id: str) -> int:
    """Apaga as chamadas de LLM de um estudante (pelo pseudônimo), na exclusão da conta ([8.3])."""
    return auditoria.armazem().expurgar_estudante(pseudonimo(estudante_id))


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
        armazem = auditoria.armazem()
        chave = settings.database_url.strip()
        if chave not in _expurgado:
            armazem.expurgar_antes_de(_limite_retencao())
            _expurgado.add(chave)
        if isinstance(armazem, auditoria.AuditoriaPg) and conta_autenticada.get():
            armazem.gravar(linha, titular=estudante.get())
        else:
            armazem.gravar(linha)
    except Exception as exc:  # auditoria nunca derruba a resposta
        logger.warning("não consegui gravar a chamada de LLM em auditoria.chamadas_llm: %s", exc)


# ---------------------------------------------------------------- callback do LangChain
def _texto_mensagens(messages: list[list[Any]]) -> str:
    return "\n".join(f"{getattr(m, 'type', 'msg')}: {getattr(m, 'content', m)}" for lote in messages for m in lote)


class RegistradorChamadas(BaseCallbackHandler):
    """Plugado em cada modelo pelas fábricas de `app/infra/llm.py`: registra início, fim e erro de cada chamada."""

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
