"""Limite de tentativas no login e no cadastro, em memória do processo (um único worker da API).

Por IP, conta toda tentativa; por conta, só as falhas, para travar a força bruta contra um e-mail sem
bloquear quem acerta a senha. O IP é o do cliente real só com a API atrás do proxy confiável
(`--proxy-headers` no compose.prod.yml); sem proxy, é o endereço da conexão.
"""

import threading
import time
from collections import deque


class LimiteTentativas:
    def __init__(self, maximo: int, janela_s: float, relogio=time.monotonic):
        self.maximo = maximo
        self.janela_s = janela_s
        self._relogio = relogio
        self._eventos: dict[str, deque[float]] = {}
        self._trava = threading.Lock()

    def _recentes(self, chave: str, agora: float) -> deque[float]:
        eventos = self._eventos.get(chave)
        if eventos is None:
            return deque()
        while eventos and agora - eventos[0] >= self.janela_s:
            eventos.popleft()
        if not eventos:
            del self._eventos[chave]
        return eventos

    def espera(self, chave: str) -> float:
        """Segundos até a próxima tentativa liberada; 0 quando ainda há folga."""
        with self._trava:
            agora = self._relogio()
            eventos = self._recentes(chave, agora)
            if len(eventos) < self.maximo:
                return 0.0
            return max(self.janela_s - (agora - eventos[0]), 1.0)

    def registrar(self, chave: str) -> None:
        with self._trava:
            agora = self._relogio()
            self._recentes(chave, agora)
            self._eventos.setdefault(chave, deque()).append(agora)
            if len(self._eventos) > 10_000:  # expurga chaves vencidas para a memória não crescer sem limite
                for antiga in list(self._eventos):
                    self._recentes(antiga, agora)

    def limpar(self, chave: str) -> None:
        with self._trava:
            self._eventos.pop(chave, None)

    def zerar(self) -> None:
        with self._trava:
            self._eventos.clear()


LOGIN_POR_IP = LimiteTentativas(maximo=10, janela_s=5 * 60)
LOGIN_POR_CONTA = LimiteTentativas(maximo=5, janela_s=15 * 60)
CADASTRO_POR_IP = LimiteTentativas(maximo=5, janela_s=60 * 60)


def zerar_todos() -> None:
    for limite in (LOGIN_POR_IP, LOGIN_POR_CONTA, CADASTRO_POR_IP):
        limite.zerar()


def chave_conta(email: str) -> str:
    return email.strip().lower()
