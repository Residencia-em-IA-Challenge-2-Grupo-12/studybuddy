"""Testes da harness [0.3] e do plugin multimodal [6.0] sem Ollama.

Rodar (a partir de pesquisa/):
    python -m pytest -q experimentos/modelos/test_multimodal_harness.py
"""

from __future__ import annotations

import csv
import json
from types import SimpleNamespace

from experimentos.modelos import rodar  # coloca api/ no sys.path
from experimentos.modelos.agentes.multimodal import (
    AgenteMultimodalExperimento,
    avaliar_extracao,
    disciplina_coincide,
    evidencia_existe_no_documento,
    normalizar_horario,
)
from experimentos.modelos.rodar import Config

from app.modules.multimodal.contratos import ExtracaoDocumento, ItemExtraido


def test_rotulo_preserva_padrao_e_adiciona_variacoes_multimodais():
    assert Config("qwen3.5:4b").rotulo == "qwen3.5_4b"
    assert Config("qwen3.5:4b", temperature=0.3, formato=False).rotulo == "qwen3.5_4b_t0.3_sem_format"
    assert Config("qwen3.5:4b", resolucao_max=768).rotulo == "qwen3.5_4b_res768"
    assert Config("qwen3.5:4b", incluir_texto_pdf=True).rotulo == "qwen3.5_4b_com_pdf"


def test_normalizacoes_e_evidencia():
    assert normalizar_horario("19h00 às 21h00") == "19:00-21:00"
    assert normalizar_horario("9:00 - 11:30") == "09:00-11:30"
    assert normalizar_horario("23:59") == "23:59"
    assert disciplina_coincide("Calculo II", "Cálculo II")
    assert not disciplina_coincide("Física I", "Cálculo II")

    doc = "Cálculo II | Prova P2 | 03/12/2026 | 19:00-21:00"
    assert evidencia_existe_no_documento("Cálculo II Prova P2 03/12/2026 19:00-21:00", doc)
    assert not evidencia_existe_no_documento("Química Orgânica 20/12/2026 08:00", doc)


def test_avaliar_extracao_perfeita_e_parcial():
    refs = [
        {"disciplina": "Cálculo II", "tipo": "prova", "prazo": "2026-12-03", "horario": "19:00-21:00"},
        {"disciplina": "Física I", "tipo": "prova", "prazo": "2026-12-07", "horario": "19:00-21:00"},
    ]
    doc = "Cálculo II | Prova P2 | 03/12/2026 | 19:00-21:00\nFísica I | Prova P2 | 07/12/2026 | 19:00-21:00"

    perfeito = ExtracaoDocumento(
        itens=[
            ItemExtraido(
                disciplina="Cálculo II",
                tipo="prova",
                prazo="2026-12-03",
                horario="19:00-21:00",
                evidencia="Cálculo II | Prova P2 | 03/12/2026 | 19:00-21:00",
            ),
            ItemExtraido(
                disciplina="Física I",
                tipo="prova",
                prazo="2026-12-07",
                horario="19:00-21:00",
                evidencia="Física I | Prova P2 | 07/12/2026 | 19:00-21:00",
            ),
        ]
    )
    m = avaliar_extracao(perfeito, refs, doc)
    assert m["precisao_campos"] == 1.0
    assert m["recall_campos"] == 1.0
    assert m["datas_exatas"] == 1.0
    assert m["evidencia_valida"] == 1.0

    errado = ExtracaoDocumento(
        itens=[
            ItemExtraido(
                disciplina="Cálculo II",
                tipo="trabalho",
                prazo="2026-12-04",
                horario="19:00-21:00",
                evidencia="Trecho inventado que nao existe",
            )
        ]
    )
    m2 = avaliar_extracao(errado, refs, doc)
    assert m2["datas_exatas"] == 0.0
    assert m2["evidencia_valida"] == 0.0
    assert m2["disc_p"] == 1.0 and m2["disc_r"] == 0.5


def test_fixtures_61_e_harness_sem_ollama(tmp_path, monkeypatch):
    monkeypatch.setattr(rodar, "RESULTADOS", tmp_path / "resultados")
    monkeypatch.setattr(rodar, "AQUI", tmp_path)
    monkeypatch.setattr(rodar, "memoria_gb", lambda modelo: (4.2, 4.0))

    agente = AgenteMultimodalExperimento()
    casos = agente.casos()
    assert len(casos) == 8
    assert sum(1 for c in casos if c.texto_pdf) == 2  # dois PDFs híbridos com camada de texto

    def fabrica_fake(cfg, esquema):
        def invoke(entrada):
            if isinstance(entrada, str):
                return SimpleNamespace(content="ok", response_metadata={})
            assert isinstance(entrada, dict) and entrada["imagens"]
            if cfg.modelo == "modelo_bom":
                payload = {
                    "itens": [
                        {
                            "disciplina": "Cálculo II",
                            "tipo": "prova",
                            "prazo": "2026-12-03",
                            "horario": "19:00-21:00",
                            "evidencia": "Cálculo II | Prova P2 | 03/12/2026 | 19:00-21:00",
                        }
                    ],
                    "observacoes": None,
                }
                return SimpleNamespace(
                    content=json.dumps(payload, ensure_ascii=False),
                    response_metadata={"eval_count": 120, "eval_duration": 2e9},
                )
            return SimpleNamespace(content="resposta fora do JSON", response_metadata={})

        return SimpleNamespace(invoke=invoke)

    for cfg in (Config("modelo_bom"), Config("modelo_ruim")):
        regs = rodar.rodar_config(agente, cfg, casos[:1], fabrica_chat=fabrica_fake)
        rodar.salvar(agente, cfg, regs)

    csv_path, md_path = rodar.resumir(agente)
    linhas = {r["modelo"]: r for r in csv.DictReader(csv_path.open(encoding="utf-8"))}
    assert float(linhas["modelo_bom"]["json_valido"]) == 1.0
    assert float(linhas["modelo_ruim"]["json_valido"]) == 0.0
    assert float(linhas["modelo_bom"]["evidencia_valida"]) == 1.0
    assert "| modelo_bom |" in md_path.read_text(encoding="utf-8")
