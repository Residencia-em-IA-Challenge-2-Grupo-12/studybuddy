"""Integração com o Postgres. Roda só com INGESTAO_TEST_DATABASE_URL (make ingestao-test)."""

import os

import httpx
import pytest

from ingestao import busca, db, download
from ingestao.armazem import ArmazemPdf
from ingestao.bronze import Candidato
from ingestao.ritmo import Espacador

URL_TESTE = os.environ.get("INGESTAO_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL_TESTE, reason="sem INGESTAO_TEST_DATABASE_URL")
if URL_TESTE and not URL_TESTE.split("?")[0].rstrip("/").endswith("_test"):
    raise RuntimeError("INGESTAO_TEST_DATABASE_URL deve apontar para um banco *_test: os testes dão TRUNCATE nele")


@pytest.fixture
def conexao():
    with db.conectar(URL_TESTE) as conexao:
        db.migrar(conexao)
        db.migrar(conexao)  # migrar de novo não muda nada
        conexao.execute(
            "TRUNCATE bronze.documentos_brutos, bronze.candidatos, bronze.cursores, bronze.execucoes RESTART IDENTITY"
        )
        yield conexao


def cand(url, doi=None, **meta):
    return Candidato(fonte="openalex", source_url=url, doi=doi, licenca="cc-by",
                     metadados={"titulo": "T", "tema": "sono", **meta})


def test_fila_ignora_url_e_doi_repetidos(conexao):
    fila = db.RepositorioCandidatos(conexao)
    assert fila.inserir([cand("https://a/1", "10.1/a"), cand("https://a/2", "10.1/b")], "sono") == 2
    assert fila.inserir([cand("https://a/1"), cand("https://b/9", "10.1/a"), cand("https://a/3")], "sono") == 1
    assert fila.contar("sono", 0.5) == (3, 0)


def test_notas_cursor_e_ordem_da_fila(conexao):
    fila = db.RepositorioCandidatos(conexao)
    fila.inserir([cand("https://a/1"), cand("https://a/2"), cand("https://a/3")], "sono")
    pendentes = fila.sem_nota("sono")
    fila.salvar_notas([(pendentes[0][0], 0.6), (pendentes[1][0], 0.2), (pendentes[2][0], 0.9)])
    assert fila.sem_nota("sono") == []
    assert fila.contar("sono", 0.5) == (3, 2)
    assert [c.source_url for _, c in fila.proximos(0.5, 10)] == ["https://a/3", "https://a/1"]

    assert fila.cursor("openalex", "sono", "t") == db.Cursor()
    fila.salvar_cursor("openalex", "sono", "t", "c2")
    fila.salvar_cursor("openalex", "sono", "t", None)
    assert fila.cursor("openalex", "sono", "t") == db.Cursor(None, True)


def test_transitorio_volta_para_a_fila(conexao):
    fila = db.RepositorioCandidatos(conexao)
    fila.inserir([cand("https://a/1")], "sono")
    (i, _), = fila.sem_nota("sono")
    fila.salvar_notas([(i, 0.9)])
    for esperado in ["pendente", "pendente", "rejeitado"]:
        fila.marcar(i, "transitorio", "http_erro: status 503")
        assert conexao.execute("SELECT status FROM bronze.candidatos").fetchone()[0] == esperado


def test_coleta_e_download_de_ponta_a_ponta(conexao, tmp_path, pdf_minimo):
    tema = busca.Tema(id="sono", nome="sono", meta=2, termos=["t"], fontes=["openalex"])
    paginas = [[cand("https://a/1.pdf"), cand("https://a/2.pdf")], [cand("https://a/3.pdf")]]

    def paginador(termo, tema_id, cursor):
        i = int(cursor or 0)
        return paginas[i], (str(i + 1) if i + 1 < len(paginas) else None)

    fila = db.RepositorioCandidatos(conexao)
    with db.Execucao(conexao, "buscar") as execucao:
        busca.coletar([tema], {"openalex": paginador}, fila, lambda t, cs: [0.9] * len(cs), corte=0.5,
                      run_id=execucao.run_id, log=lambda *_: None)
    assert fila.contar("sono", 0.5) == (2, 2)

    rotas = {f"https://a/{i}.pdf": httpx.Response(200, content=pdf_minimo + bytes([i])) for i in (1, 2)}
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: rotas[str(r.url)]))
    for _ in range(2):  # a segunda vez não tem o que baixar
        with db.Execucao(conexao, "baixar") as execucao:
            resumo = download.baixar_fila(
                fila, db.RepositorioBronze(conexao), ArmazemPdf(tmp_path), cliente, execucao.run_id, corte=0.5,
                max_bytes=10_000, espacador=Espacador(0), log=lambda *_: None)
            execucao.resumo = resumo.como_dict()

    bronze = db.RepositorioBronze(conexao).contagens()
    assert (bronze["linhas"], bronze["pdfs_distintos"]) == (2, 2)
    caminho, pdf, metadados = conexao.execute(
        "SELECT caminho, pdf, metadados FROM bronze.documentos_brutos ORDER BY id LIMIT 1").fetchone()
    assert pdf is None and (tmp_path / caminho).is_file()
    assert metadados["titulo"] == "T"
    assert [r[0] for r in conexao.execute("SELECT resumo FROM bronze.execucoes ORDER BY iniciada_em")][-1] == \
        {"contagens": {}, "rejeicoes": {}}

    relatorio = db.relatorio(conexao, 0.5)
    assert relatorio["por_tema"]["sono"] == {"candidatos": 2, "avaliados": 2, "sem_nota": 0, "relevantes": 2,
                                             "baixados": 2, "rejeitados": 0, "na_fila": 0}
    assert relatorio["notas_de_relevancia"] == {"0.9": 2}


def test_sincronizar_envia_so_o_que_falta(conexao, tmp_path, pdf_minimo):
    from ingestao import databricks
    from ingestao.bronze import PdfBaixado
    from ingestao.tests.test_databricks import DatabricksFalso, dbx

    armazem = ArmazemPdf(tmp_path)
    bronze = db.RepositorioBronze(conexao)
    with db.Execucao(conexao, "teste") as execucao:
        for i in range(3):
            pdf = PdfBaixado(pdf_minimo + bytes([i]), "application/pdf", f"https://a/{i}.pdf")
            bronze.gravar(cand(f"https://a/{i}.pdf"), pdf, execucao.run_id, caminho=armazem.salvar(pdf))

    falso = DatabricksFalso(estados=["SUCCEEDED"] * 20)
    assert databricks.sincronizar(conexao, armazem, dbx(falso), lote=2, log=lambda *_: None) == {"enviados": 3}
    pdfs = [p for p in falso.arquivos if p.endswith(".pdf")]
    assert len(pdfs) == 3 and all(falso.arquivos[p].startswith(b"%PDF") for p in pdfs)
    assert sum(c.strip().startswith("MERGE") for c in falso.comandos) == 2  # lotes de 2 + 1

    assert databricks.sincronizar(conexao, armazem, dbx(falso), lote=2, log=lambda *_: None) == {"enviados": 0}
    assert conexao.execute(
        "SELECT count(*) FROM bronze.documentos_brutos WHERE sincronizado_em IS NULL").fetchone()[0] == 0


def test_fila_alterna_entre_temas_e_exclui_hosts(conexao):
    fila = db.RepositorioCandidatos(conexao)
    fila.inserir([cand(f"https://a/sono{i}") for i in range(3)], "sono")
    fila.inserir([cand(f"https://a/humor{i}") for i in range(2)], "humor")
    fila.inserir([cand("https://europepmc.org/articles/PMC1")], "humor")
    for tema, nota in [("sono", 0.9), ("humor", 0.7)]:
        fila.salvar_notas([(i, nota) for i, _ in fila.sem_nota(tema)])
    urls = [c.source_url for _, c in fila.proximos(0.5, 4, excluir_hosts=("europepmc.org",))]
    assert urls == ["https://a/sono0", "https://a/humor0", "https://a/sono1", "https://a/humor1"]
    so_humor = [c.source_url for _, c in fila.proximos(0.5, 4, excluir_hosts=("europepmc.org",), tema="humor")]
    assert so_humor == ["https://a/humor0", "https://a/humor1"]


def test_marcar_ja_coletados_por_url_ou_doi(conexao):
    fila = db.RepositorioCandidatos(conexao)
    fila.inserir([cand("https://a.org/1.pdf", "10.1/a"), cand("https://b.org/2.pdf"),
                  cand("https://c.org/3.pdf", "10.1/c")], "sono")
    assert fila.marcar_ja_coletados(["https://b.org/2.pdf"], ["10.1/a"]) == 2
    assert fila.marcar_ja_coletados(["https://b.org/2.pdf"], ["10.1/a"]) == 0  # só pendentes
    status = dict(conexao.execute("SELECT source_url, status FROM bronze.candidatos").fetchall())
    assert status == {"https://a.org/1.pdf": "baixado", "https://b.org/2.pdf": "baixado",
                      "https://c.org/3.pdf": "pendente"}


def test_interrupcao_nao_e_falha(conexao):
    with pytest.raises(KeyboardInterrupt):
        with db.Execucao(conexao, "baixar"):
            raise KeyboardInterrupt
    with pytest.raises(RuntimeError):
        with db.Execucao(conexao, "baixar"):
            raise RuntimeError("x")
    status = [s for (s,) in conexao.execute("SELECT status FROM bronze.execucoes ORDER BY iniciada_em")]
    assert status == ["interrompida", "falhou"]


def test_sincronizar_ignora_pdf_que_sumiu_do_disco(conexao, tmp_path, pdf_minimo):
    from ingestao import databricks
    from ingestao.bronze import PdfBaixado
    from ingestao.tests.test_databricks import DatabricksFalso, dbx

    armazem = ArmazemPdf(tmp_path)
    bronze = db.RepositorioBronze(conexao)
    caminhos = []
    with db.Execucao(conexao, "teste") as execucao:
        for i in range(2):
            pdf = PdfBaixado(pdf_minimo + bytes([i]), "application/pdf", f"https://a/{i}.pdf")
            caminhos.append(armazem.salvar(pdf))
            bronze.gravar(cand(f"https://a/{i}.pdf"), pdf, execucao.run_id, caminho=caminhos[-1])
    (tmp_path / caminhos[0]).unlink()  # o primeiro sumiu

    falso = DatabricksFalso(estados=["SUCCEEDED"] * 20)
    resultado = databricks.sincronizar(conexao, armazem, dbx(falso), lote=2, log=lambda *_: None)
    assert resultado == {"enviados": 1, "ignorados": 1}  # não trava nem repete em laço
    assert conexao.execute(
        "SELECT count(*) FROM bronze.documentos_brutos WHERE sincronizado_em IS NULL").fetchone()[0] == 1


def test_migrar_registra_e_so_aplica_o_novo(conexao, tmp_path):
    aplicadas = {a for (a,) in conexao.execute("SELECT arquivo FROM bronze.migracoes").fetchall()}
    assert {"001_schema.sql", "007_status_interrompida.sql"} <= aplicadas
    (tmp_path / "999_teste.sql").write_text("CREATE TABLE IF NOT EXISTS bronze.so_um_teste (x int);")
    db.migrar(conexao, tmp_path)
    db.migrar(conexao, tmp_path)  # a segunda não reaplica
    assert conexao.execute("SELECT count(*) FROM bronze.migracoes WHERE arquivo = '999_teste.sql'").fetchone()[0] == 1
    conexao.execute("DROP TABLE bronze.so_um_teste")
    conexao.execute("DELETE FROM bronze.migracoes WHERE arquivo = '999_teste.sql'")


def test_um_download_por_vez_no_banco(conexao):
    com_outra_sessao = db.conectar(URL_TESTE)
    try:
        assert db.obter_trava_download(conexao) is True
        assert db.obter_trava_download(com_outra_sessao) is False  # outro processo é recusado
        db.soltar_trava_download(conexao)
        assert db.obter_trava_download(com_outra_sessao) is True
    finally:
        com_outra_sessao.close()


def test_curada_nao_se_perde_quando_ja_havia_o_automatico(conexao):
    fila = db.RepositorioCandidatos(conexao)
    fila.inserir([cand("https://a.org/1.pdf", "10.1/abc")], "sono")
    curado = Candidato(fonte="curada", source_url="https://b.org/outra.pdf", doi="10.1/ABC", origem="curada")
    assert fila.inserir([curado], "sono") == 0  # mesmo DOI (caixa diferente): não entra de novo
    (origem,) = conexao.execute("SELECT origem FROM bronze.candidatos").fetchone()
    assert origem == "curada"


def test_relatorio_conta_candidatos_sem_nota(conexao):
    fila = db.RepositorioCandidatos(conexao)
    fila.inserir([cand("https://a.org/1.pdf"), cand("https://a.org/2.pdf")], "sono")
    fila.salvar_notas([(1, 0.9)])
    rel = db.relatorio(conexao, 0.6)
    assert rel["por_tema"]["sono"]["sem_nota"] == 1 and rel["sem_nota_total"] == 1
