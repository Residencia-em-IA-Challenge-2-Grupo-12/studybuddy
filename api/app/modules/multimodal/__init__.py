"""Módulo multimodal ([6.0]/[6.1]/[6.2]): contratos, extrator de PDF, prompt e ExtratorFake."""

from app.modules.agentes.contratos import (
    CampoMaterial,
    DocumentoEnviado,
    Evidencia,
    ExtratorDocumentos,
    JanelaExtraida,
    MaterialExtraido,
    ResultadoExtracao,
    TipoDocumento,
    TipoJanelaExtraida,
)

from .contratos import ExtracaoDocumento, ItemExtraido, TipoEventoEstudo
from .datas import DataNormalizada, extrair_ano_semestre, normalizar_data
from .estimativa import EstimativaTopico, estimar_carga, estimar_topico
from .extrator_pdf import (
    ClienteOllamaEstruturado,
    EvidenciaBrutaLLM,
    ExtratorPDF,
    JanelaBrutaLLM,
    MaterialBrutoLLM,
    SaidaLLMPDF,
)
from .fake import ExtratorFake
from .leitor_pdf import PDFInvalidoError, PaginaPDFExtraida, detectar_tabela_quebrada, ler_pdf
from .prompts import PROMPT_EXTRACAO, montar_prompt_extracao
from .verificador_evidencia import evidencia_sustenta_data, trecho_existe_na_pagina

__all__ = [
    "CampoMaterial",
    "ClienteOllamaEstruturado",
    "DataNormalizada",
    "DocumentoEnviado",
    "EstimativaTopico",
    "Evidencia",
    "EvidenciaBrutaLLM",
    "ExtracaoDocumento",
    "ExtratorDocumentos",
    "ExtratorFake",
    "ExtratorPDF",
    "ItemExtraido",
    "JanelaBrutaLLM",
    "JanelaExtraida",
    "MaterialBrutoLLM",
    "MaterialExtraido",
    "PDFInvalidoError",
    "PROMPT_EXTRACAO",
    "PaginaPDFExtraida",
    "ResultadoExtracao",
    "SaidaLLMPDF",
    "TipoDocumento",
    "TipoEventoEstudo",
    "TipoJanelaExtraida",
    "detectar_tabela_quebrada",
    "estimar_carga",
    "estimar_topico",
    "evidencia_sustenta_data",
    "extrair_ano_semestre",
    "ler_pdf",
    "montar_prompt_extracao",
    "normalizar_data",
    "trecho_existe_na_pagina",
]
