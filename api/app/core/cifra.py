"""Cifragem autenticada em repouso para credenciais OAuth da agenda ([18.4], RNF09).

Usa apenas a biblioteca padrão do Python (fluxo SHA-256-CTR + MAC HMAC-SHA256, Encrypt-then-MAC)
com nonce aleatório de 128 bits por operação e chaves separadas de cifragem e autenticação derivadas
de `CREDENCIAIS_CHAVE` (ou gerada uma única vez em `api/data/.chave_credenciais` com permissão 0600).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from pathlib import Path

from app.core.config import settings

PREFIXO = "enc:v1:"


def _chave_mestra() -> bytes:
    configurada = getattr(settings, "credenciais_chave", "").strip()
    if configurada:
        return hashlib.sha256(configurada.encode("utf-8")).digest()
    sal = getattr(settings, "auditoria_sal", "").strip()
    if sal:
        return hashlib.sha256(b"credenciais-agenda:" + sal.encode("utf-8")).digest()
    arquivo = Path(settings.estudantes_db_path).parent / ".chave_credenciais"
    if not arquivo.exists():
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            arquivo.chmod(0o600)
        except OSError:
            pass
    return hashlib.sha256(arquivo.read_text(encoding="utf-8").strip().encode("utf-8")).digest()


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
