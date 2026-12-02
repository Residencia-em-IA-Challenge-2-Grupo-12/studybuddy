import httpx

from ingestao import download
from ingestao.armazem import ArmazemPdf
from ingestao.bronze import Candidato
from ingestao.ritmo import Espacador
from ingestao.tests.memoria import BronzeMemoria, FilaMemoria


def fila_com(*candidatos_e_notas):
    fila = FilaMemoria()
    for c, nota in candidatos_e_notas:
        fila.inserir([c], "sono")
        fila.salvar_notas([(len(fila.linhas), nota)])
    return fila


def cand(url, **meta):
    return Candidato(fonte="openalex", source_url=url, licenca="cc-by", metadados={"tema": "sono", **meta})


def rodar(fila, rotas, tmp_path, pdf_da_pagina=None, **kw):
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: rotas[str(r.url)]))
    bronze = BronzeMemoria()
    resumo = download.baixar_fila(
        fila, bronze, ArmazemPdf(tmp_path), cliente, "run", corte=0.5, max_bytes=10_000,
        espacador=Espacador(0), pdf_da_pagina=pdf_da_pagina, log=lambda *_: None, **kw)
    return resumo, bronze


def test_baixa_os_relevantes_e_grava_em_disco(tmp_path, pdf_minimo):
    fila = fila_com((cand("https://a/1.pdf"), 0.9), (cand("https://a/2.pdf"), 0.2))
    resumo, bronze = rodar(fila, {"https://a/1.pdf": httpx.Response(200, content=pdf_minimo)}, tmp_path)
    assert resumo.contagens == {"gravados": 1}
    assert [l["status"] for l in fila.linhas.values()] == ["baixado", "pendente"]  # nota baixa não é baixado
    (linha,) = bronze.linhas.values()
    assert (tmp_path / linha["caminho"]).read_bytes() == pdf_minimo
    assert linha["candidato_id"] == 1


def test_segunda_execucao_nao_baixa_de_novo(tmp_path, pdf_minimo):
    fila = fila_com((cand("https://a/1.pdf"), 0.9))
    rotas = {"https://a/1.pdf": httpx.Response(200, content=pdf_minimo)}
    rodar(fila, rotas, tmp_path)
    resumo, _ = rodar(fila, rotas, tmp_path)
    assert resumo.contagens == {} and resumo.rejeicoes == {}


def test_erro_transitorio_volta_para_a_fila_ate_3_tentativas(tmp_path):
    fila = fila_com((cand("https://a/1.pdf"), 0.9))
    rotas = {"https://a/1.pdf": httpx.Response(404)}
    rodar(fila, rotas, tmp_path)
    assert fila.linhas[1]["status"] == "rejeitado"  # 404 é definitivo

    fila = fila_com((cand("https://a/2.pdf"), 0.9))
    rotas = {"https://a/2.pdf": httpx.Response(503, headers={"retry-after": "0"})}
    for esperado in ["pendente", "pendente", "rejeitado"]:
        rodar(fila, rotas, tmp_path)
        assert fila.linhas[1]["status"] == esperado


def test_resolve_a_pagina_do_artigo(tmp_path, pdf_minimo):
    fila = fila_com((cand("https://rev/artigo/1", pdf_pendente=True), 0.9),
                    (cand("https://rev/artigo/2", pdf_pendente=True), 0.8))
    paginas = {"https://rev/artigo/1": "https://rev/1.pdf"}
    resumo, bronze = rodar(fila, {"https://rev/1.pdf": httpx.Response(200, content=pdf_minimo)}, tmp_path,
                           pdf_da_pagina=paginas.get)
    assert resumo.contagens == {"gravados": 1}
    assert resumo.rejeicoes == {"sem_pdf_na_pagina": 1}
    (linha,) = bronze.linhas.values()
    assert linha["candidato"].source_url == "https://rev/1.pdf"
    assert linha["candidato"].metadados["pagina"] == "https://rev/artigo/1"
    assert "pdf_pendente" not in linha["candidato"].metadados


def test_limite(tmp_path, pdf_minimo):
    fila = fila_com(*[(cand(f"https://a/{i}.pdf"), 0.9) for i in range(5)])
    rotas = {f"https://a/{i}.pdf": httpx.Response(200, content=pdf_minimo + bytes([i])) for i in range(5)}
    resumo, _ = rodar(fila, rotas, tmp_path, limite=2, threads=2)
    assert resumo.contagens == {"gravados": 2}
