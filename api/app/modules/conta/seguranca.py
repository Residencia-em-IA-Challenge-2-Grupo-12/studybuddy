"""Verificação das credenciais locais aceitas pelas duas superfícies de autenticação."""

from __future__ import annotations

import hashlib
import hmac
import secrets

_N, _R, _P = 2**14, 8, 1


def derivar_senha(senha: str, sal: bytes, *, n: int = _N, r: int = _R, p: int = _P, tamanho: int = 64) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=sal, n=n, r=r, p=p, dklen=tamanho)


def hash_senha(senha: str) -> str:
    sal = secrets.token_bytes(16)
    chave = derivar_senha(senha, sal, tamanho=32)
    return f"scrypt${_N}${_R}${_P}${sal.hex()}${chave.hex()}"


def conferir_senha(senha: str, guardado: str | bytes | None, sal: bytes | None = None) -> bool:
    try:
        if isinstance(guardado, str):
            formato, n, r, p, sal_hex, chave = guardado.split("$")
            if formato != "scrypt":
                return False
            calculada = derivar_senha(senha, bytes.fromhex(sal_hex), n=int(n), r=int(r), p=int(p), tamanho=32)
            return hmac.compare_digest(calculada, bytes.fromhex(chave))
        calculada = derivar_senha(senha, sal if sal is not None else bytes(16))
        return guardado is not None and hmac.compare_digest(calculada, guardado)
    except (ValueError, TypeError, OverflowError):
        return False


def novo_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
