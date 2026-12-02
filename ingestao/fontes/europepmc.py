"""Europe PMC: artigos com texto completo aberto (sono, saúde, cognição)."""

from typing import Iterator

from ingestao.bronze import Candidato
from ingestao.fontes.base import ClienteFonte, fonte_pela_url, licenca_aberta, normalizar_doi

URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def _url_pdf(artigo: dict) -> str | None:
    urls = ((artigo.get("fullTextUrlList") or {}).get("fullTextUrl")) or []
    pdfs = [u for u in urls if u.get("documentStyle") == "pdf" and u.get("availabilityCode") == "OA"]
    pdfs.sort(key=lambda u: u.get("site") != "Europe_PMC")  # prefere a cópia do próprio Europe PMC
    return pdfs[0]["url"] if pdfs else None


def para_candidato(artigo: dict, tema: str) -> Candidato | None:
    url, licenca = _url_pdf(artigo), licenca_aberta(artigo.get("license"))
    if not url or not licenca:
        return None
    autores = [a.strip() for a in (artigo.get("authorString") or "").rstrip(".").split(",") if a.strip()]
    ano = artigo.get("pubYear")
    return Candidato(
        fonte=fonte_pela_url(url, "europepmc"),
        source_url=url,
        doi=normalizar_doi(artigo.get("doi")),
        licenca=licenca,
        metadados={
            "titulo": artigo.get("title"),
            "autores": autores,
            "ano": int(ano) if str(ano or "").isdigit() else None,
            "idioma": artigo.get("language"),
            "pmcid": artigo.get("pmcid"),
            "tema": tema,
        },
    )


def buscar(
    http: ClienteFonte, termo: str, tema: str, por_pagina: int = 100, max_paginas: int = 5
) -> Iterator[Candidato]:
    params = {
        # TITLE_ABS: no texto completo qualquer artigo que cite os termos de passagem entra
        "query": f"TITLE_ABS:({termo}) AND OPEN_ACCESS:y AND HAS_PDF:y AND (LANG:eng OR LANG:por)",
        "sort": "CITED desc",  # sem isso vêm os mais recentes primeiro, ainda sem citações
        "resultType": "core",
        "format": "json",
        "pageSize": por_pagina,
        "cursorMark": "*",
    }
    for _ in range(max_paginas):
        dados = http.get_json(URL, params)
        artigos = (dados.get("resultList") or {}).get("result") or []
        for artigo in artigos:
            candidato = para_candidato(artigo, tema)
            if candidato:
                yield candidato
        proximo = dados.get("nextCursorMark")
        if not artigos or not proximo or proximo == params["cursorMark"]:
            return
        params["cursorMark"] = proximo
