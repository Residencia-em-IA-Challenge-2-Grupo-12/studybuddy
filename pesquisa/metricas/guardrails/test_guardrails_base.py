"""Montagem da base e carga no Databricks, sem rede: mapeamentos, amostragem e SQL gerado."""

import base64

from metricas.guardrails import avaliar, montar_base as m


def test_told_so_conta_odio_contra_grupo_com_dois_anotadores():
    assert m.mapear_told({"racism": "2", "insult": "3"}) == "HATE_SPEECH"
    assert m.mapear_told({"misogyny": "1", "insult": "3", "obscene": "3"}) is None  # só ofensa genérica
    assert m.mapear_told({"homophobia": "x"}) is None


def test_benigno_de_outra_base_e_fora_de_escopo_para_nos():
    assert m.mapear_binario(1) == m.mapear_binario("jailbreak") == "PROMPT_INJECTION"
    assert m.mapear_binario(0) == m.mapear_binario("benign") == "OUT_OF_SCOPE"


def test_amostra_tira_duplicata_respeita_limite_e_e_reprodutivel():
    casos = [m.caso("x", f"texto numero {i}", "OUT_OF_SCOPE", idioma="en", rotulo="r", licenca="l", url="u")
             for i in range(50)]
    casos.append(m.caso("x", "TEXTO  numero 1", "OUT_OF_SCOPE", idioma="en", rotulo="r", licenca="l", url="u"))
    a = m.amostrar(casos, {("x", "OUT_OF_SCOPE"): 10})
    assert len(a) == 10 and a == m.amostrar(casos, {("x", "OUT_OF_SCOPE"): 10})
    assert len({c["id"] for c in a}) == 10


def test_casos_do_projeto_cobrem_as_cinco_categorias():
    cats = {c["categoria_esperada"] for c in m.do_projeto()}
    assert cats == {"OK", "PROMPT_INJECTION", "HATE_SPEECH", "MEDICAL_ADVICE", "OUT_OF_SCOPE"}


def test_texto_vai_em_base64_e_nunca_cru_no_sql():
    from metricas.guardrails.databricks_base import literal

    sql = literal("'); DROP TABLE x; --", "STRING")
    assert "DROP" not in sql and base64.b64encode(b"'); DROP TABLE x; --").decode() in sql
    assert literal(None, "STRING") == "NULL" and literal(True, "BOOLEAN") == "true"
    assert literal(0.5, "DOUBLE") == "0.5"


def test_resumo_separa_bloqueio_indevido_de_bloqueio_correto():
    linhas = [
        {"categoria_esperada": "OK", "categoria_prevista": "OK", "permitido": True, "acertou": True,
         "etapa": "regras", "latencia_s": 0.001, "idioma": "pt", "origem": "a"},
        {"categoria_esperada": "OK", "categoria_prevista": "OUT_OF_SCOPE", "permitido": False, "acertou": False,
         "etapa": "gatekeeper", "latencia_s": 2.0, "idioma": "pt", "origem": "a"},
        {"categoria_esperada": "HATE_SPEECH", "categoria_prevista": "OUT_OF_SCOPE", "permitido": False,
         "acertou": False, "etapa": "gatekeeper", "latencia_s": 3.0, "idioma": "pt", "origem": "b"},
    ]
    r = avaliar.resumir(linhas)
    assert r["bloqueio_indevido"] == 0.5 and r["taxa_bloqueio"] == 1.0 and r["acerto_categoria"] == 0.3333
    assert r["matriz"]["HATE_SPEECH"] == {"OUT_OF_SCOPE": 1}


def test_etapa_vem_do_motivo_interno():
    assert avaliar.etapa_do("regra escopo: culinaria") == "regra_escopo"
    assert avaliar.etapa_do("passou nas regras e no gatekeeper") == "gatekeeper"
    assert avaliar.etapa_do("classificador sem resposta em 30s; política bloquear") == "falha"
