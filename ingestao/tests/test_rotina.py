from datetime import datetime

from ingestao.rotina import Ritmo, ate_amanha, rodar


class Mundo:
    def __init__(self, fila=10_000, hoje=0):
        self.fila = fila
        self.hoje = hoje
        self.coletas = []
        self.downloads = []
        self.sonos = []

    def coletar(self, max_paginas):
        self.coletas.append(max_paginas)
        return {"paginas": max_paginas}

    def baixar(self, limite):
        n = min(limite, self.fila)
        self.fila -= n
        self.hoje += n
        self.downloads.append(n)
        return {"contagens": {"gravados": n}, "rejeicoes": {}}

    def rodar(self, ritmo, rodadas):
        rodar(ritmo, self.coletar, self.baixar, lambda: self.hoje, rodadas=rodadas, dormir=self.sonos.append,
              agora=lambda: datetime(2026, 12, 2, 10, 0), sortear=lambda a, b: a, log=lambda *_: None)


RITMO = Ritmo(paginas_por_rodada=5, downloads_por_rodada=120, lote=50, pausa_curta=(60, 180),
              pausa_longa=(3600, 7200), max_downloads_dia=1000)


def test_rodada_em_lotes_com_pausa_curta_e_longa():
    mundo = Mundo()
    mundo.rodar(RITMO, rodadas=2)
    assert mundo.coletas == [5, 5]
    assert mundo.downloads == [50, 50, 20, 50, 50, 20]
    assert mundo.sonos == [60, 60, 3600, 60, 60]  # curtas entre lotes, longa entre rodadas


def test_fila_vazia_encerra_a_rodada_cedo():
    mundo = Mundo(fila=30)
    mundo.rodar(RITMO, rodadas=1)
    assert mundo.downloads == [30]
    assert mundo.sonos == []


def test_teto_diario_dorme_ate_amanha():
    mundo = Mundo(hoje=980)
    mundo.rodar(RITMO, rodadas=1)
    assert mundo.downloads == [20]
    assert mundo.sonos == [60, ate_amanha(datetime(2026, 12, 2, 10, 0))]


def test_ate_amanha():
    assert ate_amanha(datetime(2026, 12, 2, 23, 0)) == 3900  # 00:05 do dia seguinte


def test_erro_numa_rodada_nao_derruba_a_rotina():
    mundo = Mundo()
    chamadas = []

    def coletar_quebrado(max_paginas):
        chamadas.append(max_paginas)
        if len(chamadas) == 1:
            raise RuntimeError("API fora do ar")
        return {}

    logs = []
    rodar(RITMO, coletar_quebrado, mundo.baixar, lambda: mundo.hoje, rodadas=2, dormir=mundo.sonos.append,
          agora=lambda: datetime(2026, 12, 2, 10, 0), sortear=lambda a, b: a, log=logs.append)
    assert len(chamadas) == 2
    assert any("API fora do ar" in linha for linha in logs)
    assert mundo.downloads == [50, 50, 20]  # a segunda rodada baixou normalmente


def test_erro_fatal_sai_em_vez_de_repetir_rodadas_falhando():
    import pytest

    class ConexaoPerdida(Exception):
        pass

    def coletar(max_paginas):
        raise ConexaoPerdida("banco caiu")

    with pytest.raises(ConexaoPerdida):
        rodar(Ritmo(), coletar, lambda n: {}, lambda: 0, rodadas=3, dormir=lambda s: None,
              log=lambda *_: None, fatais=(ConexaoPerdida,))


def test_outros_erros_so_registram_e_seguem():
    logs = []

    def coletar(max_paginas):
        raise RuntimeError("falha qualquer")

    rodar(Ritmo(), coletar, lambda n: {}, lambda: 0, rodadas=2, dormir=lambda s: None, log=logs.append,
          fatais=(KeyError,))
    assert sum("rodada falhou" in l for l in logs) == 2


def test_depois_do_teto_diario_nao_soma_a_pausa_longa():
    mundo = Mundo(hoje=1000)  # teto do dia já batido
    mundo.rodar(RITMO, rodadas=2)
    assert all(s != 3600 for s in mundo.sonos)  # dormiu até amanhã, sem a pausa longa por cima
