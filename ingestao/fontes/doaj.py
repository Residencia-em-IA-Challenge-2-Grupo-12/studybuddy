"""DOAJ: só revistas de acesso aberto. A licença vem da revista; o PDF, do link ou da página do artigo."""

from typing import Callable
from urllib.parse import quote

from ingestao.bronze import Candidato
from ingestao.fontes.base import ClienteFonte, converter, licenca_aberta, normalizar_doi

URL_ARTIGOS = "https://doaj.org/api/search/articles/"
URL_REVISTAS = "https://doaj.org/api/search/journals/"


class LicencasRevistas:
    """Licença de cada revista pelo ISSN, consultada uma vez só."""

    def __init__(self, http: ClienteFonte):
        self.http = http
        self._cache: dict[str, str | None] = {}

    def __call__(self, issns: list[str]) -> str | None:
        for issn in issns:
            if issn not in self._cache:
                dados = self.http.get_json(URL_REVISTAS + quote(f"issn:{issn}"), aceitar_404=True) or {}
                licencas = [
                    licenca_aberta(item.get("type"))
                    for r in dados.get("results") or []
                    for item in (r.get("bibjson") or {}).get("license") or []
                ]
                self._cache[issn] = next(filter(None, licencas), None)
            if self._cache[issn]:
                return self._cache[issn]
        return None


def _issns(bib: dict) -> list[str]:
    ids = [i["id"] for i in bib.get("identifier") or [] if i.get("type") in ("eissn", "pissn") and i.get("id")]
    return ids or list((bib.get("journal") or {}).get("issns") or [])


def _links(bib: dict) -> tuple[str | None, str | None]:
    """(url_pdf, url_pagina) entre os links de texto completo."""
    pdf = pagina = None
    for link in bib.get("link") or []:
        url, tipo = (link.get("url") or "").strip(), (link.get("content_type") or "").lower()
        if not url or link.get("type") != "fulltext":
            continue
        if "pdf" in tipo or url.lower().endswith(".pdf"):
            pdf = pdf or url
        else:
            pagina = pagina or url
    return pdf, pagina


def para_candidato(
    resultado: dict, tema: str, licenca_da_revista: Callable[[list[str]], str | None]
) -> Candidato | None:
    """Sem link direto para o PDF, o candidato sai com a URL da página e `pdf_pendente`:
    a busca só resolve o PDF (scraping da citation_pdf_url) dos que passarem no filtro de relevância."""
    bib = resultado.get("bibjson") or {}
    pdf, pagina = _links(bib)
    if not pdf and not pagina:
        return None
    licenca = licenca_da_revista(_issns(bib))
    if not licenca:
        return None
    doi = next((i.get("id") for i in bib.get("identifier") or [] if i.get("type") == "doi"), None)
    ano = bib.get("year")
    return Candidato(
        fonte="doaj",
        source_url=pdf or pagina,
        doi=normalizar_doi(doi),
        licenca=licenca,
        metadados={
            "titulo": bib.get("title"),
            "autores": [a["name"] for a in bib.get("author") or [] if a.get("name")],
            "ano": int(ano) if str(ano or "").isdigit() else None,
            "idioma": [i.lower() for i in (bib.get("journal") or {}).get("language") or []],
            "resumo": bib.get("abstract"),
            "revista": (bib.get("journal") or {}).get("title"),
            "pagina": pagina,
            "pdf_pendente": pdf is None,
            "tema": tema,
        },
    )


MAX_RESULTADOS = 1000  # a API de busca do DOAJ não passa disso por consulta


def pagina(
    http: ClienteFonte,
    termo: str,
    tema: str,
    cursor: str | None,
    licenca_da_revista: Callable[[list[str]], str | None],
    por_pagina: int = 100,
) -> tuple[list[Candidato], str | None]:
    numero = int(cursor or 1)
    consulta = quote(f"bibjson.title:({termo}) OR bibjson.abstract:({termo})", safe="")
    dados = http.get_json(URL_ARTIGOS + consulta, params={"page": numero, "pageSize": por_pagina})
    resultados = dados.get("results") or []
    candidatos = converter(para_candidato, resultados, tema, licenca_da_revista)
    fim = len(resultados) < por_pagina or numero * por_pagina >= MAX_RESULTADOS
    return candidatos, (None if fim else str(numero + 1))
