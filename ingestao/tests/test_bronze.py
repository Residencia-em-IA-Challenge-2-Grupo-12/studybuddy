import json

import httpx
import pytest

from ingestao import bronze
from ingestao.bronze import Candidato, PdfBaixado, PdfInvalido


class RepoMemoria:
    """Repositório em memória com a mesma regra do UNIQUE (source_url, content_sha256)."""

    def __init__(self):
        self.linhas: dict[tuple[str, str], dict] = {}
        self.tocadas: list[str] = []

    def url_conhecida(self, source_url):
        return any(url == source_url for url, _ in self.linhas)

    def tocar_url(self, source_url):
        self.tocadas.append(source_url)

    def gravar(self, candidato, pdf, run_id):
        chave = (candidato.source_url, pdf.sha256)
        if chave in self.linhas:
            return False
        self.linhas[chave] = {"run_id": run_id, "tamanho": len(pdf.conteudo)}
        return True


def cliente_falso(rotas: dict[str, httpx.Response | list[httpx.Response]]):
    chamadas: list[str] = []

    def responder(request: httpx.Request):
        url = str(request.url)
        chamadas.append(url)
        resposta = rotas[url]
        return resposta.pop(0) if isinstance(resposta, list) else resposta

    cliente = httpx.Client(transport=httpx.MockTransport(responder))
    cliente.chamadas = chamadas
    return cliente


def cand(url, **extra):
    return Candidato(fonte="openalex", source_url=url, licenca="cc-by", **extra)


def test_hash_estavel(pdf_minimo):
    assert bronze.sha256(pdf_minimo) == bronze.sha256(bytes(pdf_minimo))
    assert PdfBaixado(pdf_minimo, None).sha256 == bronze.sha256(pdf_minimo)
    assert len(bronze.sha256(pdf_minimo)) == 64
    assert bronze.sha256(pdf_minimo) != bronze.sha256(pdf_minimo + b" ")


def test_valida_pdf_aceita_pdf(pdf_minimo):
    bronze.validar_pdf(pdf_minimo, "application/octet-stream", max_bytes=10_000)


@pytest.mark.parametrize(
    "conteudo",
    [b"", b"<html>login</html>", b"PK\x03\x04zip", b"%PD"],
)
def test_valida_pdf_rejeita_nao_pdf(conteudo):
    with pytest.raises(PdfInvalido) as erro:
        bronze.validar_pdf(conteudo, "application/pdf", max_bytes=10_000)
    assert erro.value.motivo == "arquivo_invalido"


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


def test_ler_candidatos(tmp_path):
    arquivo = tmp_path / "c.jsonl"
    arquivo.write_text(
        "# comentario\n\n"
        + json.dumps({"fonte": "arxiv", "source_url": "https://a.org/1.pdf", "licenca": "cc-by"})
        + "\n",
        encoding="utf-8",
    )
    assert list(bronze.ler_candidatos(arquivo)) == [
        Candidato(fonte="arxiv", source_url="https://a.org/1.pdf", licenca="cc-by")
    ]
    arquivo.write_text('{"fonte": "arxiv"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="c.jsonl:1"):
        list(bronze.ler_candidatos(arquivo))


def test_baixar_tenta_de_novo_em_429(pdf_minimo):
    url = "https://a.org/1.pdf"
    cliente = cliente_falso({url: [httpx.Response(429), httpx.Response(200, content=pdf_minimo)]})
    pdf = bronze.baixar(cliente, url, max_bytes=10_000, espera_base=0)
    assert pdf.conteudo == pdf_minimo
    assert len(cliente.chamadas) == 2


def test_baixar_rejeita_404():
    url = "https://a.org/1.pdf"
    with pytest.raises(PdfInvalido) as erro:
        bronze.baixar(cliente_falso({url: httpx.Response(404)}), url, max_bytes=10_000)
    assert erro.value.motivo == "http_erro"


def test_baixar_corta_pelo_content_length(pdf_minimo):
    url = "https://a.org/1.pdf"
    resposta = httpx.Response(200, content=pdf_minimo * 100)
    with pytest.raises(PdfInvalido, match="maior que"):
        bronze.baixar(cliente_falso({url: resposta}), url, max_bytes=len(pdf_minimo))


def test_ingerir_e_idempotente(pdf_minimo):
    urls = ["https://a.org/1.pdf", "https://a.org/2.pdf"]
    rotas = {urls[0]: httpx.Response(200, content=pdf_minimo), urls[1]: httpx.Response(200, content=pdf_minimo + b"2")}
    repo = RepoMemoria()

    primeira = bronze.ingerir([cand(u) for u in urls], repo, cliente_falso(rotas), "run-1", 10_000, log=lambda *_: None)
    assert primeira.contagens == {"gravados": 2}

    cliente = cliente_falso(rotas)
    segunda = bronze.ingerir([cand(u) for u in urls], repo, cliente, "run-2", 10_000, log=lambda *_: None)
    assert segunda.contagens == {"ja_na_bronze": 2}
    assert cliente.chamadas == []  # não baixa de novo
    assert repo.tocadas == urls  # mas registra o reencontro
    assert len(repo.linhas) == 2


def test_ingerir_revisitar_nao_duplica_mesmo_conteudo(pdf_minimo):
    url = "https://a.org/1.pdf"
    rotas = {url: httpx.Response(200, content=pdf_minimo)}
    repo = RepoMemoria()
    bronze.ingerir([cand(url)], repo, cliente_falso(rotas), "run-1", 10_000, log=lambda *_: None)
    resumo = bronze.ingerir([cand(url)], repo, cliente_falso(rotas), "run-2", 10_000, revisitar=True, log=lambda *_: None)
    assert resumo.contagens == {"ja_na_bronze": 1}
    assert len(repo.linhas) == 1


def test_ingerir_registra_rejeicoes_por_motivo(pdf_minimo):
    rotas = {
        "https://a.org/html": httpx.Response(200, content=b"<html></html>", headers={"content-type": "text/html"}),
        "https://a.org/404": httpx.Response(404),
        "https://a.org/ok": httpx.Response(200, content=pdf_minimo),
    }
    candidatos = [
        cand("https://a.org/html"),
        cand("https://a.org/404"),
        Candidato(fonte="openalex", source_url="https://a.org/sem-licenca"),
        cand("https://a.org/ok"),
        cand("https://a.org/ok"),
    ]
    resumo = bronze.ingerir(candidatos, RepoMemoria(), cliente_falso(rotas), "run", 10_000, log=lambda *_: None)
    assert resumo.rejeicoes == {"arquivo_invalido": 1, "http_erro": 1, "sem_licenca": 1}
    assert resumo.contagens == {"gravados": 1, "repetido_na_lista": 1}


def test_curada_nao_exige_licenca(pdf_minimo):
    url = "https://a.org/curada.pdf"
    candidato = Candidato(fonte="curada", source_url=url, origem="curada")
    resumo = bronze.ingerir(
        [candidato], RepoMemoria(), cliente_falso({url: httpx.Response(200, content=pdf_minimo)}), "r", 10_000,
        log=lambda *_: None,
    )
    assert resumo.contagens == {"gravados": 1}


def test_ingerir_respeita_limite(pdf_minimo):
    urls = [f"https://a.org/{i}.pdf" for i in range(5)]
    rotas = {u: httpx.Response(200, content=pdf_minimo + u.encode()) for u in urls}
    cliente = cliente_falso(rotas)
    repo = RepoMemoria()
    resumo = bronze.ingerir([cand(u) for u in urls], repo, cliente, "r", 10_000, limite=2, log=lambda *_: None)
    assert resumo.contagens == {"gravados": 2}
    assert len(cliente.chamadas) == 2
    # repetir com o mesmo limite trabalha sobre os mesmos candidatos: nada novo
    resumo = bronze.ingerir([cand(u) for u in urls], repo, cliente, "r", 10_000, limite=2, log=lambda *_: None)
    assert resumo.contagens == {"ja_na_bronze": 2}
    assert len(cliente.chamadas) == 2
