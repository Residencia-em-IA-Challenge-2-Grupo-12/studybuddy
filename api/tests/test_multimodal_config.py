"""Testes unitários de configuração e contratos do módulo multimodal ([6.0]/[6.1]), sem Ollama."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.modules.multimodal.contratos import ExtracaoDocumento, ItemExtraido
from app.modules.multimodal.prompts import PROMPT_EXTRACAO, montar_prompt_extracao

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "multimodal"
GABARITO_PATH = Path(__file__).resolve().parents[2] / "pesquisa" / "experimentos" / "modelos" / "fixtures_multimodal.json"


def test_modelo_multimodal_padrao_e_sobrescrita_por_env(monkeypatch):
    for var in (
        "OLLAMA_MULTIMODAL_MODEL",
        "OLLAMA_MULTIMODAL_FALLBACK_MODEL",
        "OLLAMA_MULTIMODAL_KEEP_ALIVE",
        "MULTIMODAL_RESOLUCAO_MAX",
        "MULTIMODAL_USAR_TEXTO_PDF",
    ):
        monkeypatch.delenv(var, raising=False)
    padrao = Settings(_env_file=None)
    assert padrao.ollama_multimodal_model == "qwen3.5:4b"
    assert padrao.ollama_multimodal_fallback_model == "gemma4:e4b"
    assert padrao.ollama_multimodal_keep_alive == "5m"
    assert padrao.multimodal_resolucao_max == 1200
    assert padrao.multimodal_usar_texto_pdf is True

    monkeypatch.setenv("OLLAMA_MULTIMODAL_MODEL", "qwen3.5:9b")
    monkeypatch.setenv("OLLAMA_MULTIMODAL_FALLBACK_MODEL", "ministral-3:8b")
    monkeypatch.setenv("OLLAMA_MULTIMODAL_KEEP_ALIVE", "0")
    monkeypatch.setenv("MULTIMODAL_RESOLUCAO_MAX", "768")
    monkeypatch.setenv("MULTIMODAL_USAR_TEXTO_PDF", "false")
    custom = Settings(_env_file=None)
    assert custom.ollama_multimodal_model == "qwen3.5:9b"
    assert custom.ollama_multimodal_fallback_model == "ministral-3:8b"
    assert custom.ollama_multimodal_keep_alive == "0"
    assert custom.multimodal_resolucao_max == 768
    assert custom.multimodal_usar_texto_pdf is False


def test_contrato_extracao_rejeita_campo_extra_e_tipo_invalido():
    valido = ExtracaoDocumento(
        itens=[
            ItemExtraido(
                disciplina="Cálculo II",
                tipo="prova",
                prazo="2026-12-03",
                horario="19:00-21:00",
                evidencia="Cálculo II | Prova P2 | 03/12/2026 | 19:00-21:00",
            )
        ]
    )
    assert ExtracaoDocumento.model_validate_json(valido.model_dump_json()) == valido

    with pytest.raises(ValidationError):
        ItemExtraido(
            disciplina="Cálculo II",
            tipo="invalido",  # type: ignore[arg-type]
            evidencia="trecho",
        )

    with pytest.raises(ValidationError):
        ExtracaoDocumento.model_validate({"itens": [], "extra_nao_permitido": 1})


def test_prompt_extracao_com_e_sem_texto_pdf():
    assert montar_prompt_extracao(None) == PROMPT_EXTRACAO
    com_pdf = montar_prompt_extracao("Banco de Dados II | Prova | 11/12/2026")
    assert "<<<TEXTO_PDF>>>" in com_pdf
    assert "Banco de Dados II" in com_pdf


def test_fixtures_61_estao_completas():
    gabarito = json.loads(GABARITO_PATH.read_text(encoding="utf-8"))
    assert gabarito["total_casos"] == 8
    assert gabarito["total_itens"] == 24
    for caso in gabarito["casos"]:
        assert (FIXTURES_DIR / caso["imagem"]).is_file()
        if caso["pdf"]:
            assert (FIXTURES_DIR / caso["pdf"]).is_file()
