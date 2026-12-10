"""Extração de check-in falado, sem persistência de áudio ou de respostas."""

import asyncio
import io
import wave
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

from fastapi import Depends, Header, HTTPException, Response, UploadFile

from app.core.config import settings
from app.dependencias import get_estudante_id
from app.modules.agentes.contratos import CheckInExtraido
from app.modules.conta.sessao import token_do_header

from .checkin_audio import ExtratorCheckInAudio
from .guardrails_arquivo import ArquivoBloqueadoError

LIMITE_BYTES = 10 * 1024 * 1024
LIMITE_SEGUNDOS = 600
PRAZO_S = 180
_vagas = BoundedSemaphore(2)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="checkin-voz")


def _extrator() -> ExtratorCheckInAudio:
    return ExtratorCheckInAudio()


def _processar(extrator, conteudo: bytes, estudante_id: str):
    try:
        with wave.open(io.BytesIO(conteudo)) as audio:
            quadros = audio.getnframes()
            limite_s = min(LIMITE_SEGUNDOS, settings.arquivo_audio_max_segundos)
            if quadros > audio.getframerate() * limite_s:
                return 400, f"O áudio excede {limite_s} segundos."
            if not quadros or len(audio.readframes(quadros)) != quadros * audio.getnchannels() * audio.getsampwidth():
                return 400, "O áudio está vazio ou incompleto."
    except (wave.Error, EOFError, ValueError):
        return 415, "Envie uma gravação WAV PCM válida."

    try:
        return 200, extrator.extrair_audio(conteudo, estudante_id=estudante_id, nome_arquivo="checkin.wav")
    except ArquivoBloqueadoError:
        return 422, "Não foi possível extrair informações desse áudio. Grave de novo ou preencha manualmente."
    except TimeoutError:
        return 504, "O processamento do áudio excedeu o tempo limite."
    except Exception:
        # Erros de provedores podem conter trechos da resposta. A fronteira HTTP só expõe mensagens fixas.
        return 503, "O serviço de voz está indisponível. Você pode preencher manualmente."


async def extrair_checkin_audio(
    arquivo: UploadFile,
    response: Response,
    estudante_id: str = Depends(get_estudante_id),
    authorization: str | None = Header(default=None),
    extrator: ExtratorCheckInAudio = Depends(_extrator),
) -> CheckInExtraido:
    if token_do_header(authorization) is None:
        raise HTTPException(401, "Entre na sua conta para usar o microfone.", headers={"WWW-Authenticate": "Bearer"})
    if not _vagas.acquire(blocking=False):
        raise HTTPException(429, "O serviço de voz está ocupado. Tente novamente em instantes.")
    try:
        limite = min(LIMITE_BYTES, settings.arquivo_max_bytes)
        try:
            conteudo = await arquivo.read(limite + 1)
        finally:
            await arquivo.close()
        if not conteudo:
            raise HTTPException(400, "Envie uma gravação com áudio.")
        if len(conteudo) > limite:
            raise HTTPException(413, "A gravação excede o limite de upload.")
        trabalho = _executor.submit(_processar, extrator, conteudo, estudante_id)
    except BaseException:
        _vagas.release()
        raise
    # A vaga pertence ao trabalho, inclusive se o navegador cancelar ou o prazo HTTP expirar.
    trabalho.add_done_callback(lambda _: _vagas.release())
    try:
        codigo, resultado = await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(trabalho)), PRAZO_S)
    except TimeoutError:
        raise HTTPException(504, "O processamento do áudio excedeu o tempo limite.") from None
    if codigo != 200:
        raise HTTPException(codigo, resultado)
    response.headers["Cache-Control"] = "no-store"
    return resultado
