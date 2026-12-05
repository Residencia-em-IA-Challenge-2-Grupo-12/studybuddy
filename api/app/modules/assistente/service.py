# Camada de negócio: escolhe o pipeline, integra materiais do estudante e converte para o contrato da API.
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict

from app.core.config import settings
from app.modules.agentes import orquestrador
from app.modules.agentes.triagem import BASE_MATERIAIS, decidir_base
from app.modules.guardrails import Categoria, FRASE_BLOQUEIO, avaliar
from app.modules.multimodal.consulta_material import responder_sobre_material
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisChroma
from app.modules.rag import classico, repository
from app.modules.rag.resultado import Evento, Resultado

from .schemas import EventoOut, InfoOut, OrigemFonte, RespostaOut

PIPELINES = {"classico": classico.responder, "agentes": orquestrador.responder}


def pipeline_ativo(pedido: str | None = None) -> str:
    nome = pedido or settings.pipeline
    if nome not in PIPELINES:
        raise ValueError(f"PIPELINE inválido: {nome!r} (use 'classico' ou 'agentes')")
    return nome


def responder(
    pergunta: str,
    pipeline: str | None = None,
    *,
    estudante_id: str | None = None,
    repositorio_materiais: RepositorioMateriaisChroma | None = None,
    gerador_material: Callable[[str, str], str] | None = None,
    corte_tau_material: float | None = None,
) -> RespostaOut:
    nome = pipeline_ativo(pipeline)

    inicio = time.perf_counter()
    veredito = avaliar(pergunta)
    segundos_guardrail = round(time.perf_counter() - inicio, 4)

    if veredito.categoria is Categoria.INJECTION:
        return RespostaOut(
            pipeline=nome,
            pergunta=pergunta,
            resposta=FRASE_BLOQUEIO,
            fontes=[],
            origem_fonte="nenhuma",
            d1=None,
            barrada_pelo_porteiro=False,
            chamadas_llm=0,
            diagnostico=None,
            verificacao=None,
            veredito=veredito.para_dict(),
            latencia_s=segundos_guardrail,
            rastro=[
                EventoOut(
                    agente="Guardrail",
                    acao="bloqueou a pergunta",
                    detalhe="; ".join(veredito.motivos),
                    segundos=segundos_guardrail,
                )
            ],
        )

    if nome == "agentes":
        r: Resultado = PIPELINES["agentes"](
            pergunta,
            estudante_id=estudante_id,
            repositorio_materiais=repositorio_materiais,
            gerador_material=gerador_material,
            corte_tau_material=corte_tau_material,
        )
    else:
        roteado_material = False
        if estudante_id and repositorio_materiais is not None:
            possui_materiais = repositorio_materiais.contar_trechos(estudante_id) > 0
            if decidir_base(pergunta, possui_materiais=possui_materiais) == BASE_MATERIAIS:
                r = responder_sobre_material(
                    estudante_id,
                    pergunta,
                    repositorio=repositorio_materiais,
                    gerador=gerador_material,
                    corte_tau=corte_tau_material,
                )
                r.rastro.insert(
                    0,
                    Evento(
                        "Roteador",
                        "roteou para materiais do estudante",
                        f"coleção exclusiva de '{estudante_id}'",
                        0.0,
                    ),
                )
                roteado_material = True
        if not roteado_material:
            r = PIPELINES["classico"](pergunta)

    origem_fonte: OrigemFonte = "material_estudante" if r.pipeline == "materiais" else "base_artigos"
    r.veredito = veredito.para_dict()
    return RespostaOut(
        pipeline=nome,
        pergunta=r.pergunta,
        resposta=r.resposta,
        fontes=r.fontes,
        origem_fonte=origem_fonte,
        d1=r.d1,
        barrada_pelo_porteiro=r.barrada_pelo_porteiro,
        chamadas_llm=r.chamadas_llm,
        diagnostico=r.diagnostico,
        verificacao=r.verificacao,
        veredito=r.veredito,
        latencia_s=r.latencia_s,
        rastro=[EventoOut(**asdict(e)) for e in r.rastro],
    )


def info() -> InfoOut:
    agentes = pipeline_ativo() == "agentes"
    estado = repository.estado_colecao_ativa() or {}
    return InfoOut(
        pipeline=pipeline_ativo(),
        llm=settings.ollama_llm_model,
        triagem=settings.ollama_triagem_model if agentes else None,
        embedding=str(estado.get("embedding_model") or settings.ollama_embedding_model),
        top_k=settings.top_k,
        porteiro_tau=repository.corte_porteiro(),
        colecao=repository.colecao_ativa(),
        versao_indice=estado.get("versao"),
    )
