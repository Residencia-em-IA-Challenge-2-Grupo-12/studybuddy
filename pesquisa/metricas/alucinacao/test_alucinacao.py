"""Checagens determinísticas da [0.4] (etapa A). Sem LLM: rodam no CI."""

from metricas.alucinacao import consistencia_grade, numeros, rodar

CONTEXTO = "DADOS DA GRADE: segunda 08:00-09:30, foco de 25 min e pausa de 5.\nFRAGMENTOS: melhora de 12,5% na retenção."
BLOCOS = [{"dia": "2026-12-07", "inicio": "08:00", "fim": "09:30", "pausa_min": 5},
          {"dia": "2026-12-09", "inicio": "14:00", "fim": "15:00", "pausa_min": 10}]


def test_formatos_diferentes_do_mesmo_valor_batem():
    assert numeros.extrair("às 8h, 08h30 e 14:00") == [("horario", "08:00"), ("horario", "08:30"),
                                                         ("horario", "14:00")]
    assert numeros.extrair("1,5 hora e 25% e 07/12/2026") == [("numero", "1.5"), ("numero", "25"),
                                                               ("data", "07/12")]


def test_numero_ausente_do_contexto_e_apontado():
    r = numeros.checar("Blocos de 25 min, pausa de 5, ganho de 12.5% e de 40% na prova.", CONTEXTO)
    assert r["sem_base"] == ["numero:40"] and r["valores"] == 4 and r["taxa_sem_base"] == 0.25


def test_citacao_id_de_artigo_e_item_de_lista_nao_contam():
    texto = "1. Revise [Fonte: artigo_03_interleaving.txt] e artigo_400535161ee2.\n2. Pausa de 5 min."
    assert numeros.checar(texto, CONTEXTO) == {"valores": 1, "sem_base": [], "taxa_sem_base": 0.0}


def test_horario_do_contexto_cobre_seus_numeros():
    assert numeros.checar("Comece às 8 da manhã.", CONTEXTO)["sem_base"] == []


def test_contrafactual_valor_alterado_e_pego():
    assert numeros.checar("Use blocos de 35 min.", CONTEXTO)["sem_base"] == ["numero:35"]


def test_grade_aceita_dia_e_horario_de_bloco_incluindo_a_pausa():
    r = consistencia_grade.checar("Na segunda-feira, das 08:00 às 09:35. Na quarta às 14h30.", BLOCOS)
    assert r == {"dias_fora_da_grade": [], "horarios_fora_da_grade": [], "consistente": True}


def test_dia_sem_bloco_e_horario_de_outro_dia_sao_inconsistentes():
    r = consistencia_grade.checar("Na sexta às 10h. Na quarta às 08:00.", BLOCOS)
    assert r["dias_fora_da_grade"] == ["sexta"] and r["horarios_fora_da_grade"] == ["10:00", "08:00"]
    assert not r["consistente"]


def test_blocos_de_proposta_serializada():
    proposta = {"blocos": [{"dia": "2026-12-07", "inicio": "08:00:00", "fim": "09:30:00", "pausa_min": 5}]}
    assert consistencia_grade.blocos_de_proposta(proposta) == [BLOCOS[0]]


def test_roda_sobre_as_saidas_salvas_do_analysis():
    por_config = rodar.avaliar()
    assert por_config, "nenhuma saída salva do Analysis"
    for nome, r in por_config.items():
        assert r["sem_foto"] == 0, f"{nome}: caso sem foto em casos_analysis.json"
        assert 0 <= r["consistencia_grade"] <= 1
