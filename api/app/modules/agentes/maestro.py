"""Maestro ([8.6], [1.3]): encadeia os agentes do pedido de plano.

    guardrails -> Research (contexto) -> diretiva -> Analysis <-> Validation (loop) -> justificativa -> Communication

- Guardrails só rodam quando o estudante escreve algo (`pedido`); barrado, nada mais é chamado.
- Diretiva: `reducao_danos` quando os sinais do check-in indicam descanso; senão segue a rota solicitada.
- Loop: o Validation aprova ou aponta violações; o Analysis reajusta só o que foi apontado, até
  `MAESTRO_MAX_REAJUSTES` vezes. Se terminar reprovado, o plano volta reprovado (`aprovado=False`) e a
  mensagem diz que não coube, nunca o apresenta como aprovado.
- Justificativa (LLM) só depois da aprovação, para o loop não gastar chamadas. Communication escreve a
  abertura com o LLM; se o LLM falhar, a mensagem sai só com o plano, sem derrubar a rota.
- `MAESTRO_LLM=false` desliga as três partes com LLM (gatekeeper, justificativa e abertura): a rota funciona
  sem Ollama, com as mesmas regras determinísticas. Cada skill também pode ser injetada (fakes nos testes).
"""

from __future__ import annotations

import inspect
import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from app.core.config import settings
from app.modules.agentes.contratos import (
    ContextoEstudante,
    DiretivaMaestro,
    MensagemFinal,
    PropostaGrade,
    ResultadoValidacao,
    Veredito,
)
from app.modules.agentes.intencao import Classificacao, classificar
from app.modules.agentes.limiares import estado_checkin
from app.modules.rag.resultado import Cronometro, Evento

logger = logging.getLogger("studybuddy.maestro")

DIAS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def _aceita_parametro(funcao: Callable, nome: str) -> bool:
    try:
        parametros = inspect.signature(funcao).parameters
    except (TypeError, ValueError):
        return False
    return any(
        p.kind is inspect.Parameter.VAR_KEYWORD
        or (p.name == nome and p.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY))
        for p in parametros.values()
    )


@dataclass
class ResultadoPlano:
    veredito: Veredito
    diretiva: DiretivaMaestro | None = None
    contexto: ContextoEstudante | None = None
    proposta: PropostaGrade | None = None
    validacao: ResultadoValidacao | None = None
    mensagem: MensagemFinal | None = None
    iteracoes: int = 0
    intencao: str = ""  # vazia quando não houve pedido escrito
    rastro: list[Evento] = field(default_factory=list)

    @property
    def aprovado(self) -> bool:
        return self.validacao is not None and self.validacao.status == "APROVADO"


@dataclass(frozen=True)
class RestricoesPlanejamento:
    """Limites da reserva. Check-in, exceções e materiais já fazem parte do contexto preparado."""

    duracao_bloco_min: int | None = None
    teto_semanal_min: int | None = None

    def __post_init__(self) -> None:
        if self.duracao_bloco_min is not None and self.duracao_bloco_min < 2:
            raise ValueError("A reserva precisa comportar foco e pausa.")
        if self.teto_semanal_min is not None and self.teto_semanal_min < 0:
            raise ValueError("O teto semanal deve ser não negativo.")


class MotorPlanejamento(Protocol):
    def planejar_contexto(
        self, ctx: ContextoEstudante, restricoes: RestricoesPlanejamento, *, rota: str = "planejar",
    ) -> ResultadoPlano: ...


# ---------------------------------------------------------------- skills reais (adaptadores finos)
class GuardrailsReal:
    nome = "Guardrails"

    def __init__(self, usar_llm: bool | None = None) -> None:
        self.usar_llm = usar_llm

    def verificar(self, mensagem: str, rastro: list[Evento] | None = None) -> Veredito:
        from app.modules.guardrails import verificar_guardrails

        return verificar_guardrails(mensagem, usar_llm=self.usar_llm, rastro=rastro)


class CommunicationReal:
    """Traduz os contratos oficiais para o contrato provisório do Communication e chama o LLM."""

    nome = "Communication"

    def montar_mensagem(self, grade: PropostaGrade, checkin=None, evidencias=None) -> MensagemFinal:
        from app.modules.agentes import communication as com
        from app.modules.agentes import communication_schemas as cs

        blocos = [
            cs.BlocoEstudo(dia=f"{DIAS[b.dia.weekday()]} {b.dia:%d/%m}", inicio=f"{b.inicio:%H:%M}",
                           fim=f"{b.fim:%H:%M}", disciplina=f"{b.disciplina} ({b.tecnica})")
            for b in grade.blocos
        ]
        msg = com.montar_mensagem(cs.PropostaGrade(blocos=blocos), checkin, evidencias or [])
        return MensagemFinal(markdown=msg.markdown, tom=msg.tom, links=msg.links)


def escalas_para_communication(contexto: ContextoEstudante, escalas: dict | None = None):
    """CheckIn do Communication (humor, estresse, sono, fadiga de 1 a 5) a partir do check-in registrado."""
    from app.modules.agentes import communication_schemas as cs

    e = escalas or {}
    c = contexto.checkin
    if not contexto.checkin_registrado:
        return cs.CheckIn()
    return cs.CheckIn(humor=e.get("humor") or contexto.humor, estresse=c.estresse,
                      sono=e.get("qualidade_sono"), fadiga=e.get("fadiga") or contexto.fadiga)


SEM_BLOCOS = (
    "Não há sessão para marcar nesta semana: ou não sobrou horário livre daqui até o fim dela, ou não há material "
    "pendente. Você pode gerar o plano da próxima semana ou cadastrar um material."
)


def _resumo_deficit(proposta: PropostaGrade) -> str:
    if not proposta.deficit_min:
        return ""
    return f"\n\nFaltam {proposta.deficit_min} min de foco para cobrir a demanda desta semana."


def resumo_grade(proposta: PropostaGrade) -> str:
    sessoes = len(proposta.blocos)
    foco = sum(b.foco_min for b in proposta.blocos)
    pausa = sum(b.pausa_min for b in proposta.blocos)
    unidade = "sessão" if sessoes == 1 else "sessões"
    return f"{sessoes} {unidade}, {foco} min de foco e {pausa} min de pausas"


def mensagem_padrao(proposta: PropostaGrade, validacao: ResultadoValidacao) -> MensagemFinal:
    """Mensagem sem LLM: o plano em lista ou, se reprovado, o que impediu montar a semana."""
    if validacao.status != "APROVADO":
        linhas = ["Não consegui montar uma semana que respeite seu sono, suas pausas e seus compromissos.",
                  "O que impediu:"]
        linhas += [f"- {v.mensagem}" for v in validacao.violacoes]
        linhas.append("Tente tirar um material ou estender um prazo, e eu monto de novo.")
        return MensagemFinal(markdown="\n".join(linhas), tom="acolhedor")
    if not proposta.blocos:
        return MensagemFinal(markdown=SEM_BLOCOS + _resumo_deficit(proposta), tom="equilibrado")
    linhas = ["## Seu plano da semana"]
    for b in proposta.blocos:
        linhas.append(f"- {DIAS[b.dia.weekday()]} {b.dia:%d/%m}, {b.inicio:%H:%M}-{b.fim:%H:%M}: "
                      f"{b.disciplina} ({b.tecnica})")
    if proposta.fora_da_grade:
        linhas.append(f"\nFicaram fora desta semana: {', '.join(proposta.fora_da_grade)}.")
    return MensagemFinal(markdown="\n".join(linhas) + _resumo_deficit(proposta), tom="equilibrado")


def evento_checkin_matinal() -> tuple[DiretivaMaestro, str]:
    """Evento de sistema do agendador ([1.4]): ninguém escreveu nada. Só pede o check-in; o plano não muda aqui."""
    return (DiretivaMaestro(intencao="check-in", rota="reajustar"),
            "Bom dia! Como você está hoje? O check-in leva menos de um minuto e ajusta o plano à sua energia. "
            "Se não responder, o plano de hoje continua como estava.")


# ---------------------------------------------------------------- Maestro
class Maestro:
    def __init__(self, *, guardrails, research, analysis, validation, communication=None,
                 justificar: bool | None = None, max_reajustes: int | None = None,
                 classificador: Callable[[str], Classificacao] | None = None) -> None:
        self.guardrails = guardrails
        self.research = research
        self.analysis = analysis
        self.validation = validation
        self.communication = communication
        self.classificador = classificador  # None: a rota é a pedida por quem chama
        self.justificar = settings.maestro_llm if justificar is None else justificar
        self.max_reajustes = settings.maestro_max_reajustes if max_reajustes is None else max_reajustes

    # -- etapas
    def _diretiva(self, ctx: ContextoEstudante, rota_pedida: str, pedido: str) -> DiretivaMaestro:
        estado = estado_checkin(ctx.checkin, humor=ctx.humor, fadiga=ctx.fadiga)
        rota = "reducao_danos" if estado == "descanso" else rota_pedida
        return DiretivaMaestro(intencao=pedido or "planejar a semana", rota=rota)

    def _classificar(self, r: ResultadoPlano, pedido: str, rota: str) -> str:
        """Intenção do pedido. Aqui o estudante já pediu um plano: só vale a rota que muda como ele é montado."""
        if self.classificador is None:
            return rota
        with Cronometro() as c:
            saida = self.classificador(pedido)
        r.intencao = saida.diretiva.intencao
        r.rastro.append(Evento("Maestro", f"entendeu: {r.intencao}",
                               "pelo modelo" if saida.usou_llm else f"pelas regras ({saida.motivo_fallback})", c.segundos))
        return saida.diretiva.rota if saida.diretiva.rota in ("reajustar", "reducao_danos") else rota

    def _loop(self, r: ResultadoPlano, restricoes: RestricoesPlanejamento | None) -> None:
        ctx = r.contexto
        with Cronometro() as c:
            opcoes = {"restricoes": restricoes} if restricoes is not None else {}
            proposta = self.analysis.propor(ctx, r.diretiva, **opcoes)
        r.rastro.append(Evento("Analysis", "propôs a grade",
                               f"{len(proposta.blocos)} blocos, modo {proposta.modo}", c.segundos))
        while True:
            with Cronometro() as c:
                validacao = self.validation.validar(proposta, ctx)
            r.rastro.append(Evento("Validation", "aprovou" if validacao.status == "APROVADO" else "reprovou",
                                   "; ".join(v.regra for v in validacao.violacoes) or "sem violações", c.segundos))
            if validacao.status == "APROVADO" or r.iteracoes >= self.max_reajustes:
                break
            r.iteracoes += 1
            with Cronometro() as c:
                proposta = self.analysis.reajustar(proposta, validacao.violacoes, ctx)
            proposta = proposta.model_copy(update={"iteracao": r.iteracoes})
            r.rastro.append(Evento("Analysis", f"reajustou ({r.iteracoes}/{self.max_reajustes})",
                                   f"{len(validacao.violacoes)} violação(ões) apontada(s)", c.segundos))
        r.proposta, r.validacao = proposta, validacao

    def _justificar(self, r: ResultadoPlano) -> None:
        if not (self.justificar and r.aprovado and hasattr(self.analysis, "justificar")):
            return
        with Cronometro() as c:
            try:
                r.proposta, relatos = self.analysis.justificar(r.proposta, r.contexto)
                detalhe = f"{sum(x.usou_llm for x in relatos)} de {len(relatos)} materiais justificados pelo LLM"
                fallbacks = Counter(x.motivo_padrao for x in relatos if not x.usou_llm)
                if fallbacks:
                    detalhe += ". Técnica padrão: " + ", ".join(f"{qtd} × {motivo}" for motivo, qtd in fallbacks.items())
            except Exception as exc:  # a grade aprovada vale mais que a justificativa
                logger.warning("Maestro: justificativa falhou (%s); segue com a técnica padrão", exc)
                detalhe = f"falhou ({type(exc).__name__}); ficou a técnica padrão"
        r.rastro.append(Evento("Analysis", "justificou as técnicas", detalhe, c.segundos))

    def _comunicar(self, r: ResultadoPlano, escalas: dict | None) -> None:
        with Cronometro() as c:
            if not r.aprovado or not r.proposta.blocos or self.communication is None:
                r.mensagem = mensagem_padrao(r.proposta, r.validacao)
                acao = "explicou por que não coube" if not r.aprovado else "escreveu a mensagem (sem LLM)"
            elif r.diretiva and r.diretiva.rota in ("reajustar", "reducao_danos"):
                base = mensagem_padrao(r.proposta, r.validacao)
                r.mensagem = base.model_copy(update={"markdown": f"{base.markdown}\n\nGrade proposta: {resumo_grade(r.proposta)}."})
                acao = "resumiu deterministicamente a grade recalculada"
            else:
                try:
                    from app.modules.agentes import communication_schemas as cs

                    evidencias = [cs.Evidencia(fonte=f, trecho=b.justificativa)
                                  for b in r.proposta.blocos if b.justificativa for f in b.fontes]
                    r.mensagem = self.communication.montar_mensagem(
                        r.proposta, escalas_para_communication(r.contexto, escalas), evidencias)
                    acao = "escreveu a mensagem" if r.contexto.checkin_registrado else "mensagem sem check-in"
                    r.mensagem = r.mensagem.model_copy(update={
                        "markdown": r.mensagem.markdown + _resumo_deficit(r.proposta),
                    })
                except Exception as exc:  # LLM fora do ar: o plano ainda chega ao estudante
                    logger.warning("Maestro: Communication falhou (%s); mensagem sem LLM", exc)
                    r.mensagem = mensagem_padrao(r.proposta, r.validacao)
                    acao = f"escreveu a mensagem sem LLM ({type(exc).__name__})"
        r.rastro.append(Evento("Communication", acao, f"tom {r.mensagem.tom}", c.segundos))

    # -- ponto de entrada
    def planejar(self, estudante_id: str, semana_inicio: date, *, pedido: str = "", rota: str = "planejar",
                 escalas: dict | None = None,
                 filtrar_contexto: Callable[[ContextoEstudante], ContextoEstudante] | None = None) -> ResultadoPlano:
        r = ResultadoPlano(veredito=Veredito(permitido=True, categoria="OK"))
        if pedido.strip():
            eventos: list[Evento] = []
            with Cronometro() as c:
                # Fakes antigos não aceitam `rastro`: decide pela assinatura, e não com `except TypeError`,
                # que também pegaria um erro real de dentro dos guardrails e rodaria tudo (e o LLM) de novo
                if _aceita_parametro(self.guardrails.verificar, "rastro"):
                    r.veredito = self.guardrails.verificar(pedido, rastro=eventos)
                else:
                    r.veredito = self.guardrails.verificar(pedido)
            r.rastro += eventos or [Evento("Guardrails", "liberou" if r.veredito.permitido else "bloqueou",
                                           r.veredito.categoria, c.segundos)]
            if not r.veredito.permitido:
                return r

            rota = self._classificar(r, pedido, rota)

        with Cronometro() as c:
            r.contexto = self.research.montar_contexto(estudante_id, semana_inicio, persistir=False)
            if filtrar_contexto is not None:
                r.contexto = filtrar_contexto(r.contexto)
        r.rastro.append(Evento("Research", "montou o contexto",
                               f"{len(r.contexto.materiais)} materiais, {len(r.contexto.livres)} janelas livres", c.segundos))

        return self._planejar_contexto(r, None, rota, pedido, escalas)

    def planejar_contexto(
        self, ctx: ContextoEstudante, restricoes: RestricoesPlanejamento, *, rota: str = "planejar",
    ) -> ResultadoPlano:
        """Planeja a partir dos dados selecionados pelo chamador."""
        r = ResultadoPlano(veredito=Veredito(permitido=True), contexto=ctx)
        return self._planejar_contexto(r, restricoes, rota, "", None)

    def _planejar_contexto(
        self, r: ResultadoPlano, restricoes: RestricoesPlanejamento | None, rota: str,
        pedido: str, escalas: dict | None,
    ) -> ResultadoPlano:
        if escalas:
            sinais = {nome: escalas[nome] for nome in ("humor", "fadiga") if escalas.get(nome) is not None}
            r.contexto = r.contexto.model_copy(update=sinais)
        r.diretiva = self._diretiva(r.contexto, rota, pedido)
        r.rastro.append(Evento("Maestro", f"rota {r.diretiva.rota}", r.diretiva.intencao, 0.0))
        self._loop(r, restricoes)
        self._justificar(r)
        self._comunicar(r, escalas)
        return r


def maestro_padrao(*, research=None, validation_kw: dict | None = None, usar_llm: bool | None = None) -> Maestro:
    """Maestro com os agentes reais. `MAESTRO_LLM=false` deixa só a parte determinística."""
    from app.modules.agentes.analysis.agente import AgenteAnalysis
    from app.modules.agentes.validation import AgenteValidation

    llm = settings.maestro_llm and usar_llm is not False
    return Maestro(
        guardrails=GuardrailsReal(usar_llm=None if llm else False),
        research=research,
        analysis=AgenteAnalysis(),
        validation=AgenteValidation(**(validation_kw or {})),
        communication=CommunicationReal() if llm else None,
        justificar=llm,
        classificador=classificar,
    )
