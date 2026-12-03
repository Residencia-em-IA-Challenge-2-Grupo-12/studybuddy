"""O único scraping da esteira: achar o PDF na página do artigo pela tag citation_pdf_url.

Revistas (OJS, SciELO, editoras) publicam <meta name="citation_pdf_url"> para indexadores como
o Google Acadêmico. Lemos só essa tag, de páginas que o robots.txt libera, e nada mais da página.
"""

from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from ingestao.fontes.base import ClienteFonte, ErroFonte

AGENTE = "studybuddy-ingestao"
MAX_HTML = 2 * 1024 * 1024


MAX_ROBOTS = 512 * 1024


class PaginaIndisponivel(Exception):
    """Não deu para ler a página ou o robots.txt agora (5xx, rede): vale tentar de novo depois."""


class _MetaPdf(HTMLParser):
    def __init__(self):
        super().__init__()
        self.pdf_url: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag != "meta" or self.pdf_url:
            return
        atributos = dict(attrs)
        if (atributos.get("name") or "").lower() == "citation_pdf_url" and atributos.get("content"):
            self.pdf_url = atributos["content"].strip()


def citation_pdf_url(html: str, base_url: str) -> str | None:
    leitor = _MetaPdf()
    leitor.feed(html)
    if not leitor.pdf_url:
        return None
    url = urljoin(base_url, leitor.pdf_url)
    # No OJS, /article/view/<id>/<galley> abre o visualizador; /article/download/ entrega o arquivo
    return url.replace("/article/view/", "/article/download/")


class LeitorPaginas:
    def __init__(self, http: ClienteFonte):
        self.http = http
        self._robots: dict[str, RobotFileParser | None] = {}

    def permitido(self, url: str) -> bool:
        partes = urlsplit(url)
        raiz = f"{partes.scheme}://{partes.netloc}"
        if raiz not in self._robots:
            try:
                resposta = self.http.get(raiz + "/robots.txt", aceitar=(401, 403, 404, 410),
                                         max_bytes=MAX_ROBOTS, truncar=True)
            except ErroFonte as erro:
                # RFC 9309: robots.txt inalcançável (5xx/rede) = não rastrear por ora. Não guarda nada: tenta de novo
                raise PaginaIndisponivel(f"robots.txt de {raiz}: {erro}") from erro
            if resposta is None:
                self._robots[raiz] = None  # sem robots.txt: liberado
            else:
                regras = RobotFileParser()
                regras.parse(resposta.text.splitlines())
                self._robots[raiz] = regras
        regras = self._robots[raiz]
        return regras is None or regras.can_fetch(AGENTE, url)

    def pdf_da_pagina(self, url: str) -> str | None:
        if not self.permitido(url):
            return None
        try:
            resposta = self.http.get(url, aceitar=(401, 403, 404, 410), max_bytes=MAX_HTML, truncar=True)
        except ErroFonte as erro:
            raise PaginaIndisponivel(f"{url}: {erro}") from erro
        if resposta is None or "html" not in resposta.headers.get("content-type", "html"):
            return None
        return citation_pdf_url(resposta.text[:MAX_HTML], str(resposta.url))
