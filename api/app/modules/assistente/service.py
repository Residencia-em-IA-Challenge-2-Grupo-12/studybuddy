# Camada de negócio: escolhe o pipeline e converte o resultado para o contrato da API.
import time
from dataclasses import asdict

from app.core.config import settings
from app.modules.agentes import orquestrador
from app.modules.guardrails import verificar_guardrails
from app.modules.rag import classico, repository
from app.modules.rag.resultado import Resultado

from .schemas import EventoOut, InfoOut, ReferenciaOut, RespostaOut

PIPELINES = {"classico": classico.responder, "agentes": orquestrador.responder}


def pipeline_ativo(pedido: str | None = None) -> str:
    nome = pedido or settings.pipeline
    if nome not in PIPELINES:
        raise ValueError(f"PIPELINE inválido: {nome!r} (use 'classico' ou 'agentes')")
    return nome


def responder(pergunta: str, pipeline: str | None = None) -> RespostaOut:
    nome = pipeline_ativo(pipeline)

    # Guardrails ([4.8]) antes de qualquer pipeline: regras, depois o gatekeeper (LLM). Bloqueada, não passa daqui.
    inicio = time.perf_counter()
    rastro_guardrails = []
    veredito = verificar_guardrails(pergunta, rastro=rastro_guardrails)
    segundos_guardrail = round(time.perf_counter() - inicio, 4)
    rastro_out = [EventoOut(**asdict(e)) for e in rastro_guardrails]

    if not veredito.permitido:
        return RespostaOut(
            pipeline=nome, pergunta=pergunta, resposta=veredito.resposta_bloqueio or "", fontes=[], d1=None,
            barrada_pelo_porteiro=False, chamadas_llm=0, diagnostico=None, verificacao=None,
            veredito=veredito.model_dump(), latencia_s=segundos_guardrail, rastro=rastro_out,
        )

    r: Resultado = PIPELINES[nome](pergunta)
    r.veredito = veredito.model_dump()
    return RespostaOut(
        pipeline=r.pipeline, pergunta=r.pergunta, resposta=r.resposta, fontes=r.fontes,
        referencias=[ReferenciaOut(**ref) for ref in r.referencias], d1=r.d1,
        barrada_pelo_porteiro=r.barrada_pelo_porteiro, sem_evidencia=r.sem_evidencia, chamadas_llm=r.chamadas_llm, diagnostico=r.diagnostico, verificacao=r.verificacao,
        veredito=r.veredito, latencia_s=r.latencia_s, rastro=rastro_out + [EventoOut(**asdict(e)) for e in r.rastro],
    )


def info() -> InfoOut:
    agentes = pipeline_ativo() == "agentes"
    estado = repository.estado_colecao_ativa() or {}
    return InfoOut(
        pipeline=pipeline_ativo(), llm=settings.ollama_llm_model,
        triagem=settings.ollama_triagem_model if agentes else None,
        embedding=str(estado.get("embedding_model") or settings.ollama_embedding_model), top_k=settings.top_k,
        porteiro_tau=repository.corte_porteiro(),
        colecao=repository.colecao_ativa(),
        versao_indice=estado.get("versao"),
    )
