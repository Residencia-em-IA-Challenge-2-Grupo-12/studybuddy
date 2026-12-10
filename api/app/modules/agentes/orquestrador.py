"""Orquestrador do pipeline multiagente (código simples, sem LLM).

Pergunta
  -> Planejador busca a evidência (k=5 + porteiro). Longe da base: marca `sem_evidencia` e segue ([4.7]).
  -> Triagem diagnostica o estudante (problema, restrições, plano ou explicação, consultas).
  -> Planejador reúne evidências (pergunta + consultas da Triagem) e escreve a resposta no formato decidido.
  -> Verificador confere as citações (só regras, sem LLM), como no pipeline clássico.
Cada passo vira um Evento no rastro, que a API devolve e a demonstração imprime.
"""

import logging
import time
from collections.abc import Callable

from app.modules.rag.classico import conferir_citacoes
from app.modules.rag.resultado import Cronometro, Evento, Resultado

from .planejador import AgentePlanejador
from .triagem import BASE_MATERIAIS, AgenteTriagem

logger = logging.getLogger("studybuddy.agentes")


def _registrar(r: Resultado, evento: Evento) -> None:
    r.rastro.append(evento)
    logger.info("[%s] %s: %s (%.2fs)", evento.agente, evento.acao, evento.detalhe, evento.segundos)


def responder(
    pergunta: str,
    *,
    estudante_id: str | None = None,
    repositorio_materiais=None,
    gerador_material=None,
    corte_tau_material: float | None = None,
    responder_material: Callable[..., Resultado] | None = None,
) -> Resultado:
    """`responder_material` é a consulta aos materiais do estudante, injetada pela camada de aplicação."""
    triagem, planejador = AgenteTriagem(), AgentePlanejador()
    inicio = time.perf_counter()

    # 0. Roteamento Triagem/Maestro ([6.4]): pergunta sobre material enviado vs. base de artigos
    if estudante_id and repositorio_materiais is not None and responder_material is not None:
        possui_materiais = repositorio_materiais.contar_trechos(estudante_id) > 0
        rota_base = triagem.escolher_base(pergunta, possui_materiais=possui_materiais)
        if rota_base == BASE_MATERIAIS:
            res_mat = responder_material(
                estudante_id,
                pergunta,
                repositorio=repositorio_materiais,
                gerador=gerador_material,
                corte_tau=corte_tau_material,
            )
            res_mat.rastro.insert(
                0,
                Evento(
                    triagem.nome,
                    "roteou para materiais do estudante",
                    f"coleção exclusiva de '{estudante_id}'",
                    0.0,
                ),
            )
            return res_mat

    r = Resultado(pipeline="agentes", pergunta=pergunta)

    # 1. Evidência (porteiro rebaixado, [4.7]): o escopo é dos guardrails; aqui só marca se a base não cobre
    with Cronometro() as c:
        escopo = planejador.verificar_escopo(pergunta)
    r.trechos, r.d1, r.sem_evidencia = escopo.trechos, escopo.d1, escopo.barrada
    if escopo.barrada:
        _registrar(r, Evento(planejador.nome, "sem evidência na base",
                             f"d1={escopo.d1:.3f} acima do corte; segue sem recusar", c.segundos))
    else:
        _registrar(r, Evento(planejador.nome, "verificou a evidência",
                             f"pergunta dentro da base (d1={escopo.d1:.3f}); {len(escopo.trechos)} trechos", c.segundos))

    # 2. Triagem: diagnóstico do estudante
    with Cronometro() as c:
        diag = triagem.diagnosticar(pergunta)
    r.chamadas_llm += 1
    r.diagnostico = diag.para_dict()
    restricoes = "; ".join(f"{k}: {v}" for k, v in diag.restricoes_ditas().items()) or "nenhuma dita"
    _registrar(r, Evento(triagem.nome, f"diagnosticou → resposta tipo {diag.tipo_resposta.upper()}",
                         f"problema: {diag.problema_principal}\nobjetivo: {diag.objetivo}\nrestrições: {restricoes}\n"
                         f"consultas para o Planejador: {diag.consultas or '(nenhuma)'}"
                         + ("\nJSON inválido: diagnóstico neutro" if diag.falhou else ""), c.segundos))

    # 3. Planejador: evidências extras a partir das consultas da Triagem
    with Cronometro() as c:
        antes = len(r.trechos)
        r.trechos = planejador.reunir_evidencias(r.trechos, diag)
    _registrar(r, Evento(planejador.nome, "reuniu evidências",
                         f"+{len(r.trechos) - antes} trecho(s) pelas consultas da Triagem; {len(r.trechos)} no total: "
                         f"{', '.join(r.fontes)}", c.segundos))

    # 4. Planejador: resposta no formato decidido pela Triagem
    with Cronometro() as c:
        r.resposta = planejador.responder(pergunta, r.trechos, diag)
    r.chamadas_llm += 1
    _registrar(r, Evento(planejador.nome, f"escreveu {'o plano' if diag.tipo_resposta == 'plano' else 'a explicação'}",
                         f"{len(r.resposta)} caracteres", c.segundos))

    # 5. Verificador: citações de artigos que o Planejador não recebeu saem do texto
    conferir_citacoes(r)

    r.latencia_s = round(time.perf_counter() - inicio, 2)
    return r
