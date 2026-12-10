"""Métricas de produto ([11.4]): depois da jornada, o resumo mostra os números de M-01, M-02, M-P01, M-P02, M-04."""

from __future__ import annotations

from datetime import date, time

from test_jornada import SEMANA, jornada  # noqa: F401  (fixture)
from test_multimodal_rotas import _pdf_com_n_paginas

from app.modules.agentes.contratos import BlocoEstudo
from app.modules.conta.termo import TERMO_VERSAO
from app.modules.estudante.modelos import HorarioSono
from app.modules.metricas.service import bloco_no_pico, bloco_no_sono


def _cadastrar(client, email):
    r = client.post("/conta/cadastro", json={"email": email, "senha": "senha-bem-longa-3", "nome": "Caio",
                                             "consentimento": True, "termo_versao": TERMO_VERSAO})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_resumo_depois_da_jornada_mostra_os_numeros(jornada):  # noqa: F811
    client, _, _ = jornada
    h = _cadastrar(client, "caio@exemplo.org")
    client.post("/fluxo/contexto", headers=h, json={
        "cronotipo": "matutino", "sono": {"inicio": "23:00", "fim": "07:00"}, "semana_inicio": SEMANA.isoformat()})
    client.post("/fluxo/materiais", headers=h, json={"materiais": [
        {"id": "m-calc", "disciplina": "Cálculo", "titulo": "Integrais", "carga": "alta", "horas_estimadas": 3,
         "dificuldade": 4}]})

    # M-P02: a web avisa que mostrou o check-in; o estudante responde
    assert client.post("/metricas/eventos", headers=h, json={"nome": "checkin_exibido"}).status_code == 204
    assert client.post("/fluxo/checkin", headers=h, json={"horas_sono": 7.5, "estresse": 2, "humor": 4, "qualidade_sono": 4, "fadiga": 2}).status_code == 200
    assert client.post("/metricas/eventos", headers=h, json={"nome": "qualquer_coisa"}).status_code == 422

    # M-04: o tempo do upload é registrado pela própria rota
    r = client.post("/multimodal/extrair", headers=h,
                    files={"arquivo": ("ementa.pdf", _pdf_com_n_paginas(1, "Derivadas"), "application/pdf")})
    assert r.status_code == 200, r.text

    # M-01: plano confirmado e um bloco marcado como feito
    plano = client.post("/fluxo/plano", headers=h, json={"semana_inicio": SEMANA.isoformat()}).json()
    assert plano["aprovado"]
    assert client.post("/fluxo/confirmar", headers=h, json={"proposta": plano["proposta"]}).status_code == 200
    bloco = plano["proposta"]["blocos"][0]
    r = client.post("/metricas/sessoes", headers=h, json={
        "material_id": bloco["material_id"], "dia": bloco["dia"], "minutos_estudados": bloco["foco_min"],
        "bloco_id": bloco["id"]})
    assert r.status_code == 201, r.text

    resumo = client.get("/metricas/resumo", headers=h).json()
    blocos = plano["proposta"]["blocos"]
    assert resumo["sessoes"] == {"planejadas": len(blocos), "concluidas": 1,
                                 "taxa_conclusao": round(1 / len(blocos), 4)}
    densos = [b for b in blocos if b["carga"] == "alta"]
    assert resumo["cronotipo"]["cronotipo"] == "matutino" and resumo["cronotipo"]["pico"] == "08:00-11:00"
    assert resumo["cronotipo"]["blocos_densos"] == len(densos) > 0
    assert 0 <= resumo["cronotipo"]["densos_no_pico"] <= len(densos)
    assert resumo["sono"] == {"janela_sono": "23:00-07:00", "blocos_no_sono": 0}  # o Validation garante
    assert resumo["checkins"] == {"exibidos": 1, "enviados": 1, "taxa_resposta": 1.0}
    assert resumo["uploads"]["quantidade"] == 1 and resumo["uploads"]["media_s"] is not None

    # Os números são do estudante da sessão: outro estudante começa do zero
    outro = client.get("/metricas/resumo", headers=_cadastrar(client, "dora@exemplo.org")).json()
    assert outro["sessoes"]["planejadas"] == 0 and outro["checkins"]["exibidos"] == 0
    assert outro["uploads"] == {"quantidade": 0, "media_s": None, "maximo_s": None}


def _bloco(inicio: time, fim: time) -> BlocoEstudo:
    return BlocoEstudo(id="b", dia=date(2026, 12, 1), inicio=inicio, fim=fim, disciplina="X", material_id="m",
                       carga="alta", tecnica="pomodoro", foco_min=25, pausa_min=5)


def test_sono_que_cruza_a_meia_noite():
    sono = HorarioSono(inicio=time(23, 0), fim=time(7, 0))
    assert bloco_no_sono(_bloco(time(6, 30), time(7, 30)), sono)
    assert bloco_no_sono(_bloco(time(22, 40), time(23, 5)), sono)
    assert not bloco_no_sono(_bloco(time(7, 0), time(8, 0)), sono)
    assert not bloco_no_sono(_bloco(time(22, 0), time(23, 0)), sono)


def test_bloco_no_pico_conta_quando_cruza_a_janela():
    pico = (time(8, 0), time(11, 0))
    assert bloco_no_pico(_bloco(time(10, 30), time(11, 30)), pico)
    assert not bloco_no_pico(_bloco(time(11, 0), time(12, 0)), pico)
