"""Leitura de PDFs por página com `pypdf` (sem LLM) e detecção de páginas que exigem visão ([6.2]).

Responsabilidades:
1. Extrair texto página a página com `pypdf`.
2. Identificar páginas sem texto selecionável (PDF escaneado) ou com tabela quebrada.
3. Extrair/redimensionar a imagem da página (via imagens embutidas no PDF ou renderizador injetado)
   para envio ao modelo de visão escolhido na [6.0].
"""

from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.config import settings

from .guardrails_arquivo import ArquivoBloqueadoError, validar_arquivo

MotivoVisao = Literal["sem_texto", "tabela_quebrada"]

_ALNUM = re.compile(r"[A-Za-zÀ-ÿ0-9]")
_DATA_ISOLADA = re.compile(r"^\d{1,2}/\d{1,2}(?:/\d{2,4})?$")
_HORA_ISOLADA = re.compile(r"^\d{1,2}[:h]\d{2}(?:\s*[-–aàs]+\s*\d{1,2}[:h]\d{2})?$", re.IGNORECASE)


class PDFInvalidoError(ArquivoBloqueadoError):
    """PDF ausente, corrompido, protegido por senha, com conteúdo ativo ou acima dos limites."""


@dataclass(frozen=True)
class PaginaPDFExtraida:
    numero: int
    texto: str
    precisa_visao: bool = False
    motivo_visao: MotivoVisao | None = None
    imagem_bytes: bytes | None = None


def detectar_tabela_quebrada(texto: str) -> bool:
    """Heurística determinística para detectar tabelas fragmentadas na extração textual do PDF.

    Quando o `pypdf` quebra células de uma tabela em linhas isoladas (ex.: cada coluna vira uma
    linha curta com apenas 1-2 tokens, ou datas/horários aparecem sozinhos em linhas separadas
    sem contexto da disciplina), o caminho de visão reconstrói o alinhamento visual com muito mais
    fidelidade.
    """
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    if len(linhas) < 6:
        return False

    curtas = sum(1 for l in linhas if len(l.split()) <= 2 and "|" not in l)
    datas_ou_horas_soltas = sum(
        1 for l in linhas if _DATA_ISOLADA.match(l) or _HORA_ISOLADA.match(l)
    )
    razao_curtas = curtas / len(linhas)

    # Tabela fragmentada: maioria das linhas tem 1-2 palavras soltas e há datas/horários órfãos
    if razao_curtas >= 0.65 and datas_ou_horas_soltas >= 2:
        return True
    # Ou bloco longo quase inteiro de células quebradas em linhas de 1-2 tokens sem separadores
    if len(linhas) >= 10 and razao_curtas >= 0.80:
        return True
    return False


def _redimensionar_png(imagem_bytes: bytes, resolucao_max: int | None) -> bytes:
    """Normaliza imagem para PNG RGB e reduz proporcionalmente se passar de `resolucao_max`."""
    from PIL import Image

    with Image.open(io.BytesIO(imagem_bytes)) as im:
        rgb = im.convert("RGB")
        if resolucao_max is not None:
            largura, altura = rgb.size
            maior = max(largura, altura)
            if maior > resolucao_max:
                escala = resolucao_max / maior
                nova = (max(1, int(round(largura * escala))), max(1, int(round(altura * escala))))
                rgb = rgb.resize(nova, Image.Resampling.LANCZOS)
        saida = io.BytesIO()
        rgb.save(saida, format="PNG", optimize=True)
        return saida.getvalue()


def _extrair_imagem_embutida(pagina, resolucao_max: int | None) -> bytes | None:
    """Extrai a maior imagem embutida na página do PDF (caso típico de PDFs escaneados)."""
    try:
        imagens = list(pagina.images)
    except Exception:  # noqa: BLE001
        return None
    if not imagens:
        return None

    melhor: bytes | None = None
    for img in imagens:
        dados = getattr(img, "data", None)
        if dados and (melhor is None or len(dados) > len(melhor)):
            melhor = dados
    if not melhor:
        return None
    try:
        return _redimensionar_png(melhor, resolucao_max)
    except Exception:  # noqa: BLE001
        return melhor


def ler_pdf(
    origem: str | Path | bytes,
    *,
    resolucao_max: int | None = 1200,
    renderizador_pagina: Callable[[bytes, int], bytes | None] | None = None,
    max_bytes: int | None = None,
    max_paginas: int | None = None,
) -> tuple[list[PaginaPDFExtraida], str]:
    """Lê um PDF (caminho ou bytes) com `pypdf` após guardrails de arquivo, devolvendo `(paginas, sha256_hex)`."""
    limite_bytes = max_bytes if max_bytes is not None else settings.arquivo_max_bytes
    if isinstance(origem, (str, Path)):
        caminho = Path(origem)
        try:
            tamanho = caminho.stat().st_size
        except OSError as exc:
            raise PDFInvalidoError(f"Não foi possível acessar o PDF: {caminho}") from exc
        if not caminho.is_file():
            raise PDFInvalidoError(f"O caminho informado não é um arquivo: {caminho}")
        if tamanho > limite_bytes:
            raise PDFInvalidoError(
                f"Arquivo grande demais ({tamanho / (1024 * 1024):.2f} MiB): limite máximo de "
                f"{limite_bytes / (1024 * 1024):.1f} MiB.",
                motivos=("tamanho_excedido",),
            )
        conteudo = caminho.read_bytes()
    else:
        conteudo = bytes(origem)

    try:
        validar_arquivo(
            conteudo,
            tipo_esperado="pdf",
            max_bytes=limite_bytes,
            max_paginas=max_paginas,
        )
    except ArquivoBloqueadoError as exc:
        raise PDFInvalidoError(str(exc), categoria=exc.categoria, motivos=exc.motivos) from exc

    sha256 = hashlib.sha256(conteudo).hexdigest()

    try:
        leitor = PdfReader(io.BytesIO(conteudo))
        paginas: list[PaginaPDFExtraida] = []
        for idx, pagina in enumerate(leitor.pages, start=1):
            texto = (pagina.extract_text() or "").strip()
            alnum = len(_ALNUM.findall(texto))
            sem_texto = alnum < 10
            quebrada = (not sem_texto) and detectar_tabela_quebrada(texto)

            precisa_visao = sem_texto or quebrada
            motivo: MotivoVisao | None = "sem_texto" if sem_texto else ("tabela_quebrada" if quebrada else None)

            imagem_bytes: bytes | None = None
            if precisa_visao:
                imagem_bytes = _extrair_imagem_embutida(pagina, resolucao_max)
                if imagem_bytes is None and renderizador_pagina is not None:
                    bruta = renderizador_pagina(conteudo, idx)
                    if bruta:
                        imagem_bytes = _redimensionar_png(bruta, resolucao_max)

            paginas.append(
                PaginaPDFExtraida(
                    numero=idx,
                    texto=texto,
                    precisa_visao=precisa_visao,
                    motivo_visao=motivo,
                    imagem_bytes=imagem_bytes,
                )
            )
    except PDFInvalidoError:
        raise
    except (PdfReadError, TypeError, ValueError) as exc:
        raise PDFInvalidoError(f"PDF corrompido ou ilegível: {exc}") from exc

    return paginas, sha256
