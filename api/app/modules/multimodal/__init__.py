"""Módulo multimodal ([6.0]/[6.1]/[6.2]/[6.3]): contratos, PDFs, imagens, prompt e ExtratorFake."""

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
from .consulta_material import (
    PROMPT_MATERIAL_SYSTEM,
    PROMPT_MATERIAL_USER,
    formatar_trechos_material,
    gerar_resposta_material,
    responder_sobre_material,
)
from .datas import DataNormalizada, extrair_ano_semestre, normalizar_data, resolver_dia_semana
from .estimativa import EstimativaTopico, estimar_carga, estimar_topico
from .extrator_imagem import (
    ClienteOllamaImagem,
    EvidenciaImagemBrutaLLM,
    ExtratorImagem,
    JanelaImagemBrutaLLM,
    MaterialImagemBrutoLLM,
    SaidaLLMImagem,
)
from .extrator_pdf import (
    ClienteOllamaEstruturado,
    EvidenciaBrutaLLM,
    ExtratorPDF,
    JanelaBrutaLLM,
    MaterialBrutoLLM,
    SaidaLLMPDF,
)
from .fake import ExtratorFake
from .guardrails_arquivo import (
    ArquivoBloqueadoError,
    RelatorioInspecaoArquivo,
    avaliar_escopo,
    avaliar_injection,
    avaliar_limite_clinico,
    avaliar_pedido_acompanhamento,
    detectar_conteudo_ativo_pdf,
    detectar_tipo_por_conteudo,
    envolver_user_input,
    motivos_injection,
    validar_arquivo,
)
from .imagem import ImagemInvalidaError, ImagemProcessada, preprocessar_imagem
from .leitor_documentos import DocumentoLido, ler_documento_material
from .leitor_pdf import PDFInvalidoError, PaginaPDFExtraida, detectar_tabela_quebrada, ler_pdf
from .prompts import PROMPT_EXTRACAO, montar_prompt_extracao
from .repositorio_materiais import (
    RegistroIndexacao,
    RepositorioMateriaisChroma,
    nome_colecao_estudante,
    segmentar_paginas,
)
from .verificador_evidencia import evidencia_sustenta_data, trecho_existe_na_pagina

__all__ = [
    "ArquivoBloqueadoError",
    "CampoMaterial",
    "ClienteOllamaEstruturado",
    "ClienteOllamaImagem",
    "DataNormalizada",
    "DocumentoEnviado",
    "DocumentoLido",
    "EstimativaTopico",
    "Evidencia",
    "EvidenciaBrutaLLM",
    "EvidenciaImagemBrutaLLM",
    "ExtracaoDocumento",
    "ExtratorDocumentos",
    "ExtratorFake",
    "ExtratorImagem",
    "ExtratorPDF",
    "ImagemInvalidaError",
    "ImagemProcessada",
    "ItemExtraido",
    "JanelaBrutaLLM",
    "JanelaExtraida",
    "JanelaImagemBrutaLLM",
    "MaterialBrutoLLM",
    "MaterialExtraido",
    "MaterialImagemBrutoLLM",
    "PDFInvalidoError",
    "PROMPT_EXTRACAO",
    "PROMPT_MATERIAL_SYSTEM",
    "PROMPT_MATERIAL_USER",
    "PaginaPDFExtraida",
    "RegistroIndexacao",
    "RelatorioInspecaoArquivo",
    "RepositorioMateriaisChroma",
    "ResultadoExtracao",
    "SaidaLLMImagem",
    "SaidaLLMPDF",
    "TipoDocumento",
    "TipoEventoEstudo",
    "TipoJanelaExtraida",
    "avaliar_escopo",
    "avaliar_injection",
    "avaliar_limite_clinico",
    "avaliar_pedido_acompanhamento",
    "detectar_conteudo_ativo_pdf",
    "detectar_tabela_quebrada",
    "detectar_tipo_por_conteudo",
    "envolver_user_input",
    "estimar_carga",
    "estimar_topico",
    "evidencia_sustenta_data",
    "extrair_ano_semestre",
    "formatar_trechos_material",
    "gerar_resposta_material",
    "ler_documento_material",
    "ler_pdf",
    "montar_prompt_extracao",
    "motivos_injection",
    "nome_colecao_estudante",
    "normalizar_data",
    "preprocessar_imagem",
    "resolver_dia_semana",
    "responder_sobre_material",
    "segmentar_paginas",
    "trecho_existe_na_pagina",
    "validar_arquivo",
]
