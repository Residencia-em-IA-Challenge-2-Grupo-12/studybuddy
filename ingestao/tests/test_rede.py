import httpx
import pytest

from ingestao import rede
from ingestao.bronze import PdfInvalido, baixar
from ingestao.fontes.base import ClienteFonte, ErroFonte


def cliente(rotas):
    def responder(request):
        resposta = rotas[str(request.url)]
        return resposta(request) if callable(resposta) else resposta
    return httpx.Client(transport=httpx.MockTransport(responder))


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x", "http://10.0.0.5/x", "http://169.254.169.254/latest", "http://[::1]/x",
    "http://192.168.1.10:5432/", "ftp://exemplo.org/a.pdf", "file:///etc/passwd", "http:///sem-host",
])
def test_destinos_nao_publicos_sao_recusados(url):
    with pytest.raises(rede.DestinoBloqueado):
        rede.conferir(url)


def test_nome_que_resolve_para_ip_interno_e_recusado(monkeypatch):
    monkeypatch.setattr(rede, "_resolver", lambda host: ["10.1.2.3"])
    with pytest.raises(rede.DestinoBloqueado):
        rede.conferir("https://parece-publico.org/a.pdf")


def test_host_que_nao_resolve_passa_e_falha_na_conexao(monkeypatch):
    def sem_dns(host):
        raise OSError("sem dns")
    monkeypatch.setattr(rede, "_resolver", sem_dns)
    rede.conferir("https://nao-existe.invalid/a.pdf")


def test_redirect_para_endereco_interno_e_barrado_no_salto():
    http = cliente({"https://a.org/1.pdf": httpx.Response(302, headers={"location": "http://127.0.0.1:5432/"})})
    with pytest.raises(PdfInvalido) as erro:
        baixar(http, "https://a.org/1.pdf", max_bytes=1000, tentativas=1)
    assert erro.value.motivo == "destino_bloqueado" and not erro.value.transitorio


def test_redirect_valido_e_seguido(pdf_minimo):
    http = cliente({
        "https://a.org/1.pdf": httpx.Response(302, headers={"location": "/final.pdf"}),
        "https://a.org/final.pdf": httpx.Response(200, content=pdf_minimo),
    })
    pdf = baixar(http, "https://a.org/1.pdf", max_bytes=10_000)
    assert pdf.conteudo == pdf_minimo and pdf.url == "https://a.org/1.pdf"


def test_laco_de_redirects_tem_limite():
    http = cliente({"https://a.org/1.pdf": httpx.Response(302, headers={"location": "https://a.org/1.pdf"})})
    with pytest.raises(PdfInvalido) as erro:
        baixar(http, "https://a.org/1.pdf", max_bytes=1000, tentativas=1)
    assert erro.value.motivo == "destino_bloqueado"


def test_clientefonte_corta_pagina_grande_sem_carregar_tudo():
    http = ClienteFonte(cliente({"https://a.org/p": httpx.Response(200, content=b"x" * 5000)}), intervalo=0)
    resposta = http.get("https://a.org/p", max_bytes=1000, truncar=True)
    assert len(resposta.content) == 1000


def test_clientefonte_sem_truncar_recusa_resposta_grande():
    http = ClienteFonte(cliente({"https://a.org/p": httpx.Response(200, content=b"x" * 5000)}), intervalo=0)
    with pytest.raises(ErroFonte, match="maior que"):
        http.get("https://a.org/p", max_bytes=1000)


def test_clientefonte_recusa_redirect_para_rede_interna():
    http = ClienteFonte(cliente({"https://a.org/p": httpx.Response(302, headers={"location": "http://10.0.0.7/"})}),
                        intervalo=0)
    with pytest.raises(ErroFonte, match="não público"):
        http.get("https://a.org/p")
