"""Módulo multimodal ([6.0]/[6.1]): contratos, prompt e ExtratorFake para PDFs, imagens e áudio."""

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
from .fake import ExtratorFake
from .prompts import PROMPT_EXTRACAO, montar_prompt_extracao

__all__ = [
    "CampoMaterial",
    "DocumentoEnviado",
    "Evidencia",
    "ExtracaoDocumento",
    "ExtratorDocumentos",
    "ExtratorFake",
    "ItemExtraido",
    "JanelaExtraida",
    "MaterialExtraido",
    "PROMPT_EXTRACAO",
    "ResultadoExtracao",
    "TipoDocumento",
    "TipoEventoEstudo",
    "TipoJanelaExtraida",
    "montar_prompt_extracao",
]
