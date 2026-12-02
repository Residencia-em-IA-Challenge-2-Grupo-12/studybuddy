import json

import pytest

from ingestao import bronze, busca
from ingestao.bronze import Candidato
from ingestao.cli import CONSULTAS
from ingestao.fontes.base import ErroFonte


def cand(url, doi=None, fonte="openalex"):
    return Candidato(fonte=fonte, source_url=url, doi=doi, licenca="cc-by")


def fonte_fixa(candidatos, chamadas=None):
    def buscador(termo, tema):
        for c in candidatos:
            if chamadas is not None:
                chamadas.append(c.source_url)
            yield c
    return buscador


def tema(meta=10, termos=("t1",), fontes=("europepmc", "openalex")):
    return busca.Tema(id="sono", nome="sono", meta=meta, termos=list(termos), fontes=list(fontes))


def test_consultas_do_repositorio_sao_validas():
    temas = busca.carregar_consultas(CONSULTAS)
    assert len(temas) == 6
    assert sum(t.meta for t in temas) >= 300


def test_consultas_rejeita_fonte_desconhecida(tmp_path):
    arquivo = tmp_path / "c.yaml"
    arquivo.write_text("temas:\n- {id: x, nome: x, meta: 1, termos: [a], fontes: [google]}\n")
    with pytest.raises(ValueError, match="google"):
        busca.carregar_consultas(arquivo)


def test_remove_duplicados_por_doi_e_url_e_respeita_ordem_das_fontes():
    buscadores = {
        "europepmc": fonte_fixa([cand("https://e/1", "10.1/a", "europepmc")]),
        "openalex": fonte_fixa([cand("https://o/1", "10.1/a"), cand("https://e/1"), cand("https://o/2", "10.1/b")]),
    }
    resultado = busca.buscar([tema()], buscadores, log=lambda *_: None)
    assert [(c.fonte, c.source_url) for c in resultado] == [("europepmc", "https://e/1"), ("openalex", "https://o/2")]


def test_para_na_meta_sem_consumir_a_mais():
    chamadas = []
    buscadores = {"openalex": fonte_fixa([cand(f"https://o/{i}") for i in range(10)], chamadas)}
    resultado = busca.buscar([tema(meta=3, fontes=["openalex"])], buscadores, log=lambda *_: None)
    assert len(resultado) == 3
    assert len(chamadas) == 3


def test_divide_a_meta_entre_os_termos():
    def buscador(termo, _):
        yield from (cand(f"https://o/{termo}/{i}") for i in range(10))

    resultado = busca.buscar([tema(meta=4, termos=["a", "b"], fontes=["openalex"])], {"openalex": buscador},
                             log=lambda *_: None)
    assert [c.source_url.split("/")[3] for c in resultado] == ["a", "a", "b", "b"]


def test_limite_total():
    buscadores = {"openalex": fonte_fixa([cand(f"https://o/{i}") for i in range(10)])}
    assert len(busca.buscar([tema(fontes=["openalex"])], buscadores, limite=2, log=lambda *_: None)) == 2


def test_jsonl_volta_igual_pela_bronze(tmp_path):
    original = [Candidato(fonte="europepmc", source_url="https://e/1", doi="10.1/a", licenca="cc-by",
                          metadados={"titulo": "Sono", "autores": ["Ana"], "ano": 2020, "tema": "sono"})]
    caminho = tmp_path / "c.jsonl"
    assert busca.gravar_jsonl(original, caminho) == 1
    assert json.loads(caminho.read_text(encoding="utf-8"))["metadados"]["titulo"] == "Sono"
    assert list(bronze.ler_candidatos(caminho)) == original


def test_fonte_com_erro_nao_derruba_a_busca():
    def quebrada(termo, tema):
        raise ErroFonte("status 401")
        yield

    buscadores = {"europepmc": quebrada, "openalex": fonte_fixa([cand("https://o/1")])}
    assert len(busca.buscar([tema()], buscadores, log=lambda *_: None)) == 1
