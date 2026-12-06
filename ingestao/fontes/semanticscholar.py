"""Semantic Scholar: busca por relevância com link do PDF aberto e licença. Só com chave de API."""


from ingestao.bronze import Candidato
from ingestao.fontes.base import ClienteFonte, converter, fonte_pela_url, licenca_aberta, normalizar_doi

URL = "https://api.semanticscholar.org/graph/v1/paper/search/bulk"
CAMPOS = "title,abstract,year,authors,externalIds,openAccessPdf,venue,journal"


def para_candidato(artigo: dict, tema: str) -> Candidato | None:
    pdf = artigo.get("openAccessPdf") or {}
    url, licenca = pdf.get("url"), licenca_aberta(pdf.get("license"))
    if not url or not licenca:
        return None
    return Candidato(
        fonte=fonte_pela_url(url, "semanticscholar"),
        source_url=url,
        doi=normalizar_doi((artigo.get("externalIds") or {}).get("DOI")),
        licenca=licenca,
        metadados={
            "titulo": artigo.get("title"),
            "autores": [a["name"] for a in artigo.get("authors") or [] if a.get("name")],
            "ano": artigo.get("year"),
            "resumo": artigo.get("abstract"),
            "revista": (artigo.get("journal") or {}).get("name") or artigo.get("venue") or None,
            "s2_id": artigo.get("paperId"),
            "tema": tema,
        },
    )


def pagina(
    http: ClienteFonte, termo: str, tema: str, cursor: str | None, api_key: str
) -> tuple[list[Candidato], str | None]:
    """Busca em massa (/search/bulk): pagina por token, até 1000 por página, sem teto de resultados."""
    params = {"query": termo, "fields": CAMPOS, "openAccessPdf": ""}
    if cursor:
        params["token"] = cursor
    dados = http.get_json(URL, params, headers={"x-api-key": api_key})
    artigos = dados.get("data") or []
    candidatos = converter(para_candidato, artigos, tema)
    return candidatos, (dados.get("token") if artigos else None)
