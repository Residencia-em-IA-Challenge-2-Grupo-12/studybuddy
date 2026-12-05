import httpx

from ingestao import bronze
from ingestao.ritmo import Espacador, espera_nova_tentativa


class Relogio:
    def __init__(self):
        self.agora = 100.0
        self.esperas = []

    def __call__(self):
        return self.agora

    def dormir(self, segundos):
        self.esperas.append(round(segundos, 3))
        self.agora += segundos


def espacador(padrao=1.0):
    relogio = Relogio()
    return Espacador(padrao, relogio=relogio, dormir=relogio.dormir), relogio


def test_primeira_requisicao_nao_espera():
    esp, relogio = espacador()
    esp.esperar("https://a.org/1")
    assert relogio.esperas == []


def test_mesmo_servidor_espera_o_intervalo():
    esp, relogio = espacador()
    esp.esperar("https://a.org/1")
    relogio.agora += 0.25
    esp.esperar("https://a.org/2")
    assert relogio.esperas == [0.75]


def test_servidores_diferentes_nao_esperam_um_pelo_outro():
    esp, relogio = espacador()
    esp.esperar("https://a.org/1")
    esp.esperar("https://b.org/1")
    assert relogio.esperas == []


def test_arxiv_tem_intervalo_de_3s_inclusive_subdominios():
    esp, relogio = espacador()
    esp.esperar("https://arxiv.org/pdf/1")
    esp.esperar("https://arxiv.org/pdf/2")
    esp.esperar("https://export.arxiv.org/api/query")
    esp.esperar("https://export.arxiv.org/api/query")
    assert relogio.esperas == [3.0, 3.0]
    assert esp.intervalo("notarxiv.org") == 1.0


def test_espera_nova_tentativa_respeita_retry_after():
    assert espera_nova_tentativa("7", 1, 2.0) == 7.0
    assert espera_nova_tentativa("9999", 1, 2.0) == 120.0  # teto
    assert espera_nova_tentativa(None, 3, 2.0) == 8.0  # 2, 4, 8...
    assert espera_nova_tentativa("Wed, 21 Oct 2026 07:28:00 GMT", 1, 2.0) == 2.0


def test_download_passa_pelo_espacador_em_toda_tentativa(pdf_minimo):
    esp, relogio = espacador()
    respostas = [httpx.Response(503, headers={"retry-after": "0"}), httpx.Response(200, content=pdf_minimo)]
    cliente = httpx.Client(transport=httpx.MockTransport(lambda r: respostas.pop(0)))
    bronze.baixar(cliente, "https://a.org/1.pdf", 10_000, espera_base=0, espacador=esp)
    assert relogio.esperas == [1.0]  # a nova tentativa ao mesmo servidor respeitou o intervalo


def test_semanticscholar_tem_intervalo_de_1_5s_e_as_demais_fontes_o_padrao():
    esp = Espacador(1.0)
    assert esp.intervalo("api.semanticscholar.org") == 1.5
    for host in ("www.ebi.ac.uk", "doaj.org", "api.unpaywall.org"):
        assert esp.intervalo(host) == 1.0
