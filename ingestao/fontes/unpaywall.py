"""Unpaywall: dado um DOI, a URL do PDF aberto e a licença. Exige e-mail de contato."""

from ingestao.fontes.base import ClienteFonte, licenca_aberta

URL = "https://api.unpaywall.org/v2/"


def pdf_aberto(http: ClienteFonte, doi: str, email: str) -> tuple[str, str] | None:
    """(url_do_pdf, licenca) da melhor versão aberta, ou None se não houver PDF com licença aberta."""
    dados = http.get_json(URL + doi, params={"email": email}, aceitar_404=True)
    if not dados or not dados.get("is_oa"):
        return None
    locais = [dados.get("best_oa_location")] + (dados.get("oa_locations") or [])
    for local in filter(None, locais):
        url, licenca = local.get("url_for_pdf"), licenca_aberta(local.get("license"))
        if url and licenca:
            return url, licenca
    return None
