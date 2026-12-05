"""OpenAlex: busca por termos com metadados. Também traz os preprints do arXiv com licença."""

from typing import Callable

from ingestao.bronze import Candidato
from ingestao.fontes.base import ClienteFonte, converter, fonte_pela_url, licenca_aberta, normalizar_doi

URL = "https://api.openalex.org/works"
CAMPOS = (
    "id,doi,display_name,publication_year,language,authorships,primary_location,best_oa_location,locations,"
    "abstract_inverted_index"
)


def resumo(indice: dict | None) -> str | None:
    """O OpenAlex entrega o resumo como índice invertido (palavra -> posições)."""
    if not indice:
        return None
    posicoes = {p: palavra for palavra, lista in indice.items() for p in lista}
    return " ".join(posicoes[p] for p in sorted(posicoes))


def _revista(trabalho: dict) -> str | None:
    for local in filter(None, [trabalho.get("primary_location"), trabalho.get("best_oa_location")]):
        if (nome := (local.get("source") or {}).get("display_name")):
            return nome
    return None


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
            "resumo": resumo(trabalho.get("abstract_inverted_index")),
            "revista": _revista(trabalho),
            "openalex_id": trabalho.get("id"),
            "tema": tema,
        },
    )


def pagina(
    http: ClienteFonte,
    termo: str,
    tema: str,
    cursor: str | None,
    mailto: str = "",
    api_key: str = "",
    completar: Callable[[str], tuple[str, str] | None] | None = None,
    por_pagina: int = 200,
) -> tuple[list[Candidato], str | None]:
    """Uma página de resultados e o cursor da próxima (None: acabou).

    Sem `api_key` o OpenAlex não deixa paginar: só existe a primeira página.
    """
    if cursor and not api_key:
        return [], None
    params = {
        "search": termo,
        "filter": "is_oa:true,has_doi:true,language:en|pt",
        "select": CAMPOS,
        "per-page": por_pagina,
    }
    if api_key:
        params.update(api_key=api_key, cursor=cursor or "*")
    if mailto:
        params["mailto"] = mailto
    dados = http.get_json(URL, params)
    trabalhos = dados.get("results") or []
    candidatos = converter(para_candidato, trabalhos, tema, completar)
    proximo = (dados.get("meta") or {}).get("next_cursor") if api_key and trabalhos else None
    return candidatos, proximo
