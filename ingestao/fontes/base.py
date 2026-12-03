"""HTTP comum às fontes: intervalo mínimo entre chamadas e nova tentativa com espera crescente."""

import time

import httpx

from ingestao import rede
from ingestao.bronze import STATUS_REPETIR, normalizar_doi  # noqa: F401 (normalizar_doi é reexportado)
from ingestao.ritmo import Espacador, espera_nova_tentativa


class ErroFonte(Exception):
    pass


LIMITE_PADRAO = 32 * 1024 * 1024  # teto de memória por resposta de API


class ClienteFonte:
    def __init__(self, cliente: httpx.Client, intervalo: float = 1.0, tentativas: int = 4, espera_base: float = 2.0,
                 espacador: Espacador | None = None):
        self.cliente = cliente
        self.espacador = espacador or Espacador(intervalo)  # compartilhável: um intervalo por servidor para tudo
        self.tentativas = tentativas
        self.espera_base = espera_base

    def get(
        self, url: str, params: dict | None = None, headers: dict | None = None, aceitar: tuple[int, ...] = (),
        max_bytes: int | None = None, truncar: bool = False,
    ) -> httpx.Response | None:
        """GET com intervalo por servidor e nova tentativa. Devolve None para os status em `aceitar`.

        Lê em streaming, com teto de memória (`max_bytes`, padrão 32 MiB): passou do teto, `truncar` corta
        o corpo ali (páginas HTML, robots.txt); sem ele é erro. Destinos não públicos são recusados.
        """
        limite = max_bytes or LIMITE_PADRAO
        for tentativa in range(1, self.tentativas + 1):
            self.espacador.esperar(url)
            retry_after = None
            try:
                resposta = self._baixar(url, params, headers, limite, truncar)
            except (rede.DestinoBloqueado, httpx.TooManyRedirects) as erro:
                raise ErroFonte(f"{url}: {erro}") from erro
            except httpx.TransportError as erro:
                if tentativa == self.tentativas:
                    raise ErroFonte(f"{url}: {type(erro).__name__}") from erro
            else:
                if resposta.status_code == 200:
                    return resposta
                if resposta.status_code in aceitar:
                    return None
                if resposta.status_code not in STATUS_REPETIR or tentativa == self.tentativas:
                    raise ErroFonte(f"{url}: status {resposta.status_code}")
                retry_after = resposta.headers.get("retry-after")
            time.sleep(espera_nova_tentativa(retry_after, tentativa, self.espera_base))
        raise ErroFonte(f"{url}: falhou após {self.tentativas} tentativas")

    def _baixar(self, url, params, headers, limite: int, truncar: bool) -> httpx.Response:
        with rede.abrir(self.cliente, url, params, headers) as resposta:
            corpo = bytearray()
            for parte in resposta.iter_bytes():
                corpo += parte
                if len(corpo) > limite:
                    if not truncar:
                        raise ErroFonte(f"{url}: resposta maior que {limite} bytes")
                    corpo = corpo[:limite]
                    break
            # iter_bytes já descomprimiu: os cabeçalhos de codificação não valem mais para o corpo guardado
            cabecalhos = {k: v for k, v in resposta.headers.items()
                          if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")}
            return httpx.Response(resposta.status_code, headers=cabecalhos, content=bytes(corpo),
                                  request=resposta.request)

    def get_json(
        self, url: str, params: dict | None = None, aceitar_404: bool = False, headers: dict | None = None
    ) -> dict | None:
        resposta = self.get(url, params, headers, aceitar=(404,) if aceitar_404 else ())
        return resposta.json() if resposta is not None else None


def licenca_aberta(licenca: str | None) -> str | None:
    """Normaliza a licença e devolve None se não for aberta (só Creative Commons e domínio público)."""
    if not licenca:
        return None
    normal = licenca.strip().lower().replace(" ", "-").replace("_", "-")
    if normal.startswith("cc") or normal in {"public-domain", "pd"}:
        return normal
    return None


def fonte_pela_url(url: str, padrao: str) -> str:
    return "arxiv" if "arxiv.org" in url else padrao


def converter(conversor, registros, *args) -> list:
    """Converte os registros de uma página; um registro malformado é descartado, não derruba a página."""
    convertidos = []
    for registro in registros:
        try:
            candidato = conversor(registro, *args)
        except (ValueError, TypeError, KeyError, AttributeError, ErroFonte):
            continue  # inclui falha da consulta auxiliar (Unpaywall, DOAJ) daquele registro
        if candidato:
            convertidos.append(candidato)
    return convertidos
