"""Proteção de credenciais da jornada em repouso."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import re
import secrets
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

from app.core.cifra import ChaveAusente
from app.core.config import API_DIR, settings

CHAVE_CREDENCIAIS = API_DIR / "data" / ".chave_credenciais"
_CHAVE_EPHEMERA = AESGCM.generate_key(bit_length=256)
_TAMANHO_NONCE = 12


def _decodificar_chave(valor: str | bytes) -> bytes:
    if isinstance(valor, bytes):
        if len(valor) == 32:
            return valor
        raise ValueError("A chave binária de credenciais deve ter 32 bytes.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}=?", valor):
        raise ValueError("A chave de credenciais deve usar base64 URL-safe de 32 bytes.")
    base = valor.encode("ascii").rstrip(b"=")
    try:
        chave = base64.b64decode(base + b"=", altchars=b"-_", validate=True)
    except binascii.Error:
        raise ValueError("Base64 da chave de credenciais inválido.") from None
    if base64.urlsafe_b64encode(chave).rstrip(b"=") != base:
        raise ValueError("Base64 da chave de credenciais inválido.")
    return chave


def _ler_chave(caminho: Path) -> bytes:
    fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as arquivo:
        info = os.fstat(arquivo.fileno())
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
            raise PermissionError("A chave de credenciais deve ser um arquivo privado (0600) do processo.")
        chave = arquivo.read(33)
        if len(chave) != 32:
            raise ValueError("Arquivo da chave de credenciais inválido.")
        return chave


def _carregar_ou_criar(caminho: Path) -> bytes:
    caminho = caminho.parent.resolve() / caminho.name
    if ".git" in caminho.parts:
        raise ValueError("A chave de credenciais deve ficar fora de .git.")
    try:
        return _ler_chave(caminho)
    except FileNotFoundError:
        caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    # O link publica apenas um arquivo completo, inclusive com processos inicializando juntos.
    chave = AESGCM.generate_key(bit_length=256)
    with NamedTemporaryFile(dir=caminho.parent, prefix=f"{caminho.name}.", delete=True) as temporario:
        temporario.write(chave)
        temporario.flush()
        os.fsync(temporario.fileno())
        try:
            os.link(temporario.name, caminho)
        except FileExistsError:
            pass
    return _ler_chave(caminho)


class CriptografiaCredenciais:
    def __init__(
        self, chave: str | bytes = "", *, diretorio: Path | None = None, efemera: bool = False, postgres: bool = False,
    ):
        if postgres or settings.database_url.strip():
            configurada = settings.credenciais_chave.strip()
            if not configurada:
                raise ChaveAusente("Configure CREDENCIAIS_CHAVE para usar a Jornada no Postgres.")
            mestra = configurada.encode("utf-8")
            if len(mestra) < 32:
                raise ValueError("CREDENCIAIS_CHAVE deve ter pelo menos 32 bytes UTF-8. Gere com secrets.token_urlsafe(32).")
            self._aes = AESGCM(hmac.digest(mestra, b"studybuddy:jornada-aesgcm:v1", "sha256"))
            self._chave_estado = hmac.digest(mestra, b"studybuddy:oauth-cookie:v1", "sha256")
            return
        if chave:
            bruta = _decodificar_chave(chave)
        elif efemera and diretorio is None:
            bruta = _CHAVE_EPHEMERA
        else:
            caminho = CHAVE_CREDENCIAIS if diretorio is None else diretorio / CHAVE_CREDENCIAIS.name
            bruta = _carregar_ou_criar(caminho)
        self._aes = AESGCM(bruta)
        self._chave_estado = hmac.digest(bruta, b"studybuddy:oauth-cookie:v1", "sha256")

    def assinar_estado(self, estado: str, *, finalidade: str) -> str:
        dados = json.dumps([finalidade, estado], separators=(",", ":")).encode()
        return hmac.digest(self._chave_estado, dados, "sha256").hex()

    @staticmethod
    def _aad(estudante_id: str | None, finalidade: str) -> bytes:
        return json.dumps([estudante_id, finalidade], separators=(",", ":")).encode()

    def cifrar(self, segredo: SecretStr, *, estudante_id: str | None, finalidade: str) -> bytes:
        nonce = secrets.token_bytes(_TAMANHO_NONCE)
        dados = segredo.get_secret_value().encode()
        return nonce + self._aes.encrypt(nonce, dados, self._aad(estudante_id, finalidade))

    def decifrar(self, cifrado: bytes, *, estudante_id: str | None, finalidade: str) -> SecretStr:
        nonce, dados = cifrado[:_TAMANHO_NONCE], cifrado[_TAMANHO_NONCE:]
        return SecretStr(self._aes.decrypt(nonce, dados, self._aad(estudante_id, finalidade)).decode())
