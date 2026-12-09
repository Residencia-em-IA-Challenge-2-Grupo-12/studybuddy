"""Cifragem autenticada em repouso para credenciais OAuth da agenda ([18.4], RNF09).

Usa apenas a biblioteca padrão do Python (fluxo SHA-256-CTR + MAC HMAC-SHA256, Encrypt-then-MAC)
com nonce aleatório de 128 bits por operação e chaves separadas de cifragem e autenticação derivadas
de `CREDENCIAIS_CHAVE` ou, na falta dela, de `AUDITORIA_SAL`. Com o Postgres (`DATABASE_URL`), uma das duas é
obrigatória: uma chave só em memória se perderia no reinício e divergiria entre workers, e as agendas
conectadas deixariam de decifrar. Sem banco (só nos testes), a chave em memória é aceita.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets

from app.core.config import settings

logger = logging.getLogger("studybuddy.cifra")

PREFIXO = "enc:v1:"
_CHAVE_EFEMERA: bytes | None = None


class ChaveAusente(RuntimeError):
    """Postgres em uso sem CREDENCIAIS_CHAVE nem AUDITORIA_SAL: não há chave estável para as credenciais."""


def chave_configurada() -> bool:
    """True quando há chave estável (CREDENCIAIS_CHAVE ou AUDITORIA_SAL) para cifrar credenciais."""
    return bool(getattr(settings, "credenciais_chave", "").strip() or getattr(settings, "auditoria_sal", "").strip())


def derivar_chave(rotulo: str) -> bytes:
    """Subchave HMAC para outro uso (ex.: assinar o `state` do OAuth), separada das de cifragem."""
    return hmac.new(_chave_mestra(), f"studybuddy:{rotulo}".encode("utf-8"), hashlib.sha256).digest()


def _chave_mestra() -> bytes:
    global _CHAVE_EFEMERA
    configurada = getattr(settings, "credenciais_chave", "").strip()
    if configurada:
        return hashlib.sha256(configurada.encode("utf-8")).digest()
    sal = getattr(settings, "auditoria_sal", "").strip()
    if sal:
        return hashlib.sha256(b"credenciais-agenda:" + sal.encode("utf-8")).digest()
    if getattr(settings, "database_url", "").strip():
        raise ChaveAusente(
            "Configure CREDENCIAIS_CHAVE no .env (ex.: `python -c \"import secrets; print(secrets.token_urlsafe(32))\"`) "
            "para conectar a agenda: sem ela as credenciais não sobrevivem a um reinício da API."
        )
    if _CHAVE_EFEMERA is None:
        logger.warning(
            "CREDENCIAIS_CHAVE e AUDITORIA_SAL vazias e sem banco: chave das credenciais só em memória (modo de teste)"
        )
        _CHAVE_EFEMERA = hashlib.sha256(secrets.token_bytes(32)).digest()
    return _CHAVE_EFEMERA


def _derivar_subchaves(mestra: bytes) -> tuple[bytes, bytes]:
    k_enc = hmac.new(mestra, b"studybuddy:enc:v1", hashlib.sha256).digest()
    k_mac = hmac.new(mestra, b"studybuddy:mac:v1", hashlib.sha256).digest()
    return k_enc, k_mac


def _keystream(k_enc: bytes, nonce: bytes, tamanho: int) -> bytes:
    blocos: list[bytes] = []
    contador = 0
    gerado = 0
    while gerado < tamanho:
        bloco = hashlib.sha256(k_enc + nonce + contador.to_bytes(8, "big")).digest()
        blocos.append(bloco)
        gerado += len(bloco)
        contador += 1
    return b"".join(blocos)[:tamanho]


def cifrar(texto: str | None, *, contexto: str = "") -> str | None:
    """Cifra `texto` com Encrypt-then-MAC (retorna `enc:v1:<base64>`). Preserva `None`."""
    if texto is None:
        return None
    if texto.startswith(PREFIXO):
        return texto
    k_enc, k_mac = _derivar_subchaves(_chave_mestra())
    nonce = secrets.token_bytes(16)
    dados = texto.encode("utf-8")
    stream = _keystream(k_enc, nonce, len(dados))
    cifrado = bytes(a ^ b for a, b in zip(dados, stream))
    aad = contexto.encode("utf-8")
    tag = hmac.new(k_mac, aad + b"|" + nonce + cifrado, hashlib.sha256).digest()
    payload = base64.urlsafe_b64encode(nonce + tag + cifrado).decode("ascii")
    return f"{PREFIXO}{payload}"


def decifrar(valor: str | None, *, contexto: str = "") -> str | None:
    """Decifra um valor `enc:v1:...` validando o MAC. Valores legados sem prefixo são devolvidos como estão."""
    if valor is None:
        return None
    if not valor.startswith(PREFIXO):
        return valor
    bruto = base64.urlsafe_b64decode(valor.removeprefix(PREFIXO).encode("ascii"))
    if len(bruto) < 48:
        raise ValueError("credencial cifrada corrompida")
    nonce, tag, cifrado = bruto[:16], bruto[16:48], bruto[48:]
    k_enc, k_mac = _derivar_subchaves(_chave_mestra())
    aad = contexto.encode("utf-8")
    esperado = hmac.new(k_mac, aad + b"|" + nonce + cifrado, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, esperado):
        raise ValueError("assinatura da credencial cifrada inválida")
    stream = _keystream(k_enc, nonce, len(cifrado))
    return bytes(a ^ b for a, b in zip(cifrado, stream)).decode("utf-8")
