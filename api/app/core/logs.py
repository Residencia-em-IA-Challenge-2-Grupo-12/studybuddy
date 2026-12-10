"""Configuração central dos logs em JSON ([11.1]).

Toda linha sai num JSON só, com `request_id` e o estudante pseudonimizado da requisição em curso. A mensagem e os
campos extras passam pela mesma máscara da auditoria (e-mail, CPF, telefone, tokens), então nenhum dado pessoal
vai para o log por descuido. O nível vem de `LOG_LEVEL`.
"""

from __future__ import annotations

import contextvars
import json
import logging
from datetime import datetime, timezone

from app.core import rastreio

# Pseudônimo do estudante da requisição, calculado uma vez no middleware (o cálculo pode consultar o banco e
# não deve rodar a cada linha de log)
estudante_pseudonimo: contextvars.ContextVar[str | None] = contextvars.ContextVar("estudante_pseudonimo", default=None)

# Atributos que todo LogRecord tem; o que sobra veio de `extra=` e entra no JSON
_PADRAO = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}
# Campos que nunca vão para o log, mesmo se alguém passar em `extra=`
_PROIBIDOS = {"senha", "password", "token", "email", "e_mail", "nome", "authorization"}


def _limpo(valor):
    if isinstance(valor, str):
        return rastreio.mascarar(valor)
    if isinstance(valor, dict):
        return {k: ("[removido]" if k.lower() in _PROIBIDOS else _limpo(v)) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_limpo(v) for v in valor]
    if valor is None or isinstance(valor, (bool, int, float)):
        return valor
    return rastreio.mascarar(str(valor))


class FormatoJson(logging.Formatter):
    """Uma linha JSON por registro: momento, nível, logger, mensagem, request_id, estudante e os extras."""

    def format(self, record: logging.LogRecord) -> str:
        linha = {
            "momento": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "nivel": record.levelname,
            "logger": record.name,
            "mensagem": rastreio.mascarar(record.getMessage()),
            "request_id": rastreio.request_id.get(),
            "estudante": estudante_pseudonimo.get(),
        }
        for chave, valor in vars(record).items():
            if chave in _PADRAO or chave in linha:
                continue
            linha[chave] = "[removido]" if chave.lower() in _PROIBIDOS else _limpo(valor)
        if record.exc_info:
            # O stack trace fica no log do servidor (mascarado), nunca na resposta ao usuário
            linha["excecao"] = rastreio.mascarar(self.formatException(record.exc_info))
        return json.dumps(linha, ensure_ascii=False, default=str)


_HANDLER_NOME = "studybuddy-json"


def configurar(nivel: str = "INFO") -> None:
    """Liga o formato JSON no logger `studybuddy` (todos os módulos da API usam `studybuddy.*`). Idempotente."""
    raiz = logging.getLogger("studybuddy")
    raiz.setLevel(nivel.upper())
    if not any(getattr(h, "name", None) == _HANDLER_NOME for h in raiz.handlers):
        handler = logging.StreamHandler()
        handler.name = _HANDLER_NOME
        handler.setFormatter(FormatoJson())
        raiz.addHandler(handler)
