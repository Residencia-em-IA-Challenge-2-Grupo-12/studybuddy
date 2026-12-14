# Camada de apresentação: rotas HTTP do assistente.
from __future__ import annotations

from collections.abc import Callable

import httpx
import ollama
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from app.dependencias import (
    get_corte_tau_material,
    get_estudante_id,
    get_gerador_material,
    get_repositorio_estudante,
    get_repositorio_sessao,
    get_repositorio_vetorial,
)
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.maestro.service import conversar, pipeline_padrao
from app.modules.maestro.sessao import RepositorioSessao
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector

from . import service
from .schemas import InfoOut, PerguntaIn, RespostaOut

router = APIRouter(prefix="/assistente", tags=["assistente"])



@router.get("/info", response_model=InfoOut)
def info():
    """Qual pipeline este servidor roda e com quais modelos."""
    return service.info()


@router.post("/perguntar", response_model=RespostaOut)
async def perguntar(
    dados: PerguntaIn,
    estudante_id: str = Depends(get_estudante_id),
    repositorio_materiais: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
    gerador_material: Callable[[str, str], str] | None = Depends(get_gerador_material),
    corte_tau_material: float | None = Depends(get_corte_tau_material),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    sessoes: RepositorioSessao = Depends(get_repositorio_sessao),
):
    """Responde usando a base de artigos ou a coleção isolada de materiais do estudante, e guarda a conversa."""
    def responder(texto: str) -> RespostaOut:
        return service.responder(
            texto,
            dados.pipeline,
            estudante_id=estudante_id,
            repositorio_materiais=repositorio_materiais,
            gerador_material=gerador_material,
            corte_tau_material=corte_tau_material,
        )

    try:
        return await run_in_threadpool(
            conversar, sessoes, repo, estudante_id, dados.pergunta,
            sessao_id=dados.sessao_id, pipeline=pipeline_padrao(dados.pipeline), responder=responder,
        )
    except httpx.TimeoutException as exc:
        raise HTTPException(status_code=504, detail="O assistente demorou para responder. Tente novamente.") from exc
    except (httpx.HTTPStatusError, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
        raise HTTPException(
            status_code=503, detail="O assistente está temporariamente indisponível. Tente novamente em instantes.",
        ) from exc
    except (RuntimeError, ConnectionError, ollama.ResponseError, ollama.RequestError) as exc:
        # índice ausente (RuntimeError), Ollama fora do ar (ConnectionError), modelo não baixado (ResponseError)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
