"""Armazenamento local de uploads, isolado por estudante."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from app.core.config import settings

_ARQUIVO_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")


class ArmazenamentoArquivos:
    def __init__(self, base_dir: str | Path | None = None):
        self.base_dir = Path(base_dir if base_dir is not None else settings.arquivos_upload_dir).resolve()
        self._lock = RLock()

    def _pastas(self, estudante_id: str) -> tuple[Path, Path]:
        if not estudante_id:
            raise ValueError("Identificador do estudante obrigatório.")
        chave = hashlib.sha256(estudante_id.encode()).hexdigest()
        pasta, removendo = self.base_dir / chave, self.base_dir / f".apagando-{chave}"
        if pasta.is_symlink() or removendo.is_symlink():
            raise ValueError("Diretório de uploads inválido.")
        return pasta, removendo

    def _caminho(self, estudante_id: str, arquivo_id: str) -> Path:
        if not _ARQUIVO_ID.fullmatch(arquivo_id):
            raise ValueError("Identificador do arquivo inválido.")
        pasta, removendo = self._pastas(estudante_id)
        if removendo.exists():
            raise FileNotFoundError("Uploads em exclusão.")
        return pasta / arquivo_id

    def salvar(self, estudante_id: str, arquivo_id: str, dados: bytes) -> None:
        with self._lock:
            caminho = self._caminho(estudante_id, arquivo_id)
            caminho.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with NamedTemporaryFile(dir=caminho.parent, delete_on_close=False) as temporario:
                temporario.write(dados)
                temporario.close()
                os.replace(temporario.name, caminho)

    def ler(self, estudante_id: str, arquivo_id: str) -> bytes:
        with self._lock:
            caminho = self._caminho(estudante_id, arquivo_id)
            fd = os.open(caminho, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as arquivo:
                if not stat.S_ISREG(os.fstat(arquivo.fileno()).st_mode):
                    raise ValueError("Upload deve ser um arquivo regular.")
                return arquivo.read()

    def apagar_tudo_estudante(self, estudante_id: str) -> None:
        with self._lock:
            pasta, removendo = self._pastas(estudante_id)
            # O rename retira o diretório inteiro do caminho de leitura de uma vez.
            # Se a limpeza for interrompida, a próxima chamada retoma no mesmo local.
            if pasta.exists():
                pasta.rename(removendo)
            if removendo.exists():
                shutil.rmtree(removendo)
