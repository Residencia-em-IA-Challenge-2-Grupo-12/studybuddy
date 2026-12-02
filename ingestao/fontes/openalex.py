"""OpenAlex: busca por termos com metadados. Também traz os preprints do arXiv com licença."""

from typing import Callable, Iterator

from ingestao.bronze import Candidato
from ingestao.fontes.base import ClienteFonte, fonte_pela_url, licenca_aberta, normalizar_doi

URL = "https://api.openalex.org/works"
CAMPOS = "id,doi,display_name,publication_year,language,authorships,best_oa_location,locations"


def _pdf_com_licenca(trabalho: dict) -> tuple[str, str] | None:
    for local in filter(None, [trabalho.get("best_oa_location")] + (trabalho.get("locations") or [])):
        url, licenca = local.get("pdf_url"), licenca_aberta(local.get("license"))
        if url and licenca:
            return url, licenca
    return None


def para_candidato(
    trabalho: dict, tema: str, completar: Callable[[str], tuple[str, str] | None] | None = None
) -> Candidato | None:
    """Converte um trabalho do OpenAlex. `completar` (Unpaywall) é usado quando falta PDF ou licença."""
    doi = normalizar_doi(trabalho.get("doi"))
    achado, fonte = _pdf_com_licenca(trabalho), "openalex"
    if not achado and doi and completar:
        achado, fonte = completar(doi), "unpaywall"
    if not achado:
        return None
    url, licenca = achado
    return Candidato(
        fonte=fonte_pela_url(url, fonte),
        source_url=url,
        doi=doi,
        licenca=licenca,
        metadados={
            "titulo": trabalho.get("display_name"),
            "autores": [
                a["author"]["display_name"] for a in trabalho.get("authorships") or [] if a.get("author")
            ],
            "ano": trabalho.get("publication_year"),
            "idioma": trabalho.get("language"),
            "openalex_id": trabalho.get("id"),
            "tema": tema,
        },
    )


def buscar(
    http: ClienteFonte,
    termo: str,
    tema: str,
    mailto: str = "",
    api_key: str = "",
    completar: Callable[[str], tuple[str, str] | None] | None = None,
    por_pagina: int = 50,
    max_paginas: int = 5,
) -> Iterator[Candidato]:
    """Sem `api_key`, o OpenAlex não deixa paginar: vem só uma página, maior (200)."""
    params = {
        "search": termo,
        "filter": "is_oa:true,has_doi:true,language:en|pt",
        "select": CAMPOS,
        "per-page": por_pagina if api_key else 200,
    }
    if api_key:
        params.update(api_key=api_key, cursor="*")
    if mailto:
        params["mailto"] = mailto
    for _ in range(max_paginas if api_key else 1):
        dados = http.get_json(URL, params)
        for trabalho in dados.get("results") or []:
            candidato = para_candidato(trabalho, tema, completar)
            if candidato:
                yield candidato
        proximo = (dados.get("meta") or {}).get("next_cursor")
        if not proximo or not dados.get("results"):
            return
        params["cursor"] = proximo
