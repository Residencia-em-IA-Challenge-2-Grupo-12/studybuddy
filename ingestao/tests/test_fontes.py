import httpx
import pytest

from ingestao.fontes import europepmc, openalex, unpaywall
from ingestao.fontes.base import ClienteFonte, ErroFonte, licenca_aberta, normalizar_doi


def http_falso(responder):
    chamadas = []

    def registrar(request):
        chamadas.append(request)
        return responder(request)

    http = ClienteFonte(httpx.Client(transport=httpx.MockTransport(registrar)), intervalo=0, espera_base=0)
    http.chamadas = chamadas
    return http


@pytest.mark.parametrize(
    "entrada, saida",
    [("cc-by", "cc-by"), ("CC BY-NC", "cc-by-nc"), ("public-domain", "public-domain"),
     ("other-oa", None), ("publisher-specific-oa", None), (None, None), ("", None)],
)
def test_licenca_aberta(entrada, saida):
    assert licenca_aberta(entrada) == saida


def test_normalizar_doi():
    assert normalizar_doi("https://doi.org/10.1371/Journal.X") == "10.1371/journal.x"
    assert normalizar_doi("doi:10.1/a") == "10.1/a"
    assert normalizar_doi(None) is None


def test_cliente_tenta_de_novo_em_429_e_falha_em_400():
    respostas = [httpx.Response(429), httpx.Response(200, json={"ok": 1})]
    http = http_falso(lambda r: respostas.pop(0))
    assert http.get_json("https://x.org") == {"ok": 1}
    assert len(http.chamadas) == 2

    with pytest.raises(ErroFonte, match="400"):
        http_falso(lambda r: httpx.Response(400)).get_json("https://x.org")


TRABALHO = {
    "id": "https://openalex.org/W1",
    "doi": "https://doi.org/10.1/ABC",
    "display_name": "Sleep and learning",
    "publication_year": 2020,
    "language": "en",
    "authorships": [{"author": {"display_name": "Ana"}}, {"author": {"display_name": "Bia"}}],
    "best_oa_location": {"pdf_url": None, "license": "cc-by"},
    "locations": [{"pdf_url": "https://arxiv.org/pdf/2001.1", "license": "cc-by"}],
}


def test_openalex_converte_trabalho():
    c = openalex.para_candidato(TRABALHO, "sono")
    assert c.fonte == "arxiv"  # PDF hospedado no arXiv, mas com licença vinda do OpenAlex
    assert c.source_url == "https://arxiv.org/pdf/2001.1"
    assert c.doi == "10.1/abc"
    assert c.licenca == "cc-by"
    assert c.metadados["autores"] == ["Ana", "Bia"]
    assert c.metadados["tema"] == "sono"


def test_openalex_descarta_sem_licenca_aberta_e_usa_unpaywall():
    sem_pdf = {**TRABALHO, "locations": [{"pdf_url": "https://x.org/a.pdf", "license": "publisher-specific-oa"}]}
    assert openalex.para_candidato(sem_pdf, "sono") is None
    c = openalex.para_candidato(sem_pdf, "sono", completar=lambda doi: ("https://repo.org/a.pdf", "cc-by"))
    assert (c.fonte, c.source_url) == ("unpaywall", "https://repo.org/a.pdf")


def test_openalex_pagina_com_chave():
    paginas = {
        "*": {"results": [TRABALHO], "meta": {"next_cursor": "c2"}},
        "c2": {"results": [{**TRABALHO, "doi": "10.1/def"}], "meta": {"next_cursor": None}},
    }
    http = http_falso(lambda r: httpx.Response(200, json=paginas[r.url.params["cursor"]]))
    candidatos, proximo = openalex.pagina(http, "sleep", "sono", None, mailto="grupo@exemplo.org", api_key="k")
    assert ([c.doi for c in candidatos], proximo) == (["10.1/abc"], "c2")
    candidatos, proximo = openalex.pagina(http, "sleep", "sono", "c2", api_key="k")
    assert ([c.doi for c in candidatos], proximo) == (["10.1/def"], None)
    assert http.chamadas[0].url.params["mailto"] == "grupo@exemplo.org"
    assert http.chamadas[0].url.params["api_key"] == "k"
    assert "is_oa:true" in http.chamadas[0].url.params["filter"]


def test_openalex_sem_chave_so_tem_a_primeira_pagina():
    http = http_falso(lambda r: httpx.Response(200, json={"results": [TRABALHO], "meta": {"next_cursor": "x"}}))
    candidatos, proximo = openalex.pagina(http, "sleep", "sono", None)
    assert (len(candidatos), proximo) == (1, None)
    assert "cursor" not in http.chamadas[0].url.params
    assert openalex.pagina(http, "sleep", "sono", "x") == ([], None)
    assert len(http.chamadas) == 1


ARTIGO = {
    "doi": "10.2/XYZ",
    "title": "Burnout in students",
    "authorString": "Silva A, Souza B.",
    "pubYear": "2021",
    "license": "cc by",
    "language": "eng",
    "pmcid": "PMC1",
    "fullTextUrlList": {
        "fullTextUrl": [
            {"documentStyle": "html", "availabilityCode": "OA", "site": "Europe_PMC", "url": "https://h"},
            {"documentStyle": "pdf", "availabilityCode": "OA", "site": "PubMedCentral", "url": "https://pmc/p.pdf"},
            {"documentStyle": "pdf", "availabilityCode": "OA", "site": "Europe_PMC", "url": "https://epmc/p.pdf"},
        ]
    },
}


def test_europepmc_converte_artigo():
    c = europepmc.para_candidato(ARTIGO, "esgotamento")
    assert c.fonte == "europepmc"
    assert c.source_url == "https://epmc/p.pdf"  # prefere a cópia do Europe PMC
    assert c.licenca == "cc-by"
    assert c.doi == "10.2/xyz"
    assert c.metadados["autores"] == ["Silva A", "Souza B"]
    assert c.metadados["ano"] == 2021


def test_europepmc_descarta_sem_licenca_ou_sem_pdf():
    assert europepmc.para_candidato({**ARTIGO, "license": None}, "t") is None
    assert europepmc.para_candidato({**ARTIGO, "fullTextUrlList": {"fullTextUrl": []}}, "t") is None


def test_europepmc_pagina_e_filtra_acesso_aberto():
    paginas = {
        "*": {"resultList": {"result": [ARTIGO]}, "nextCursorMark": "c2"},
        "c2": {"resultList": {"result": []}, "nextCursorMark": "c3"},
    }
    http = http_falso(lambda r: httpx.Response(200, json=paginas[r.url.params["cursorMark"]]))
    candidatos, proximo = europepmc.pagina(http, "burnout", "esgotamento", None)
    assert (len(candidatos), proximo) == (1, "c2")
    assert europepmc.pagina(http, "burnout", "esgotamento", "c2") == ([], None)
    assert "OPEN_ACCESS:y" in http.chamadas[0].url.params["query"]
    assert http.chamadas[0].url.params["query"].startswith("TITLE_ABS:(burnout)")


def test_unpaywall():
    dados = {
        "is_oa": True,
        "best_oa_location": {"url_for_pdf": None, "license": "cc-by"},
        "oa_locations": [{"url_for_pdf": "https://repo/a.pdf", "license": "cc-by-sa"}],
    }
    http = http_falso(lambda r: httpx.Response(200, json=dados))
    assert unpaywall.pdf_aberto(http, "10.1/a", "grupo@exemplo.org") == ("https://repo/a.pdf", "cc-by-sa")
    assert http.chamadas[0].url.params["email"] == "grupo@exemplo.org"

    assert unpaywall.pdf_aberto(http_falso(lambda r: httpx.Response(404)), "10.1/a", "e") is None
    fechado = http_falso(lambda r: httpx.Response(200, json={"is_oa": False}))
    assert unpaywall.pdf_aberto(fechado, "10.1/a", "e") is None


def test_revista_vem_de_cada_fonte():
    from ingestao.fontes import semanticscholar

    trabalho = {**TRABALHO, "primary_location": {"source": {"display_name": "Sleep Medicine"}}}
    assert openalex.para_candidato(trabalho, "sono").metadados["revista"] == "Sleep Medicine"
    assert openalex.para_candidato(TRABALHO, "sono").metadados.get("revista") in (None, "")
    artigo = {**ARTIGO, "journalInfo": {"journal": {"title": "BMC Medical Education"}}}
    assert europepmc.para_candidato(artigo, "esgotamento").metadados["revista"] == "BMC Medical Education"
    s2 = {"title": "T", "openAccessPdf": {"url": "https://a.org/1.pdf", "license": "CCBY"},
          "journal": {"name": "Learning and Instruction"}, "venue": "LI"}
    assert semanticscholar.para_candidato(s2, "t").metadados["revista"] == "Learning and Instruction"
    assert semanticscholar.para_candidato({**s2, "journal": None}, "t").metadados["revista"] == "LI"
