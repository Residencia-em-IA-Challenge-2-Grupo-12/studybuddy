"""Integração com o Postgres. Roda só com INGESTAO_TEST_DATABASE_URL (make ingestao-test)."""

import os

import httpx
import pytest

from ingestao import bronze, db
from ingestao.bronze import Candidato

URL_TESTE = os.environ.get("INGESTAO_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL_TESTE, reason="sem INGESTAO_TEST_DATABASE_URL")


@pytest.fixture
def conexao():
    with db.conectar(URL_TESTE) as conexao:
        conexao.execute("TRUNCATE bronze.documentos_brutos, bronze.execucoes RESTART IDENTITY")
        yield conexao


def rodar(conexao, candidatos, rotas, **kw):
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: rotas[str(r.url)]))
    with db.Execucao(conexao, "teste") as execucao:
        resumo = bronze.ingerir(
            candidatos, db.RepositorioBronze(conexao), cliente, execucao.run_id, 10_000, log=lambda *_: None, **kw
        )
        execucao.resumo = resumo.como_dict()
    return resumo


def test_segunda_execucao_nao_cria_linhas(conexao, pdf_minimo):
    url = "https://a.org/1.pdf"
    candidatos = [
        Candidato(fonte="arxiv", source_url=url, doi="10.1/x", licenca="cc-by", metadados={"titulo": "T", "ano": 2020})
    ]
    rotas = {url: httpx.Response(200, content=pdf_minimo, headers={"content-type": "application/pdf"})}

    assert rodar(conexao, candidatos, rotas).contagens == {"gravados": 1}
    visto_1 = conexao.execute("SELECT last_seen_at FROM bronze.documentos_brutos").fetchone()[0]

    assert rodar(conexao, candidatos, rotas).contagens == {"ja_na_bronze": 1}
    assert rodar(conexao, candidatos, rotas, revisitar=True).contagens == {"ja_na_bronze": 1}

    repo = db.RepositorioBronze(conexao)
    assert repo.contagens() == {"linhas": 1, "pdfs_distintos": 1, "por_fonte": {"arxiv": 1}}
    pdf, sha, tamanho, visto_3 = conexao.execute(
        "SELECT pdf, content_sha256, tamanho_bytes, last_seen_at FROM bronze.documentos_brutos"
    ).fetchone()
    assert bytes(pdf) == pdf_minimo  # bronze guarda exatamente o que veio
    assert sha == bronze.sha256(pdf_minimo)
    assert tamanho == len(pdf_minimo)
    assert visto_3 > visto_1  # reencontro atualiza last_seen_at
    assert conexao.execute("SELECT metadados FROM bronze.documentos_brutos").fetchone()[0] == {"titulo": "T", "ano": 2020}


def test_execucao_registra_resumo(conexao, pdf_minimo):
    url = "https://a.org/html"
    rodar(conexao, [Candidato(fonte="arxiv", source_url=url, licenca="cc-by")], {url: httpx.Response(200, text="<html>")})
    status, resumo = conexao.execute("SELECT status, resumo FROM bronze.execucoes").fetchone()
    assert status == "concluida"
    assert resumo == {"contagens": {}, "rejeicoes": {"arquivo_invalido": 1}}


def test_conteudo_novo_na_mesma_url_vira_nova_linha(conexao, pdf_minimo):
    url = "https://a.org/1.pdf"
    candidatos = [Candidato(fonte="arxiv", source_url=url, licenca="cc-by")]
    rodar(conexao, candidatos, {url: httpx.Response(200, content=pdf_minimo)})
    resumo = rodar(conexao, candidatos, {url: httpx.Response(200, content=pdf_minimo + b"v2")}, revisitar=True)
    assert resumo.contagens == {"gravados": 1}
    assert db.RepositorioBronze(conexao).contagens()["linhas"] == 2
