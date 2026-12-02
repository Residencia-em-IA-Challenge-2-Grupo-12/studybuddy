"""HTTP comum às fontes: intervalo mínimo entre chamadas e nova tentativa com espera crescente."""

import time

import httpx

from ingestao.bronze import STATUS_REPETIR
from ingestao.ritmo import Espacador, espera_nova_tentativa


class ErroFonte(Exception):
    pass


class ClienteFonte:
    def __init__(self, cliente: httpx.Client, intervalo: float = 1.0, tentativas: int = 4, espera_base: float = 2.0):
        self.cliente = cliente
        self.espacador = Espacador(intervalo)
        self.tentativas = tentativas
        self.espera_base = espera_base

    def get_json(self, url: str, params: dict | None = None, aceitar_404: bool = False) -> dict | None:
        for tentativa in range(1, self.tentativas + 1):
            self.espacador.esperar(url)
            retry_after = None
            try:
                resposta = self.cliente.get(url, params=params, follow_redirects=True)
            except httpx.TransportError as erro:
                if tentativa == self.tentativas:
                    raise ErroFonte(f"{url}: {type(erro).__name__}") from erro
            else:
                if resposta.status_code == 200:
                    return resposta.json()
                if resposta.status_code == 404 and aceitar_404:
                    return None
                if resposta.status_code not in STATUS_REPETIR or tentativa == self.tentativas:
                    raise ErroFonte(f"{url}: status {resposta.status_code}")
                retry_after = resposta.headers.get("retry-after")
            time.sleep(espera_nova_tentativa(retry_after, tentativa, self.espera_base))
        raise ErroFonte(f"{url}: falhou após {self.tentativas} tentativas")


def licenca_aberta(licenca: str | None) -> str | None:
    """Normaliza a licença e devolve None se não for aberta (só Creative Commons e domínio público)."""
    if not licenca:
        return None
    normal = licenca.strip().lower().replace(" ", "-").replace("_", "-")
    if normal.startswith("cc") or normal in {"public-domain", "pd"}:
        return normal
    return None


def normalizar_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip().lower()
    for prefixo in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefixo):
            doi = doi[len(prefixo):]
    return doi or None


def fonte_pela_url(url: str, padrao: str) -> str:
    return "arxiv" if "arxiv.org" in url else padrao
