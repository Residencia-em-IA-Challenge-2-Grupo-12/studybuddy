"""Rotas HTTP de upload multimodal e confirmação no acervo do estudante (`/multimodal/*`)."""

from __future__ import annotations

from datetime import date
from urllib.error import URLError

import httpx
from ollama import ResponseError as ErroOllama
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from psycopg import Error as ErroPostgres
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.limite_upload import mensagem_limite
from app.modules.agentes.contratos import CheckInExtraido, ExtratorDocumentos, ResultadoExtracao
from app.modules.agentes.research.banco import RepositorioEstudante
from app.modules.fluxo.router import get_estudante_id, get_repositorio, get_repositorio_vetorial  # noqa: F401

from . import service
from .checkin_audio_http import extrair_checkin_audio
from .guardrails_arquivo import ArquivoBloqueadoError
from .imagem import ImagemInvalidaError
from .leitor_pdf import PDFInvalidoError
from .repositorio_materiais import RepositorioMateriaisPgvector
from .schemas import ConfirmarExtracaoIn, ConfirmarExtracaoOut

router = APIRouter(prefix="/multimodal", tags=["multimodal"])
router.add_api_route("/checkin-audio/extrair", extrair_checkin_audio, methods=["POST"], response_model=CheckInExtraido)

_BLOCO_LEITURA = 1024 * 1024

_CACHE_PAGINAS = service.CachePaginasPendentes()


def get_extrator_documentos() -> ExtratorDocumentos | None:
    """Dependência injetável de extrator (None = `ExtratorPDF`/`ExtratorImagem`; testes podem usar `ExtratorFake`)."""
    return None


async def _ler_com_limite(arquivo: UploadFile, limite: int) -> bytes:
    """Lê o upload em blocos e para assim que passa do limite (segunda barreira do [17.1])."""
    partes: list[bytes] = []
    total = 0
    while bloco := await arquivo.read(_BLOCO_LEITURA):
        total += len(bloco)
        if total > limite:
            raise HTTPException(status_code=413, detail=mensagem_limite())
        partes.append(bloco)
    return b"".join(partes)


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
    conteudo = await _ler_com_limite(arquivo, settings.arquivo_max_bytes)
    try:
        resultado, duracao_s = await run_in_threadpool(
            service.extrair_upload,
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
    except (RuntimeError, URLError, ConnectionError, TimeoutError, httpx.HTTPError, ErroOllama):
        raise HTTPException(status_code=503, detail="O serviço de extração está indisponível.") from None

    response.headers["X-Processing-Time-S"] = f"{duracao_s:.4f}"
    return resultado


@router.post("/confirmar", response_model=ConfirmarExtracaoOut)
def confirmar_extracao(
    dados: ConfirmarExtracaoIn,
    response: Response,
    estudante_id: str = Depends(get_estudante_id),
    repo_estudante: RepositorioEstudante = Depends(get_repositorio),
    repo_vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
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
    except (RuntimeError, ErroPostgres, URLError, ConnectionError, TimeoutError, httpx.HTTPError, ErroOllama):
        raise HTTPException(status_code=503, detail="A confirmação ou indexação do documento está indisponível.") from None

    response.headers["X-Processing-Time-S"] = f"{saida.tempo_processamento_s:.4f}"
    return saida


@router.get("/documentos", response_model=list[str])
def listar_documentos(
    estudante_id: str = Depends(get_estudante_id),
    repo_vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
):
    """Ids dos documentos indexados do estudante (inclusive os confirmados sem material vinculado)."""
    return repo_vetorial.listar_documentos(estudante_id)


@router.delete("/documentos/{documento_id}", status_code=204)
def apagar_documento(
    documento_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo_vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
):
    """Apaga um documento enviado e todos os seus trechos da busca (os materiais do plano continuam)."""
    if documento_id not in repo_vetorial.listar_documentos(estudante_id):
        raise HTTPException(status_code=404, detail="Documento não encontrado.")
    repo_vetorial.apagar_documento(estudante_id, documento_id)
    return Response(status_code=204)
