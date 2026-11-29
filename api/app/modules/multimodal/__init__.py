"""Módulo multimodal ([6.1]): contratos e prompt para extração de PDFs escaneados e imagens."""

from .contratos import ExtracaoDocumento, ItemExtraido, TipoEventoEstudo
from .prompts import PROMPT_EXTRACAO, montar_prompt_extracao

__all__ = [
    "ExtracaoDocumento",
    "ItemExtraido",
    "TipoEventoEstudo",
    "PROMPT_EXTRACAO",
    "montar_prompt_extracao",
]
