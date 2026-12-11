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


def test_servidor_bloqueado_espera_na_fila_sem_unpaywall(tmp_path):
    fila = fila_com((cand("https://europepmc.org/articles/PMC1?pdf=render"), 0.9))
    resumo, _ = rodar(fila, {}, tmp_path)
    assert resumo.contagens == {} and resumo.rejeicoes == {}
    assert fila.linhas[1]["status"] == "pendente"


def test_servidor_bloqueado_usa_a_copia_da_revista_pelo_doi(tmp_path, pdf_minimo):
    bloqueado = Candidato(fonte="europepmc", source_url="https://europepmc.org/articles/PMC1?pdf=render",
                          doi="10.1/a", licenca="cc-by", metadados={"tema": "sono"})
    sem_doi = Candidato(fonte="europepmc", source_url="https://europepmc.org/articles/PMC2?pdf=render",
                        licenca="cc-by", metadados={"tema": "sono"})
    fila = fila_com((bloqueado, 0.9), (sem_doi, 0.8))
    resumo, bronze = rodar(fila, {"https://revista/a.pdf": httpx.Response(200, content=pdf_minimo)}, tmp_path,
                           copia_pelo_doi={"10.1/a": "https://revista/a.pdf"}.get)
    assert resumo.contagens == {"gravados": 1}
    assert resumo.rejeicoes == {"sem_copia_fora_do_servidor_bloqueado": 1}
    (linha,) = bronze.linhas.values()
    assert linha["candidato"].source_url == "https://revista/a.pdf"


def test_erro_inesperado_num_candidato_nao_derruba_o_lote(tmp_path, pdf_minimo):
    fila = fila_com((cand("https://a/1.pdf"), 0.9), (cand("https://a/2.pdf"), 0.8))

    rotas = {"https://a/2.pdf": httpx.Response(200, content=pdf_minimo)}
    resumo, _ = rodar(fila, rotas, tmp_path, copia_pelo_doi=None,
                      pdf_da_pagina=None)  # a 1ª URL não tem rota: o MockTransport levanta KeyError
    assert resumo.contagens == {"gravados": 1}
    assert fila.linhas[1]["status"] == "pendente" and fila.linhas[1]["tentativas"] == 1
    assert fila.linhas[1]["motivo"] == "erro_inesperado: KeyError"
    assert any("erro_inesperado" in motivo for motivo in resumo.rejeicoes)
    for _ in range(2):  # limitado: depois de 3 tentativas sai da fila
        rodar(fila, rotas, tmp_path)
    assert fila.linhas[1]["status"] == "rejeitado"


def test_pagina_indisponivel_volta_para_a_fila_em_vez_de_rejeitar(tmp_path):
    from ingestao.fontes.pagina import PaginaIndisponivel

    fila = fila_com((cand("https://rev.br/artigo", pdf_pendente=True), 0.9))

    def pagina_fora_do_ar(url):
        raise PaginaIndisponivel("503")

    resumo, _ = rodar(fila, {}, tmp_path, pdf_da_pagina=pagina_fora_do_ar)
    assert fila.linhas[1]["status"] == "pendente" and fila.linhas[1]["tentativas"] == 1
    assert resumo.rejeicoes == {"fonte_indisponivel (vai tentar de novo)": 1}


def test_tema_do_comando_chega_ao_download(monkeypatch, tmp_path):
    """`baixar --tema X` filtrava só a busca: o download revezava entre todos os temas."""
    from argparse import Namespace
    from contextlib import nullcontext
    from types import SimpleNamespace

    from ingestao import cli, db

    recebidos = []
    monkeypatch.setattr(db, "conectar", lambda url: nullcontext())
    monkeypatch.setattr(db, "migrar", lambda conexao: None)
    monkeypatch.setattr(db, "obter_trava_download", lambda conexao: True)
    monkeypatch.setattr(db, "soltar_trava_download", lambda conexao: None)
    monkeypatch.setattr(db, "Execucao", lambda *a: nullcontext(SimpleNamespace(run_id="r", resumo=None)))
    monkeypatch.setattr(cli.Esteira, "reconciliar", lambda self: None)
    monkeypatch.setattr(download, "baixar_fila",
                        lambda *a, tema=None, **kw: recebidos.append(tema) or SimpleNamespace(como_dict=dict))
    cfg = cli.config.carregar()
    for tema in ("humor", None):
        cli._baixar(Namespace(tema=tema, consultas=cli.CONSULTAS, corte=None, limite=1), cfg)
    assert recebidos == ["humor", None]
