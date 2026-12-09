"""Fábricas de modelos por papel. Os papéis de texto podem usar um servidor compatível em dev/eval."""

from functools import lru_cache

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_ollama import ChatOllama

from app.core.config import Settings, settings
from app.core.rastreio import rastreado

from .openai_compat import ChatOpenAICompat, formato_estruturado


class ProvedorLLM:
    def __init__(self, config: Settings):
        if config.llm_provedor == "openai_compat" and not config.llm_permitir_remoto_dev:
            raise ValueError("LLM_PROVEDOR=openai_compat exige LLM_PERMITIR_REMOTO_DEV=true em dev/eval.")
        self.config = config

    def chat(
        self, modelo: str, *, formato: dict | None = None, timeout: float,
        max_tokens: int | None = None, reasoning: bool | None = False,
        substituir_modelo: bool = True,
    ) -> BaseChatModel:
        config = self.config
        if config.llm_provedor == "ollama":
            return ChatOllama(
                model=modelo, temperature=config.llm_temperature, reasoning=reasoning, format=formato or "",
                num_predict=max_tokens, base_url=config.ollama_base_url, client_kwargs={"timeout": timeout},
            )
        segredo = config.llm_openai_compat_api_key
        chave = segredo.get_secret_value() if segredo else ""
        headers = {"Authorization": f"Bearer {chave}"} if chave else {}
        effort = (config.llm_openai_compat_reasoning_effort or "").strip() or None
        return ChatOpenAICompat(
            model=(config.llm_openai_compat_model or modelo) if substituir_modelo else modelo,
            base_url=config.llm_openai_compat_base_url,
            response_format=formato_estruturado(formato) if formato else None,
            max_tokens=config.llm_openai_compat_max_tokens,
            temperature=config.llm_temperature,
            reasoning_effort=effort,
            client=httpx.Client(timeout=timeout, headers=headers),
        )


@lru_cache
@rastreado("gerador")
def gerador():
    return ProvedorLLM(settings).chat(settings.ollama_llm_model, timeout=settings.ollama_timeout_llm)


@lru_cache
@rastreado("communication")
def communication():
    return ProvedorLLM(settings).chat(settings.ollama_communication_model, timeout=settings.ollama_timeout_llm)


@lru_cache
@rastreado("triagem")
def triagem():
    from app.modules.agentes.triagem import ESQUEMA_DIAGNOSTICO

    return ProvedorLLM(settings).chat(
        settings.ollama_triagem_model, formato=ESQUEMA_DIAGNOSTICO, timeout=settings.ollama_timeout_llm,
    )


@lru_cache
@rastreado("analysis")
def analysis(modelo: str | None = None):
    from app.modules.agentes.analysis.justificativa import ESQUEMA_JUSTIFICATIVA

    return ProvedorLLM(settings).chat(
        modelo or settings.ollama_analysis_model, formato=ESQUEMA_JUSTIFICATIVA,
        timeout=settings.ollama_timeout_llm, substituir_modelo=modelo is None,
    )


@lru_cache
@rastreado("research")
def research(modelo: str | None = None):
    from app.modules.agentes.research.agente import ESQUEMA_RESEARCH

    return ProvedorLLM(settings).chat(
        modelo or settings.ollama_research_model, formato=ESQUEMA_RESEARCH,
        timeout=settings.ollama_timeout_llm, substituir_modelo=modelo is None,
    )


@lru_cache
@rastreado("guardrails")
def guardrails():
    from app.modules.agentes.guardrails import ESQUEMA_GUARDRAILS

    return ProvedorLLM(settings).chat(
        settings.ollama_guardrails_model, formato=ESQUEMA_GUARDRAILS, timeout=settings.ollama_timeout_guardrails,
    )


@lru_cache
@rastreado("guardrails_fallback")
def guardrails_fallback():
    from app.modules.agentes.guardrails import ESQUEMA_GUARDRAILS

    return ProvedorLLM(settings).chat(
        settings.ollama_guardrails_fallback_model, formato=ESQUEMA_GUARDRAILS, timeout=settings.ollama_timeout_guardrails,
    )


@lru_cache
@rastreado("guardrails_veredito")
def guardrails_veredito():
    from app.modules.agentes.guardrails import ESQUEMA_VEREDITO_GATEKEEPER

    return ProvedorLLM(settings).chat(
        settings.ollama_guardrails_model, formato=ESQUEMA_VEREDITO_GATEKEEPER,
        timeout=settings.ollama_timeout_guardrails, max_tokens=settings.ollama_guardrails_max_tokens,
    )


@lru_cache
@rastreado("moderacao")
def moderacao():
    from app.modules.agentes.guardrails import ESQUEMA_HATE_SPEECH, eh_modelo_llama_guard

    provedor = ProvedorLLM(settings)
    modelo = settings.ollama_moderacao_model
    if settings.llm_provedor == "ollama" and eh_modelo_llama_guard(modelo):
        return provedor.chat(modelo, timeout=settings.ollama_timeout_guardrails, reasoning=None)
    return provedor.chat(
        modelo, formato=ESQUEMA_HATE_SPEECH, timeout=settings.ollama_timeout_guardrails,
        max_tokens=settings.ollama_guardrails_max_tokens,
    )


@lru_cache
@rastreado("multimodal")
def multimodal():
    """Modelo multimodal principal (visão em PDFs escaneados e imagens), com saída JSON estruturada."""
    from app.modules.multimodal.contratos import ExtracaoDocumento

    return ChatOllama(
        model=settings.ollama_multimodal_model,
        temperature=0.0,
        reasoning=False,
        format=ExtracaoDocumento.model_json_schema(),
        keep_alive=settings.ollama_multimodal_keep_alive,
        base_url=settings.ollama_base_url,
        client_kwargs={"timeout": settings.ollama_timeout_multimodal},
    )


@lru_cache
@rastreado("multimodal_fallback")
def multimodal_fallback():
    """Alternativa multimodal de menor latência (visão + áudio nativo no Ollama)."""
    from app.modules.multimodal.contratos import ExtracaoDocumento

    return ChatOllama(
        model=settings.ollama_multimodal_fallback_model,
        temperature=0.0,
        reasoning=False,
        format=ExtracaoDocumento.model_json_schema(),
        keep_alive=settings.ollama_multimodal_keep_alive,
        base_url=settings.ollama_base_url,
        client_kwargs={"timeout": settings.ollama_timeout_multimodal},
    )
