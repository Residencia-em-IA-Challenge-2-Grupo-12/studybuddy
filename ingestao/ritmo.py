"""Ritmo das requisições: intervalo mínimo por servidor e espera das novas tentativas."""

import threading
import time
from urllib.parse import urlsplit

# Servidores que pedem intervalo maior que o padrão (1 s). Limites publicados:
# arXiv 1 requisição a cada 3 s; Semantic Scholar 1 req/s por chave (1,5 s deixa folga para variações);
# Europe PMC 10 req/s, DOAJ 2 req/s e Unpaywall 100 mil chamadas/dia ficam dentro do padrão.
INTERVALOS_POR_HOST = {"arxiv.org": 3.0, "api.semanticscholar.org": 1.5}
MAX_RETRY_AFTER = 120.0


class Espacador:
    """Garante um intervalo mínimo entre requisições ao mesmo servidor, inclusive entre threads.

    Cada chamada reserva o próximo horário livre do servidor e só então dorme: threads de servidores
    diferentes não esperam umas pelas outras.
    """

    def __init__(self, padrao: float = 1.0, por_host: dict[str, float] | None = None,
                 relogio=time.monotonic, dormir=time.sleep):
        self.padrao = padrao
        self.por_host = INTERVALOS_POR_HOST if por_host is None else por_host
        self.relogio = relogio
        self.dormir = dormir
        self._livre: dict[str, float] = {}
        self._trava = threading.Lock()

    def intervalo(self, host: str) -> float:
        for dominio, segundos in self.por_host.items():
            if host == dominio or host.endswith("." + dominio):
                return max(segundos, self.padrao)
        return self.padrao

    def esperar(self, url: str) -> None:
        host = (urlsplit(url).hostname or "").lower()
        with self._trava:
            agora = self.relogio()
            vez = max(agora, self._livre.get(host, agora))
            self._livre[host] = vez + self.intervalo(host)
        if vez > agora:
            self.dormir(vez - agora)


def espera_nova_tentativa(retry_after: str | None, tentativa: int, base: float) -> float:
    """Usa o Retry-After do servidor quando vier em segundos; senão, espera crescente."""
    if retry_after and retry_after.strip().isdigit():
        return min(float(retry_after), MAX_RETRY_AFTER)
    return base * 2 ** (tentativa - 1)
