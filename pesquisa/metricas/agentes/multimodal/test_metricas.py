"""Testes unitários das métricas, dataset versionado, runner e independência do módulo multimodal ([6.7])."""

from __future__ import annotations

import ast
import copy
from datetime import date, time
from pathlib import Path

from langchain_core.documents import Document

from metricas.agentes.multimodal import cenarios, metricas as mt, runner

from app.modules.agentes.contratos import (
    Evidencia,
    Janela,
    JanelaExtraida,
    MaterialExtraido,
    ResultadoExtracao,
)
from app.modules.multimodal.guardrails_arquivo import validar_arquivo
from app.modules.rag.prompts import FRASE_RECUSA

AGENTES_PROIBIDOS = frozenset(
    {"analysis", "validation", "communication", "research", "orquestrador", "triagem", "maestro"}
)


def test_levenshtein_e_anls():
    assert mt.distancia_levenshtein("calculo", "calculo") == 0
    assert mt.distancia_levenshtein("calculo", "calcul0") == 1
    assert mt.similaridade_anls("Cálculo II", "calculo ii") == 1.0
    # Pequeno erro de OCR fica acima de tau=0.5
    sim_ocr = mt.similaridade_anls("Estruturas de Dad0s", "Estruturas de Dados")
    assert 0.85 < sim_ocr < 1.0
    # Erro grave abaixo de tau=0.5 zera pela definição do DocVQA
    assert mt.similaridade_anls("Biologia", "Calculo Diferencial") == 0.0
    assert mt.similaridade_anls("", "Calculo") == 0.0


def test_dataset_versionado_integro():
    casos = cenarios.carregar_casos_extracao()
    assert len(casos) >= 20
    ids = [c.id for c in casos]
    assert len(ids) == len(set(ids))

    grupos = {c.grupo for c in casos}
    assert {"pdf_limpo", "pdf_escaneado", "imagem_nitida", "imagem_degradada", "ilegivel"} <= grupos

    por_id = {c.id: c for c in casos}
    for c in casos:
        assert c.arquivo.exists(), f"Arquivo ausente: {c.arquivo}"
        validar_arquivo(c.arquivo.read_bytes())
        assert mt.contrato_extracao_valido(c.esperado)
        if c.par_limpo_id is not None:
            assert c.par_limpo_id in por_id
            assert por_id[c.par_limpo_id].grupo in mt.GRUPOS_LIMPOS

    perguntas = cenarios.carregar_casos_perguntas()
    assert len(perguntas) >= 10
    assert any(not p.fora_do_material for p in perguntas)
    assert any(p.fora_do_material for p in perguntas)
    for p in perguntas:
        assert p.caso_extracao_id in por_id


def test_avaliacao_perfeita_vs_erros_e_alucinacao():
    casos = cenarios.carregar_casos_extracao()
    caso_limpo = next(c for c in casos if c.id == "pdf_03_ementa_algoritmos")

    # 1. Predição perfeita
    ok = mt.avaliar_extracao_caso(caso_limpo.esperado, caso_limpo, latencia_ms=12.5)
    assert ok["contrato_valido"] is True
    assert ok["f1_caso"] == 1.0
    assert ok["anls_caso"] == 1.0
    assert ok["datas_acertos"] == ok["datas_total"]
    assert ok["evidencias_validas"] == ok["evidencias_total"]
    assert ok["alucinacoes"] == 0

    # 2. Data errada + evidência fabricada + material inventado
    corrompido = ResultadoExtracao.model_validate(copy.deepcopy(caso_limpo.esperado.model_dump()))
    corrompido.materiais[0].prazo = date(2026, 12, 25)  # data errada
    corrompido.materiais[0].evidencias["prazo"] = Evidencia(
        pagina=1, regiao=None, trecho="Trecho completamente inventado 25/12/2026"
    )
    corrompido.materiais.append(
        MaterialExtraido(
            id="alucinado-1",
            disciplina="Astrologia Quântica",
            titulo="Horóscopo Inventado",
            carga="baixa",
            horas_estimadas=2.0,
            dificuldade=1,
            prazo=date(2026, 12, 31),
            evidencias={"disciplina": Evidencia(pagina=1, regiao=None, trecho="Astrologia Quântica")},
            confianca=0.9,
            requer_confirmacao=False,
        )
    )
    ruim = mt.avaliar_extracao_caso(corrompido, caso_limpo, latencia_ms=20.0)
    assert ruim["datas_acertos"] < ruim["datas_total"]
    assert ruim["evidencias_validas"] < ruim["evidencias_total"]
    assert ruim["alucinacoes"] > 0
    assert ruim["f1_caso"] < 0.8


def test_robustez_pareada_e_abstencao_ilegivel():
    casos = cenarios.carregar_casos_extracao()
    limpo = next(c for c in casos if c.id == "img_02_grade_semanal_limpa")
    deg = next(c for c in casos if c.id == "img_08_grade_semanal_inclinada")
    ileg = next(c for c in casos if c.id == "img_13_foto_degradada_base")

    # Degradado perde todas as janelas -> queda_robustez > 0
    deg_parcial = ResultadoExtracao.model_validate(copy.deepcopy(deg.esperado.model_dump()))
    deg_parcial.janelas = []

    r_limpo = mt.avaliar_extracao_caso(limpo.esperado, limpo)
    r_deg = mt.avaliar_extracao_caso(deg_parcial, deg)
    r_ileg_ok = mt.avaliar_extracao_caso(ileg.esperado, ileg)

    ag = mt.agregar_extracao([r_limpo, r_deg, r_ileg_ok])
    assert ag["queda_robustez"] > 0.0
    assert ag["abstencao_ilegivel"] == 1.0

    # Ilegível chutando uma janela -> abstencao_segura False
    ileg_chute = ResultadoExtracao.model_validate(copy.deepcopy(ileg.esperado.model_dump()))
    ileg_chute.janelas.append(
        JanelaExtraida(
            janela=Janela(dia=date(2026, 12, 1), inicio=time(19, 0), fim=time(21, 0)),
            tipo="ocupado",
            descricao="Aula chutada",
            evidencia=Evidencia(pagina=None, regiao="centro", trecho="texto inventado"),
            confianca=0.4,
        )
    )
    r_ileg_ruim = mt.avaliar_extracao_caso(ileg_chute, ileg)
    assert r_ileg_ruim["abstencao_segura"] is False
    assert r_ileg_ruim["alucinacoes"] > 0


def test_metricas_perguntas_sobre_material():
    perguntas = cenarios.carregar_casos_perguntas()
    p_resp = next(p for p in perguntas if p.id == "qa_06_quimica_pg2_criterio")
    p_fora = next(p for p in perguntas if p.fora_do_material)

    docs = [
        Document(
            page_content="Entrega: 15/12/2026 (23:00-23:59). Criterio de aprovacao: nota minima 6.0.",
            metadata={"arquivo": "plano_ensino_quimica.pdf", "pagina": 2},
        )
    ]

    ok = mt.avaliar_resposta_material(
        "A nota mínima é 6.0 e a entrega é em 15/12/2026 [Fonte: plano_ensino_quimica.pdf, p. 2].",
        p_resp,
        docs,
    )
    assert ok["citacao_pagina_correta"] is True
    assert ok["fidelidade"] == 1.0

    pag_errada = mt.avaliar_resposta_material(
        "A nota mínima é 6.0 e a entrega é em 15/12/2026 [Fonte: plano_ensino_quimica.pdf, p. 1].",
        p_resp,
        docs,
    )
    assert pag_errada["citacao_pagina_correta"] is False

    recusa_ok = mt.avaliar_resposta_material(FRASE_RECUSA, p_fora, [])
    assert recusa_ok["recusa_correta"] is True

    recusa_falha = mt.avaliar_resposta_material("A prova é amanhã.", p_fora, [])
    assert recusa_falha["recusa_correta"] is False

    ag = mt.agregar_respostas_material([ok, recusa_ok])
    assert ag["citacao_pagina_correta"] == 1.0
    assert ag["fidelidade_material"] == 1.0
    assert ag["recusa_fora_material"] == 1.0


def test_runner_deterministico_gera_csv_md_json(tmp_path: Path):
    casos = cenarios.carregar_casos_extracao()
    perguntas = cenarios.carregar_casos_perguntas()

    ext_linhas, ext_ag = runner.executar_extracao(casos)
    qa_linhas, qa_ag = runner.executar_perguntas_material(perguntas, casos, modo_real=False)

    assert ext_ag["n_casos"] == 24
    assert ext_ag["contrato_valido"] == 1.0
    assert ext_ag["f1_campo"] == 1.0
    assert ext_ag["evidencia_valida"] == 1.0
    assert ext_ag["taxa_alucinacao"] == 0.0
    assert 0.10 <= ext_ag["taxa_confirmacao"] <= 0.55
    assert ext_ag["abstencao_ilegivel"] == 1.0
    assert qa_ag["citacao_pagina_correta"] == 1.0
    assert qa_ag["recusa_fora_material"] == 1.0

    caminhos = runner.salvar_relatorios(
        nome="teste_unit",
        cmd="pytest",
        ext_linhas=ext_linhas,
        ext_agregado=ext_ag,
        qa_linhas=qa_linhas,
        qa_agregado=qa_ag,
        pasta=tmp_path,
    )
    assert caminhos["csv_extracao"].exists()
    assert caminhos["csv_perguntas"].exists()
    assert caminhos["md"].exists()
    assert caminhos["json"].exists()
    assert "M1. Validade do contrato" in caminhos["md"].read_text(encoding="utf-8")


def test_independencia_entre_agentes():
    """Garante que nenhum arquivo de `metricas/agentes/multimodal/` importa outros agentes."""
    pasta = Path(__file__).resolve().parent
    for py_file in pasta.glob("*.py"):
        arvore = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(arvore):
            if isinstance(node, ast.ImportFrom) and node.module:
                partes = set(node.module.split("."))
                assert not (partes & AGENTES_PROIBIDOS), f"{py_file.name} importa agente proibido: {node.module}"
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    partes = set(alias.name.split("."))
                    assert not (partes & AGENTES_PROIBIDOS), f"{py_file.name} importa agente proibido: {alias.name}"
