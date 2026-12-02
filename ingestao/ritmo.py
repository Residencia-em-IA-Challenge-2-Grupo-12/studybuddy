"""Ritmo das requisições: intervalo mínimo por servidor e espera das novas tentativas."""

import time
from urllib.parse import urlsplit

# Servidores que pedem intervalo maior que o padrão (arXiv: 1 requisição a cada 3 s)
INTERVALOS_POR_HOST = {"arxiv.org": 3.0}
MAX_RETRY_AFTER = 120.0


class Espacador:
    """Garante um intervalo mínimo entre requisições ao mesmo servidor."""

    def __init__(self, padrao: float = 1.0, por_host: dict[str, float] | None = None,
                 relogio=time.monotonic, dormir=time.sleep):
        self.padrao = padrao
        self.por_host = INTERVALOS_POR_HOST if por_host is None else por_host
        self.relogio = relogio
        self.dormir = dormir
        self._ultima: dict[str, float] = {}

    def intervalo(self, host: str) -> float:
        for dominio, segundos in self.por_host.items():
            if host == dominio or host.endswith("." + dominio):
                return max(segundos, self.padrao)
        return self.padrao

    def esperar(self, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        if host in self._ultima:
            falta = self.intervalo(host) - (self.relogio() - self._ultima[host])
            if falta > 0:
                self.dormir(falta)
        self._ultima[host] = self.relogio()


def espera_nova_tentativa(retry_after: str | None, tentativa: int, base: float) -> float:
    """Usa o Retry-After do servidor quando vier em segundos; senão, espera crescente."""
    if retry_after and retry_after.strip().isdigit():
        return min(float(retry_after), MAX_RETRY_AFTER)
    return base * 2 ** (tentativa - 1)
