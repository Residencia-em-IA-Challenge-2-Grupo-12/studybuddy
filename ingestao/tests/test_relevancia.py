import httpx
import pytest

from ingestao import busca
from ingestao.bronze import Candidato
from ingestao.relevancia import AvaliadorOllama, ErroRelevancia, cosseno, texto_candidato


def tema(**kw):
    base = dict(id="sono", nome="sono", meta=2, termos=["t"], fontes=["openalex"], descricao="sono e memória")
    return busca.Tema(**{**base, **kw})


def cand(i, titulo="", pendente=False):
    return Candidato(fonte="doaj" if pendente else "openalex", source_url=f"https://o/{i}", licenca="cc-by",
                     metadados={"titulo": titulo, "pdf_pendente": pendente})


def test_cosseno():
    assert cosseno([1, 0], [1, 0]) == 1
    assert cosseno([1, 0], [0, 1]) == 0
    assert cosseno([0, 0], [1, 1]) == 0


def test_texto_candidato_corta_resumo():
    c = Candidato(fonte="openalex", source_url="https://a", licenca="cc-by",
                  metadados={"titulo": "T", "resumo": "x" * 5000})
    assert len(texto_candidato(c)) == len("T. ") + 1500


def test_avaliador_ollama():
    vetores = {"sono. sono e memória": [1.0, 0.0], "Sono bom.": [0.9, 0.1], "Cirurgia.": [0.0, 1.0]}

    def responder(request):
        entrada = __import__("json").loads(request.content)["input"]
        return httpx.Response(200, json={"embeddings": [vetores[t] for t in entrada]})

    avaliador = AvaliadorOllama(httpx.Client(transport=httpx.MockTransport(responder)), "http://o", "bge-m3")
    notas = avaliador(tema(), [cand(1, "Sono bom"), cand(2, "Cirurgia")])
    assert notas[0] > 0.9 and notas[1] == 0


def test_avaliador_sem_ollama():
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(ErroRelevancia, match="indisponível"):
        AvaliadorOllama(cliente, "http://o", "bge-m3").verificar()
