"""`state` assinado do OAuth da agenda ([18.4], RNF09): liga o callback do Google ao estudante que pediu a URL.

O navegador volta do Google para `/fluxo/agenda/callback` sem o token de sessão, então o estudante é lido
do próprio `state`: `<payload>.<assinatura>`, com o id do estudante, validade curta e um nonce de uso único,
assinado por HMAC com uma subchave de `app.core.cifra`. Isso também fecha o CSRF de login no OAuth: um
`state` forjado ou reaproveitado é recusado, então ninguém liga a própria agenda na conta de outra pessoa.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time

from app.core import cifra

VALIDADE_S = 600  # 10 minutos para o estudante passar pela tela de consentimento do Google

_usados: dict[str, float] = {}  # nonce -> instante em que expira (para recusar reuso no mesmo processo)
_trava = threading.Lock()


class EstadoOAuthInvalido(ValueError):
    """`state` ausente, adulterado, expirado ou já usado."""


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).decode("ascii").rstrip("=")


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _assinar(payload: str) -> str:
    return _b64(hmac.new(cifra.derivar_chave("oauth-state:v1"), payload.encode("ascii"), hashlib.sha256).digest())


def emitir(estudante_id: str, *, agora: float | None = None) -> str:
    """Gera o `state` para a URL de consentimento do estudante autenticado."""
    instante = time.time() if agora is None else agora
    corpo = {"e": estudante_id, "x": int(instante + VALIDADE_S), "n": secrets.token_urlsafe(16)}
    payload = _b64(json.dumps(corpo, separators=(",", ":")).encode("utf-8"))
    return f"{payload}.{_assinar(payload)}"


def consumir(state: str | None, *, agora: float | None = None) -> str:
    """Valida o `state` devolvido pelo Google e devolve o id do estudante. Cada `state` vale uma única vez."""
    instante = time.time() if agora is None else agora
    if not state or state.count(".") != 1:
        raise EstadoOAuthInvalido("Parâmetro 'state' ausente ou inválido no callback OAuth.")
    payload, assinatura = state.split(".")
    if not hmac.compare_digest(assinatura, _assinar(payload)):
        raise EstadoOAuthInvalido("Parâmetro 'state' com assinatura inválida no callback OAuth.")
    try:
        corpo = json.loads(_de_b64(payload))
        estudante_id, expira, nonce = str(corpo["e"]), float(corpo["x"]), str(corpo["n"])
    except (ValueError, KeyError, TypeError) as exc:
        raise EstadoOAuthInvalido("Parâmetro 'state' malformado no callback OAuth.") from exc
    if expira < instante:
        raise EstadoOAuthInvalido("O pedido de conexão da agenda expirou. Gere o link de novo.")
    with _trava:
        for antigo in [n for n, x in _usados.items() if x < instante]:
            del _usados[antigo]
        if nonce in _usados:
            raise EstadoOAuthInvalido("Este pedido de conexão da agenda já foi usado. Gere o link de novo.")
        _usados[nonce] = expira
    return estudante_id
