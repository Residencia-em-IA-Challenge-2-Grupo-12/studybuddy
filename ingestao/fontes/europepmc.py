"""Europe PMC: artigos com texto completo aberto (sono, saúde, cognição)."""

import re

from ingestao.bronze import Candidato
from ingestao.fontes.base import ClienteFonte, converter, fonte_pela_url, licenca_aberta, normalizar_doi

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
            "resumo": re.sub(r"<[^>]+>", " ", artigo.get("abstractText") or "").strip() or None,
            "revista": ((artigo.get("journalInfo") or {}).get("journal") or {}).get("title"),
            "pmcid": artigo.get("pmcid"),
            "tema": tema,
        },
    )


def pagina(
    http: ClienteFonte, termo: str, tema: str, cursor: str | None, por_pagina: int = 100
) -> tuple[list[Candidato], str | None]:
    cursor = cursor or "*"
    params = {
        # TITLE_ABS: no texto completo qualquer artigo que cite os termos de passagem entra
        "query": f"TITLE_ABS:({termo}) AND OPEN_ACCESS:y AND HAS_PDF:y AND (LANG:eng OR LANG:por)",
        "sort": "CITED desc",
        "resultType": "core",
        "format": "json",
        "pageSize": por_pagina,
        "cursorMark": cursor,
    }
    dados = http.get_json(URL, params)
    artigos = (dados.get("resultList") or {}).get("result") or []
    candidatos = converter(para_candidato, artigos, tema)
    proximo = dados.get("nextCursorMark")
    return candidatos, (proximo if artigos and proximo and proximo != cursor else None)
