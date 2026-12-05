"""Rotas HTTP de upload multimodal e confirmação no acervo do estudante (`/multimodal/*`)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from app.core.config import settings
from app.modules.agentes.contratos import ExtratorDocumentos, ResultadoExtracao
from app.modules.agentes.research.banco import RepositorioEstudante
from app.modules.fluxo.router import get_estudante_id, get_repositorio

from . import service
from .guardrails_arquivo import ArquivoBloqueadoError
from .imagem import ImagemInvalidaError
from .leitor_pdf import PDFInvalidoError
from .repositorio_materiais import RepositorioMateriaisChroma
from .schemas import ConfirmarExtracaoIn, ConfirmarExtracaoOut

router = APIRouter(prefix="/multimodal", tags=["multimodal"])

_CACHE_PAGINAS = service.CachePaginasPendentes()


def get_repositorio_vetorial() -> RepositorioMateriaisChroma:
    """Dependência injetável do repositório vetorial isolado por estudante (sobrescrevível nos testes)."""
    return RepositorioMateriaisChroma(persist_directory=settings.chroma_dir)


def get_extrator_documentos() -> ExtratorDocumentos | None:
    """Dependência injetável de extrator (None = `ExtratorPDF`/`ExtratorImagem`; testes podem usar `ExtratorFake`)."""
    return None


def get_cache_paginas() -> service.CachePaginasPendentes:
    """Cache temporário de páginas de PDF entre `/extrair` e `/confirmar`."""
    return _CACHE_PAGINAS


@router.post("/extrair", response_model=ResultadoExtracao)
async def extrair_documento(
    response: Response,
    arquivo: UploadFile = File(...),
    pedido: str | None = Form(default=None),
    semana_inicio: date | None = Form(default=None),
    estudante_id: str = Depends(get_estudante_id),
    extrator: ExtratorDocumentos | None = Depends(get_extrator_documentos),
    cache_paginas: service.CachePaginasPendentes = Depends(get_cache_paginas),
):
    """Recebe PDF ou imagem, aplica guardrails de arquivo/pedido, extrai dados e registra o tempo no log."""
    conteudo = await arquivo.read()
    try:
        resultado, duracao_s = service.extrair_upload(
            conteudo,
            nome_arquivo=arquivo.filename,
            estudante_id=estudante_id,
            pedido=pedido,
            semana_inicio=semana_inicio,
            extrator=extrator,
            cache_paginas=cache_paginas,
        )
    except (ArquivoBloqueadoError, PDFInvalidoError, ImagemInvalidaError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    response.headers["X-Processing-Time-S"] = f"{duracao_s:.4f}"
    return resultado


@router.post("/confirmar", response_model=ConfirmarExtracaoOut)
def confirmar_extracao(
    dados: ConfirmarExtracaoIn,
    response: Response,
    estudante_id: str = Depends(get_estudante_id),
    repo_estudante: RepositorioEstudante = Depends(get_repositorio),
    repo_vetorial: RepositorioMateriaisChroma = Depends(get_repositorio_vetorial),
    cache_paginas: service.CachePaginasPendentes = Depends(get_cache_paginas),
):
    """Salva o que o estudante aprovou no acervo local (materiais/prazos) e na coleção vetorial isolada."""
    try:
        saida = service.confirmar_extracao(
            dados,
            estudante_id=estudante_id,
            repo_estudante=repo_estudante,
            repo_vetorial=repo_vetorial,
            cache_paginas=cache_paginas,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    response.headers["X-Processing-Time-S"] = f"{saida.tempo_processamento_s:.4f}"
    return saida
