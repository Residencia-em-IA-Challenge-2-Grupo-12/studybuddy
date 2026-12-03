import json

import httpx
import pytest

from ingestao import bronze
from ingestao.armazem import ArmazemPdf
from ingestao.bronze import Candidato, PdfBaixado, PdfInvalido


def cliente_falso(rotas):
    chamadas = []

    def responder(request):
        chamadas.append(str(request.url))
        resposta = rotas[str(request.url)]
        return resposta.pop(0) if isinstance(resposta, list) else resposta

    cliente = httpx.Client(transport=httpx.MockTransport(responder))
    cliente.chamadas = chamadas
    return cliente


def test_hash_estavel(pdf_minimo):
    assert bronze.sha256(pdf_minimo) == bronze.sha256(bytes(pdf_minimo))
    assert PdfBaixado(pdf_minimo, None, "https://a").sha256 == bronze.sha256(pdf_minimo)
    assert len(bronze.sha256(pdf_minimo)) == 64
    assert bronze.sha256(pdf_minimo) != bronze.sha256(pdf_minimo + b" ")


def test_valida_pdf_aceita_pdf(pdf_minimo):
    bronze.validar_pdf(pdf_minimo, "application/octet-stream", max_bytes=10_000)


@pytest.mark.parametrize("conteudo", [b"", b"<html>login</html>", b"PK\x03\x04zip", b"%PD"])
def test_valida_pdf_rejeita_nao_pdf(conteudo):
    with pytest.raises(PdfInvalido) as erro:
        bronze.validar_pdf(conteudo, "application/pdf", max_bytes=10_000)
    assert erro.value.motivo == "arquivo_invalido"
    assert not erro.value.transitorio


def test_valida_pdf_rejeita_acima_do_limite(pdf_minimo):
    with pytest.raises(PdfInvalido, match="maior que"):
        bronze.validar_pdf(pdf_minimo, "application/pdf", max_bytes=10)


def test_candidato_valida_campos():
    with pytest.raises(ValueError):
        Candidato(fonte="google", source_url="https://x.org/a.pdf")
    with pytest.raises(ValueError):
        Candidato(fonte="arxiv", source_url="ftp://x.org/a.pdf")
    with pytest.raises(ValueError):
        Candidato(fonte="arxiv", source_url="https://x.org/a.pdf", origem="outra")
    c = Candidato(fonte="doaj", source_url="https://x.org/a", metadados={"tema": "sono", "pdf_pendente": True})
    assert (c.tema, c.pdf_pendente) == ("sono", True)


def test_ler_candidatos(tmp_path):
    arquivo = tmp_path / "c.jsonl"
    arquivo.write_text(
        "# comentario\n\n" + json.dumps({"fonte": "curada", "source_url": "https://a.org/1.pdf", "origem": "curada"})
        + "\n", encoding="utf-8")
    assert list(bronze.ler_candidatos(arquivo)) == [
        Candidato(fonte="curada", source_url="https://a.org/1.pdf", origem="curada")]
    arquivo.write_text('{"fonte": "arxiv"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="c.jsonl:1"):
        list(bronze.ler_candidatos(arquivo))


def test_baixar_tenta_de_novo_em_429(pdf_minimo):
    url = "https://a.org/1.pdf"
    cliente = cliente_falso({url: [httpx.Response(429), httpx.Response(200, content=pdf_minimo)]})
    pdf = bronze.baixar(cliente, url, max_bytes=10_000, espera_base=0)
    assert (pdf.conteudo, pdf.url) == (pdf_minimo, url)
    assert len(cliente.chamadas) == 2


def test_baixar_404_e_definitivo_e_503_e_transitorio():
    url = "https://a.org/1.pdf"
    with pytest.raises(PdfInvalido) as erro:
        bronze.baixar(cliente_falso({url: httpx.Response(404)}), url, max_bytes=10_000)
    assert (erro.value.motivo, erro.value.transitorio) == ("http_erro", False)

    with pytest.raises(PdfInvalido) as erro:
        bronze.baixar(cliente_falso({url: httpx.Response(503)}), url, max_bytes=10_000, tentativas=1)
    assert erro.value.transitorio


def test_baixar_corta_pelo_content_length(pdf_minimo):
    url = "https://a.org/1.pdf"
    with pytest.raises(PdfInvalido, match="maior que"):
        bronze.baixar(cliente_falso({url: httpx.Response(200, content=pdf_minimo * 100)}), url,
                      max_bytes=len(pdf_minimo))


def test_armazem_enderecado_pelo_hash(tmp_path, pdf_minimo):
    armazem = ArmazemPdf(tmp_path)
    pdf = PdfBaixado(pdf_minimo, None, "https://a")
    relativo = armazem.salvar(pdf)
    assert relativo == f"{pdf.sha256[:2]}/{pdf.sha256}.pdf"
    assert armazem.ler(relativo) == pdf_minimo
    assert armazem.salvar(PdfBaixado(pdf_minimo, None, "https://outra")) == relativo  # mesmo conteúdo, mesmo arquivo
    assert len(list(tmp_path.rglob("*.pdf"))) == 1
    assert not list(tmp_path.rglob("*.tmp"))
