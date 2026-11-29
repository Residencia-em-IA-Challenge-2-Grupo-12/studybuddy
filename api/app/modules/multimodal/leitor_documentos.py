"""Leitor unificado de materiais de estudo (PDF, DOCX sem macros, PPTX sem macros e TXT/MD).

Usa apenas bibliotecas já presentes (`pypdf` + biblioteca padrão `zipfile`/`xml.etree.ElementTree`),
sem executar nenhum conteúdo ativo, aplicando todos os guardrails de arquivo antes da leitura.
"""

from __future__ import annotations

import hashlib
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .guardrails_arquivo import ArquivoBloqueadoError, TipoConteudoArquivo, validar_arquivo
from .leitor_pdf import PaginaPDFExtraida, ler_pdf

_SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$", re.IGNORECASE)


@dataclass(frozen=True)
class DocumentoLido:
    tipo: TipoConteudoArquivo
    formato: str
    nome_arquivo: str
    paginas: list[PaginaPDFExtraida]
    sha256: str


def _ler_docx_bytes(conteudo: bytes) -> list[PaginaPDFExtraida]:
    """Extrai texto de `word/document.xml` sem executar nada, dividindo por quebras de página explícitas."""
    with zipfile.ZipFile(io.BytesIO(conteudo), "r") as zf:
        xml_bytes = zf.read("word/document.xml")

    raiz = ET.fromstring(xml_bytes)
    paginas_linhas: list[list[str]] = [[]]

    for elem in raiz.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        if tag == "br" and elem.attrib.get(f"{{{elem.tag.split('}')[0].lstrip('{')}}}type") == "page":
            paginas_linhas.append([])
        elif tag == "p":
            trechos = [t.text for t in elem.iter() if t.tag.rsplit("}", 1)[-1] == "t" and t.text]
            linha = "".join(trechos).strip()
            if linha:
                paginas_linhas[-1].append(linha)

    paginas: list[PaginaPDFExtraida] = []
    for idx, linhas in enumerate(paginas_linhas, start=1):
        texto = "\n".join(linhas).strip()
        if texto or idx == 1:
            paginas.append(PaginaPDFExtraida(numero=idx, texto=texto, precisa_visao=False))
    return paginas


def _ler_pptx_bytes(conteudo: bytes) -> list[PaginaPDFExtraida]:
    """Extrai texto de cada slide (`ppt/slides/slideN.xml`) em ordem, mapeando slide N -> página N."""
    with zipfile.ZipFile(io.BytesIO(conteudo), "r") as zf:
        slides_ordenados = sorted(
            (int(m.group(1)), nome)
            for nome in zf.namelist()
            if (m := _SLIDE_RE.match(nome))
        )
        paginas: list[PaginaPDFExtraida] = []
        for numero, nome_xml in slides_ordenados:
            raiz = ET.fromstring(zf.read(nome_xml))
            linhas: list[str] = []
            for p_elem in raiz.iter():
                if p_elem.tag.rsplit("}", 1)[-1] == "p":
                    pedacos = [t.text for t in p_elem.iter() if t.tag.rsplit("}", 1)[-1] == "t" and t.text]
                    linha = "".join(pedacos).strip()
                    if linha:
                        linhas.append(linha)
            paginas.append(PaginaPDFExtraida(numero=numero, texto="\n".join(linhas).strip(), precisa_visao=False))
    return paginas


def _ler_texto_bytes(conteudo: bytes) -> list[PaginaPDFExtraida]:
    texto = conteudo.decode("utf-8").strip()
    return [PaginaPDFExtraida(numero=1, texto=texto, precisa_visao=False)]


def ler_documento_material(
    origem: str | Path | bytes,
    *,
    nome_arquivo: str | None = None,
    tipo_esperado: TipoConteudoArquivo | None = None,
    permitir_texto: bool = True,
) -> DocumentoLido:
    """Valida e lê PDF, DOCX/PPTX sem macros ou texto UTF-8 (TXT/MD) para indexação/extração."""
    if isinstance(origem, (str, Path)):
        caminho = Path(origem)
        if not caminho.is_file():
            raise ArquivoBloqueadoError(f"Arquivo não encontrado: {caminho}")
        conteudo = caminho.read_bytes()
        nome = nome_arquivo or caminho.name
    else:
        conteudo = bytes(origem)
        nome = nome_arquivo or "material"

    rel = validar_arquivo(conteudo, tipo_esperado=tipo_esperado, permitir_texto=permitir_texto)
    sha256 = hashlib.sha256(conteudo).hexdigest()

    if rel.tipo == "pdf":
        paginas, _ = ler_pdf(conteudo)
    elif rel.tipo == "docx":
        paginas = _ler_docx_bytes(conteudo)
    elif rel.tipo == "pptx":
        paginas = _ler_pptx_bytes(conteudo)
    elif rel.tipo == "texto":
        paginas = _ler_texto_bytes(conteudo)
    else:
        raise ArquivoBloqueadoError(
            f"O tipo '{rel.tipo}' não possui leitor textual direto — use ExtratorImagem ou transcritor de áudio.",
            motivos=("tipo_sem_leitor_textual",),
        )

    return DocumentoLido(
        tipo=rel.tipo,
        formato=rel.formato,
        nome_arquivo=Path(nome).name,
        paginas=paginas,
        sha256=sha256,
    )
