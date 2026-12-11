"""Rotas HTTP de upload multimodal e confirmação no acervo do estudante (`/multimodal/*`)."""

from __future__ import annotations

from datetime import date
from urllib.error import URLError

import httpx
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Response, UploadFile
from ollama import ResponseError as ErroOllama
from psycopg import Error as ErroPostgres
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.conta.sessao import token_do_header
from app.core.limite_upload import mensagem_limite
from app.modules.agentes.contratos import CheckInExtraido, ExtratorDocumentos, ResultadoExtracao
from app.modules.estudante.repositorio import RepositorioEstudante
from app.dependencias import (
    get_cache_paginas,
    get_estudante_id,
    get_extrator_checkin_audio,
    get_extrator_documentos,
    get_repositorio_estudante,
    get_repositorio_vetorial,
    get_transcritor_mensagem,
)

from app.modules.metricas import service as metricas_service

from . import service
from .checkin_audio_http import extrair_checkin_audio
from .guardrails_arquivo import ArquivoBloqueadoError
from .imagem import ImagemInvalidaError
from .leitor_pdf import PDFInvalidoError
from .repositorio_materiais import RepositorioMateriaisPgvector
from .schemas import (
    CheckInAudioOut,
    ConfirmarExtracaoIn,
    ConfirmarExtracaoOut,
    DocumentoMetadadosOut,
    TranscricaoOut,
)

router = APIRouter(prefix="/multimodal", tags=["multimodal"])
router.add_api_route("/checkin-audio/extrair", extrair_checkin_audio, methods=["POST"], response_model=CheckInExtraido)

_BLOCO_LEITURA = 1024 * 1024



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



@router.post("/extrair", response_model=ResultadoExtracao)
async def extrair_documento(
    response: Response,
    arquivo: UploadFile = File(...),
    pedido: str | None = Form(default=None),
    semana_inicio: date | None = Form(default=None),
    estudante_id: str = Depends(get_estudante_id),
    extrator: ExtratorDocumentos | None = Depends(get_extrator_documentos),
    cache_paginas: service.CachePaginasPendentes = Depends(get_cache_paginas),
    repo_estudante: RepositorioEstudante = Depends(get_repositorio_estudante),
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

    metricas_service.registrar_evento(repo_estudante, estudante_id, "upload_processado",
                                      {"segundos": round(duracao_s, 4)})  # M-04 ([11.4])
    response.headers["X-Processing-Time-S"] = f"{duracao_s:.4f}"
    return resultado


@router.post("/confirmar", response_model=ConfirmarExtracaoOut)
def confirmar_extracao(
    dados: ConfirmarExtracaoIn,
    response: Response,
    authorization: str | None = Header(default=None),
    estudante_id: str = Depends(get_estudante_id),
    repo_estudante: RepositorioEstudante = Depends(get_repositorio_estudante),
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
            exigir_conta=bool(settings.database_url.strip() and (settings.auth_obrigatoria or token_do_header(authorization))),
        )
    except ContaIndisponivelError as exc:
        raise HTTPException(401, detail="Sessão inválida ou expirada.", headers={"WWW-Authenticate": "Bearer"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RuntimeError, ErroPostgres, URLError, ConnectionError, TimeoutError, httpx.HTTPError, ErroOllama):
        raise HTTPException(status_code=503, detail="A confirmação ou indexação do documento está indisponível.") from None

    response.headers["X-Processing-Time-S"] = f"{saida.tempo_processamento_s:.4f}"
    return saida


@router.post("/checkin-audio", response_model=CheckInAudioOut)
async def checkin_audio(
    response: Response,
    arquivo: UploadFile = File(...),
    estudante_id: str = Depends(get_estudante_id),
    extrator=Depends(get_extrator_checkin_audio),
):
    """Recebe áudio em memória (nunca persiste), transcreve, aplica guardrails e devolve campos revisáveis ([19.1])."""
    try:
        conteudo = await _ler_com_limite(arquivo, settings.arquivo_max_bytes)
    finally:
        await arquivo.close()
    try:
        saida = await run_in_threadpool(
            service.processar_checkin_audio,
            conteudo,
            estudante_id=estudante_id,
            nome_arquivo=arquivo.filename,
            extrator=extrator,
        )
    except ArquivoBloqueadoError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError:
        raise HTTPException(status_code=504, detail="O processamento do áudio excedeu o tempo limite.") from None
    except (RuntimeError, URLError, ConnectionError, httpx.HTTPError, ErroOllama):
        raise HTTPException(status_code=503, detail="O serviço de voz está indisponível. Preencha manualmente.") from None

    response.headers["Cache-Control"] = "no-store"
    return saida


@router.post("/transcrever", response_model=TranscricaoOut)
async def transcrever(
    response: Response,
    arquivo: UploadFile = File(...),
    _estudante_id: str = Depends(get_estudante_id),
    extrator=Depends(get_transcritor_mensagem),
):
    """Mensagem falada do chat -> texto revisável. O áudio fica só em memória; quem envia a mensagem é o estudante."""
    try:
        conteudo = await _ler_com_limite(arquivo, settings.arquivo_max_bytes)
    finally:
        await arquivo.close()
    try:
        saida = await run_in_threadpool(service.transcrever_mensagem, conteudo, extrator=extrator)
    except ArquivoBloqueadoError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except TimeoutError:
        raise HTTPException(status_code=504, detail="A transcrição excedeu o tempo limite.") from None
    except (RuntimeError, URLError, ConnectionError, httpx.HTTPError, ErroOllama):
        raise HTTPException(status_code=503, detail="O serviço de voz está indisponível. Digite a mensagem.") from None

    response.headers["Cache-Control"] = "no-store"
    return saida


@router.get("/documentos", response_model=list[str])
def listar_documentos(
    estudante_id: str = Depends(get_estudante_id),
    repo_vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
):
    """Ids dos documentos indexados do estudante (inclusive os confirmados sem material vinculado)."""
    return service.listar_documentos(repo_vetorial, estudante_id)


@router.get("/documentos/metadados", response_model=list[DocumentoMetadadosOut])
def listar_documentos_metadados(
    estudante_id: str = Depends(get_estudante_id),
    repo_vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
):
    """Metadados dos documentos enviados pelo estudante (arquivo, tipo, data, trechos e materiais vinculados)."""
    return service.listar_documentos_metadados(repo_vetorial, estudante_id)


@router.delete("/documentos/{documento_id}", status_code=204)
def apagar_documento(
    documento_id: str,
    estudante_id: str = Depends(get_estudante_id),
    repo_vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
):
    """Apaga um documento enviado e todos os seus trechos da busca (os materiais do plano continuam)."""
    try:
        service.apagar_documento(repo_vetorial, estudante_id, documento_id)
    except service.DocumentoNaoEncontrado:
        raise HTTPException(status_code=404, detail="Documento não encontrado.") from None
    return Response(status_code=204)
