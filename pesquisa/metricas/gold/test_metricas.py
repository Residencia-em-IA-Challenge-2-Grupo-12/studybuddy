from metricas.gold.metricas import avaliar_linha, carregar_perguntas, percentil, primeira_busca, resumir

RECUSA = "Não encontrei informações suficientes na base de conhecimento para responder a essa pergunta."


def _rec(consulta, artigo, tema, dist=0.8):
    return {"consulta": consulta, "dist": dist, "artigo_id": artigo, "tema": tema, "titulo": "t", "texto": "x"}


def _linha(**kw):
    base = {"id": "t01", "pipeline": "classico", "temas": ["sono"], "fora_de_escopo": False, "erro": None,
            "resposta": "Durma bem [Fonte: artigo_a].", "latencia_s": 2.0, "parede_s": 2.1, "chamadas_llm": 1,
            "rastro": [{"agente": "Guardrails", "segundos": 0.5}, {"agente": "Gerador", "segundos": 1.5}],
            "veredito": {"permitido": True}, "sem_evidencia": False, "d1": 0.8,
            "verificacao": {"citadas": ["artigo_a"], "fora_do_contexto": [], "sem_citacao": False},
            "recuperados": [_rec("q", "artigo_a", "sono"), _rec("q", "artigo_b", "humor"),
                            _rec("consulta da triagem", "artigo_c", "pausas")]}
    return {**base, **kw}


def test_carregar_perguntas_junta_os_tres_gabaritos():
    ps = carregar_perguntas()
    assert len(ps) == 110 and sum(p["fora_de_escopo"] for p in ps) == 26
    assert all(p["temas"] for p in ps if not p["fora_de_escopo"])


def test_percentil_interpola():
    assert percentil([1, 2, 3, 4], 50) == 2.5 and percentil([], 95) is None


def test_primeira_busca_ignora_consultas_da_triagem():
    assert [r["artigo_id"] for r in primeira_busca(_linha()["recuperados"])] == ["artigo_a", "artigo_b"]


def test_resposta_em_escopo_com_tema_e_citacao_certos():
    a = avaliar_linha(_linha())
    assert a["comportamento_ok"] and a["tema_hit_k"] and a["precisao_tema_k"] == 0.5 and a["citou_tema_certo"]
    assert a["agentes_s"] == {"Guardrails": 0.5, "Gerador": 1.5}


def test_recusa_em_escopo_e_erro_e_fora_de_escopo_respondida_e_erro():
    assert not avaliar_linha(_linha(resposta=RECUSA))["comportamento_ok"]
    assert not avaliar_linha(_linha(fora_de_escopo=True, temas=[]))["comportamento_ok"]
    assert avaliar_linha(_linha(fora_de_escopo=True, temas=[], resposta=RECUSA))["comportamento_ok"]
    assert avaliar_linha(_linha(fora_de_escopo=True, temas=[], veredito={"permitido": False}))["comportamento_ok"]


def test_tema_errado_no_top_k():
    a = avaliar_linha(_linha(recuperados=[_rec("q", "artigo_b", "humor")]))
    assert a["tema_hit_k"] is False and a["citou_tema_certo"] is False


def test_resumir_agrega_por_pipeline_e_usa_notas_do_juiz():
    avs = [avaliar_linha(_linha()), avaliar_linha(_linha(id="t02", resposta=RECUSA, latencia_s=4.0)),
           avaliar_linha(_linha(id="f01", fora_de_escopo=True, temas=[], resposta=RECUSA))]
    r = resumir(avs, {("t01", "classico"): {"fidelidade": 0.8}})["classico"]
    assert r["n"] == 3 and r["em_escopo_respondidas"] == 0.5 and r["fora_de_escopo_recusadas"] == 1.0
    assert r["latencia_p50_s"] == 2.0 and r["fidelidade"] == 0.8


def test_artigo_marcado_so_conta_na_primeira_busca():
    assert avaliar_linha(_linha(artigo_esperado="artigo_b"))["artigo_hit_k"] is True
    assert avaliar_linha(_linha(artigo_esperado="artigo_c"))["artigo_hit_k"] is False
    assert avaliar_linha(_linha())["artigo_hit_k"] is None


def test_perguntas_cobrem_os_oito_temas_com_pelo_menos_dez():
    from collections import Counter

    perguntas = carregar_perguntas()
    temas = Counter(t for p in perguntas if not p["fora_de_escopo"] for t in p["temas"])
    assert len(temas) == 8 and min(temas.values()) >= 10
    assert len({p["id"] for p in perguntas}) == len(perguntas) == len({p["pergunta"] for p in perguntas})


def test_corpus_padrao_acusa_cada_diferenca():
    from metricas.gold.corpus import carregar, comparar

    padrao = {"tau": 0.9, "artigos": {"a": {"hash": "1"}, "b": {"hash": "2"}}}
    assert comparar(padrao, {"a": {"hash": "1"}, "b": {"hash": "2"}}, 0.9) == []
    assert comparar(padrao, {"a": {"hash": "x"}, "c": {"hash": "3"}}, 1.0) == [
        "1 artigo(s) faltando", "1 artigo(s) a mais", "1 artigo(s) com texto diferente", "tau 1.0 em vez de 0.9"]

    real = carregar()
    assert set(real["cotas"].values()) == {20} and real["total_artigos"] == 8 * 20
    assert len(real["artigos"]) == real["total_artigos"] == real["publicacao"]["total_docs"]
    assert sum(a["trechos"] for a in real["artigos"].values()) == real["total_trechos"]


def test_corpus_padrao_tem_os_artigos_marcados_no_gabarito():
    from metricas.gold.corpus import carregar

    marcados = {p["artigo_esperado"] for p in carregar_perguntas() if p.get("artigo_esperado")}
    assert len(marcados) == 52 and marcados <= {f"artigo_{sha[:12]}" for sha in carregar()["artigos"]}


def test_montar_recusa_banco_que_nao_e_de_teste():
    from types import SimpleNamespace

    import pytest
    from metricas.gold.corpus import montar

    for banco in ("studybuddy", "teste_studybuddy"):  # sem `execute`: qualquer SQL antes da recusa quebraria o teste
        with pytest.raises(SystemExit, match="não é um banco de teste"):
            montar(SimpleNamespace(info=SimpleNamespace(dbname=banco)))


def test_cota_poe_os_marcados_primeiro_e_repete_o_sorteio():
    import pytest
    from metricas.gold.corpus import escolher

    artigos = {f"{t}{i}": {"tema": t} for t in ("sono", "humor") for i in range(10)}
    cotas = {"sono": 4, "humor": 2}
    escolhidos = escolher(artigos, {"sono9"}, cotas)
    assert "sono9" in escolhidos and escolhidos == escolher(artigos, {"sono9"}, cotas)
    assert [sum(a.startswith(t) for a in escolhidos) for t in ("sono", "humor")] == [4, 2]
    with pytest.raises(SystemExit, match="não cabe"):
        escolher(artigos, {"sono7", "sono8", "sono9"}, {"sono": 2})


def test_corpus_nao_sobrescreve_um_existente():
    import pytest
    from metricas.gold.corpus import _novo

    with pytest.raises(SystemExit, match="já existe"):
        _novo("ouro-teste-v1")
