"""Rede segura para URLs de terceiros: só destinos públicos e redirecionamentos conferidos a cada salto.

Links vindos de APIs e de páginas raspadas não são confiáveis: um deles poderia apontar (ou redirecionar)
para `http://db:5432/` ou `http://169.254.169.254/` e fazer o container varrer a rede interna.
"""

import ipaddress
import socket
import sys
from contextlib import contextmanager
from typing import Iterator
from urllib.parse import urljoin, urlsplit

import httpx

MAX_REDIRECIONAMENTOS = 5


class DestinoBloqueado(Exception):
    """A URL não é http(s) ou aponta para um endereço que não é público."""


def _resolver(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def conferir(url: str) -> None:
    """Levanta DestinoBloqueado se `url` não for http(s) ou resolver para endereço não público.

    Host que não resolve passa: a conexão falha sozinha. (Não cobre DNS rebinding entre a conferência
    e a conexão; para isso seria preciso fixar o IP na conexão.)
    """
    partes = urlsplit(url)
    host = partes.hostname
    if partes.scheme not in ("http", "https") or not host:
        raise DestinoBloqueado(f"URL não permitida: {url[:80]!r}")
    try:
        enderecos = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            enderecos = [ipaddress.ip_address(e) for e in _resolver(host)]
        except (OSError, ValueError):
            return
    for endereco in enderecos:
        if not endereco.is_global:
            raise DestinoBloqueado(f"{host} aponta para um endereço não público")


@contextmanager
def abrir(cliente: httpx.Client, url: str, params: dict | None = None,
          headers: dict | None = None) -> Iterator[httpx.Response]:
    """GET em streaming que segue redirecionamentos à mão, conferindo o destino de cada salto."""
    atual = url
    for _ in range(MAX_REDIRECIONAMENTOS + 1):
        conferir(atual)
        saltos = cliente.stream("GET", atual, params=params, headers=headers, follow_redirects=False)
        resposta = saltos.__enter__()
        destino = resposta.headers.get("location")
        if resposta.is_redirect and destino:
            atual, params = urljoin(str(resposta.url), destino), None
            saltos.__exit__(None, None, None)
            continue
        try:
            yield resposta
        finally:
            saltos.__exit__(*sys.exc_info())
        return
    raise httpx.TooManyRedirects(f"mais de {MAX_REDIRECIONAMENTOS} redirecionamentos")
