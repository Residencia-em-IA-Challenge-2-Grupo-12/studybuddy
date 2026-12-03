import httpx
import pytest

from ingestao.fontes import doaj, openalex, semanticscholar
from ingestao.fontes.base import ClienteFonte
from ingestao.fontes.pagina import LeitorPaginas, PaginaIndisponivel, citation_pdf_url


def http_falso(rotas):
    chamadas = []

    def responder(request):
        chamadas.append(str(request.url))
        for prefixo, resposta in rotas.items():
            if str(request.url).startswith(prefixo):
                return resposta(request) if callable(resposta) else resposta
        return httpx.Response(404)

    http = ClienteFonte(httpx.Client(transport=httpx.MockTransport(responder)), intervalo=0, espera_base=0)
    http.chamadas = chamadas
    return http


ARTIGO_DOAJ = {
    "bibjson": {
        "title": "Procrastinação acadêmica em graduandos",
        "abstract": "Estudo sobre procrastinação.",
        "year": "2022",
        "author": [{"name": "Ana"}],
        "identifier": [{"type": "doi", "id": "10.5/ABC"}, {"type": "eissn", "id": "1234-5678"}],
        "journal": {"title": "Educação em Revista", "language": ["PT"]},
        "link": [{"type": "fulltext", "content_type": "text/html", "url": "https://rev.br/article/view/10"}],
    }
}


def test_doaj_usa_licenca_da_revista_e_marca_pdf_pendente():
    c = doaj.para_candidato(ARTIGO_DOAJ, "procrastinacao", lambda issns: "cc-by" if "1234-5678" in issns else None)
    assert c.fonte == "doaj"
    assert c.licenca == "cc-by"
    assert c.doi == "10.5/abc"
    assert c.source_url == "https://rev.br/article/view/10"
    assert c.metadados["pdf_pendente"] is True
    assert c.metadados["idioma"] == ["pt"]
    assert c.metadados["resumo"] == "Estudo sobre procrastinação."


def test_doaj_link_direto_para_pdf_e_revista_sem_licenca():
    com_pdf = {"bibjson": {**ARTIGO_DOAJ["bibjson"], "link": [
        {"type": "fulltext", "content_type": "application/pdf", "url": "https://rev.br/a.pdf"}]}}
    c = doaj.para_candidato(com_pdf, "t", lambda issns: "cc-by")
    assert (c.source_url, c.metadados["pdf_pendente"]) == ("https://rev.br/a.pdf", False)
    assert doaj.para_candidato(ARTIGO_DOAJ, "t", lambda issns: None) is None


def test_licencas_das_revistas_consulta_uma_vez_por_issn():
    resposta = httpx.Response(200, json={"results": [{"bibjson": {"license": [{"type": "CC BY-NC"}]}}]})
    http = http_falso({doaj.URL_REVISTAS: resposta})
    licencas = doaj.LicencasRevistas(http)
    assert licencas(["1234-5678"]) == "cc-by-nc"
    assert licencas(["1234-5678"]) == "cc-by-nc"
    assert len(http.chamadas) == 1


def test_citation_pdf_url():
    html = '<html><head><meta name="citation_title" content="x"><meta name="citation_pdf_url" ' \
           'content="/index.php/rev/article/view/10/20"></head></html>'
    assert citation_pdf_url(html, "https://rev.br/index.php/rev/article/view/10") == \
        "https://rev.br/index.php/rev/article/download/10/20"
    assert citation_pdf_url("<html></html>", "https://rev.br") is None


def test_leitor_respeita_robots():
    http = http_falso({
        "https://rev.br/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /privado/\n"),
        "https://rev.br/artigo": httpx.Response(
            200, text='<meta name="citation_pdf_url" content="https://rev.br/a.pdf">',
            headers={"content-type": "text/html"}),
    })
    leitor = LeitorPaginas(http)
    assert leitor.pdf_da_pagina("https://rev.br/artigo") == "https://rev.br/a.pdf"
    assert leitor.pdf_da_pagina("https://rev.br/privado/x") is None
    assert "https://rev.br/privado/x" not in http.chamadas  # nem chega a pedir a página bloqueada
    assert http.chamadas.count("https://rev.br/robots.txt") == 1


def test_leitor_sem_robots_libera():
    http = http_falso({"https://rev.br/artigo": httpx.Response(
        200, text='<meta name="citation_pdf_url" content="a.pdf">', headers={"content-type": "text/html"})})
    assert LeitorPaginas(http).pdf_da_pagina("https://rev.br/artigo") == "https://rev.br/a.pdf"


def test_semanticscholar():
    artigo = {"paperId": "p1", "title": "T", "abstract": "R", "year": 2020, "authors": [{"name": "Ana"}],
              "externalIds": {"DOI": "10.9/X"}, "openAccessPdf": {"url": "https://s/a.pdf", "license": "CC-BY"}}
    c = semanticscholar.para_candidato(artigo, "sono")
    assert (c.fonte, c.licenca, c.doi, c.metadados["resumo"]) == ("semanticscholar", "cc-by", "10.9/x", "R")
    assert semanticscholar.para_candidato({**artigo, "openAccessPdf": {"url": "https://s/a.pdf"}}, "t") is None

    http = http_falso({semanticscholar.URL: httpx.Response(200, json={"data": [artigo], "token": "t2"})})
    candidatos, proximo = semanticscholar.pagina(http, "sleep", "sono", None, api_key="k")
    assert (len(candidatos), proximo) == (1, "t2")
    semanticscholar.pagina(http, "sleep", "sono", "t2", api_key="k")
    assert "token=t2" in http.chamadas[-1]


def test_resumo_do_openalex():
    assert openalex.resumo({"sono": [1], "O": [0], "importa": [2]}) == "O sono importa"
    assert openalex.resumo(None) is None


def test_doaj_pagina_e_para_no_teto_de_1000():
    resposta = {"results": [ARTIGO_DOAJ] * 100}
    http = http_falso({doaj.URL_ARTIGOS: httpx.Response(200, json=resposta)})
    candidatos, proximo = doaj.pagina(http, "procrastinação", "t", None, lambda issns: "cc-by")
    assert (len(candidatos), proximo) == (100, "2")
    assert doaj.pagina(http, "procrastinação", "t", "10", lambda issns: "cc-by")[1] is None


def test_registro_malformado_nao_derruba_a_pagina():
    ruim = {"bibjson": {**ARTIGO_DOAJ["bibjson"], "link": [{"type": "fulltext", "url": "ftp://x"}]}}
    espacos = {"bibjson": {**ARTIGO_DOAJ["bibjson"], "link": [{"type": "fulltext", "url": "\n https://rev.br/a \n"}]}}
    http = http_falso({doaj.URL_ARTIGOS: httpx.Response(200, json={"results": [ruim, espacos, ARTIGO_DOAJ]})})
    candidatos, _ = doaj.pagina(http, "x", "t", None, lambda issns: "cc-by")
    assert [c.source_url for c in candidatos] == ["https://rev.br/a", "https://rev.br/article/view/10"]


def test_robots_fora_do_ar_nao_rejeita_para_sempre():
    http = http_falso({
        "https://rev.br/robots.txt": httpx.Response(503),
        "https://rev.br/artigo": httpx.Response(
            200, text='<meta name="citation_pdf_url" content="a.pdf">', headers={"content-type": "text/html"}),
    })
    leitor = LeitorPaginas(http)
    with pytest.raises(PaginaIndisponivel):  # não rastreia agora, mas o candidato volta para a fila
        leitor.pdf_da_pagina("https://rev.br/artigo")
    assert "https://rev.br/artigo" not in http.chamadas
    assert "https://rev.br" not in leitor._robots  # nada fica guardado: a próxima tentativa pergunta de novo


def test_erro_da_consulta_auxiliar_descarta_so_o_registro():
    from ingestao.fontes.base import ErroFonte, converter

    def conversor(registro):
        if registro == "ruim":
            raise ErroFonte("unpaywall 422")
        return registro

    assert converter(conversor, ["a", "ruim", "b"]) == ["a", "b"]
