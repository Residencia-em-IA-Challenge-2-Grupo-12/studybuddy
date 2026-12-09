import json

import httpx
import pytest

from ingestao import config, dados
from ingestao.bronze import Candidato
from ingestao.databricks import Databricks, ErroDatabricks
from ingestao.tests.memoria import FilaMemoria

SHA = "ab" * 32


class WarehouseFalso:
    """SQL Statement Execution e Files API, com resultado em dois pedaços."""

    def __init__(self, colunas, paginas, arquivos=None):
        self.colunas, self.paginas, self.arquivos = colunas, paginas, arquivos or {}
        self.comandos = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        caminho = request.url.path
        if caminho.startswith("/api/2.0/fs/files"):
            conteudo = self.arquivos.get(caminho.removeprefix("/api/2.0/fs/files"))
            return httpx.Response(200, content=conteudo) if conteudo is not None else httpx.Response(404)
        if caminho == "/api/2.0/sql/statements":
            self.comandos.append(json.loads(request.content)["statement"])
            proximo = "/api/2.0/sql/statements/s1/result/chunks/1" if len(self.paginas) > 1 else None
            resultado = {"data_array": self.paginas[0], "next_chunk_internal_link": proximo}
            return httpx.Response(200, json={
                "statement_id": "s1", "status": {"state": "SUCCEEDED"},
                "manifest": {"schema": {"columns": [{"name": n} for n in self.colunas]}},
                "result": resultado,
            })
        if caminho == "/api/2.0/sql/statements/s1/result/chunks/1":
            return httpx.Response(200, json={"data_array": self.paginas[1]})
        return httpx.Response(404)


def dbx(falso):
    return Databricks(httpx.Client(transport=httpx.MockTransport(falso)), "https://dbc", "tok", "wh", "studybuddy",
                      espera_base=0)


def test_consultar_junta_os_pedacos_e_devolve_dicts():
    falso = WarehouseFalso(["tema", "n"], [[["sono", "3"], ["humor", None]], [["pausas", "1"]]])
    linhas = dados.consultar(dbx(falso), "SELECT tema, n FROM t")
    assert linhas == [{"tema": "sono", "n": "3"}, {"tema": "humor", "n": None}, {"tema": "pausas", "n": "1"}]


def test_consultar_resultado_vazio():
    falso = WarehouseFalso(["tema"], [[]])
    assert dados.consultar(dbx(falso), "SELECT tema FROM t") == []


def test_baixar_pdf_pelo_sha():
    falso = WarehouseFalso([], [[]], arquivos={f"/Volumes/studybuddy/bronze/pdfs/ab/{SHA}.pdf": b"%PDF-1"})
    assert dados.baixar_pdf(dbx(falso), SHA) == b"%PDF-1"


def test_reconciliar_marca_so_pendentes_que_o_databricks_ja_tem():
    falso = WarehouseFalso(["source_url", "doi"], [[
        ["https://a.org/1.pdf", "10.1/a"], ["https://b.org/2.pdf", None],
    ]])
    fila = FilaMemoria()
    fila.inserir([
        Candidato("openalex", "https://a.org/outra.pdf", doi="10.1/a"),   # mesmo DOI, outra URL
        Candidato("doaj", "https://b.org/2.pdf"),                           # mesma URL
        Candidato("doaj", "https://c.org/3.pdf", doi="10.1/c"),             # novo
    ], "sono")
    resumo = dados.reconciliar(fila, dbx(falso), log=lambda *_: None)
    assert resumo == {"no_databricks": 2, "marcados": 2}
    assert [l["status"] for l in fila.linhas.values()] == ["baixado", "baixado", "pendente"]
    assert fila.linhas[1]["motivo"] == "ja_no_databricks"
    assert "lower(doi)" in falso.comandos[0] and "`studybuddy`.`bronze`.documentos_brutos" in falso.comandos[0]


def test_conectar_sem_credenciais_falha_sem_vazar_nada(monkeypatch):
    for nome in ("DATABRICKS_HOST", "DATABRICKS_TOKEN", "DATABRICKS_WAREHOUSE_ID"):
        monkeypatch.setenv(nome, "")
    cfg = config.carregar()
    with pytest.raises(ErroDatabricks, match="configure DATABRICKS_HOST"):
        with dados.conectar(cfg):
            pass
