"""Testes da demonstração multimodal ponta a ponta (`api/demo_multimodal.py`, [6.8])."""

from __future__ import annotations

import demo_multimodal


def test_demo_multimodal_fluxo_completo_aprovado():
    saida = demo_multimodal.executar_demo(modo_real=False)

    assert saida["modo"] == "deterministico_fake"
    assert saida["extracao_pdf"]["documento"]["tipo"] == "pdf"
    assert saida["extracao_imagem"]["documento"]["tipo"] == "imagem"
    assert len(saida["proposta"]["blocos"]) >= 4
    assert saida["validacao"]["status"] == "APROVADO"
    assert saida["validacao"]["violacoes"] == []
    assert "## Plano Semanal Validado" in saida["mensagem_final"]["markdown"]

    # Rastro comprova que cada material e janela extraídos aparecem na grade e na mensagem final
    assert len(saida["rastro"]) == (
        len(saida["extracao_pdf"]["materiais"])
        + len(saida["extracao_imagem"]["materiais"])
        + len(saida["extracao_pdf"]["janelas"])
        + len(saida["extracao_imagem"]["janelas"])
    )
    assert all(item["citado_na_mensagem"] for item in saida["rastro"])


def test_demo_multimodal_cli_retorna_zero(capsys):
    codigo = demo_multimodal.main([])
    capturado = capsys.readouterr().out
    assert codigo == 0
    assert "RASTRO DE PROVENIÊNCIA" in capturado
    assert "APROVADO" in capturado
