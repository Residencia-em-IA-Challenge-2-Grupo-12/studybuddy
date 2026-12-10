"""Portas instrumentadas por execução. As perturbações não recebem o nome da arquitetura."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.analysis.invariantes import todas
from app.modules.agentes.contratos import Janela, MensagemFinal
from app.modules.agentes.limiares import estado_checkin
from app.modules.agentes.maestro import GuardrailsReal, ResultadoPlano
from app.modules.agentes.validation import AgenteValidation

from .cenarios import Cenario


class FalhaInjetada(RuntimeError):
    pass


@dataclass
class ResultadoExperimentoMaestro:
    resultado: ResultadoPlano
    traco_controle: list[dict]
    chamadas_skills: dict[str, int]
    aprovado_bruto: bool
    aprovado_recuperado: bool
    usou_degradacao: bool
    falhas_recuperadas: list[str]
    chamadas_llm: int
    latencia_ms: float
    erro: str | None
    primeira_validacao: str | None
    primeira_proposta_aceitavel: bool
    decisoes: list[dict] = field(default_factory=list)


class OrquestradorExperimento(Protocol):
    nome: str

    def executar(self, cenario: Cenario) -> ResultadoExperimentoMaestro: ...


def exige_descanso(ctx):
    return estado_checkin(ctx.checkin, humor=ctx.humor, fadiga=ctx.fadiga) == "descanso"


class Bancada:
    """Implementa as cinco portas com estado isolado. Usa a última agenda como referência externa."""
    def __init__(self, cenario):
        self.caso = cenario
        self.atual, self.restricoes = cenario.preparar()
        self.cache = self.atual.model_copy(deep=True)
        self.analysis = AgenteAnalysis()
        self.validation = AgenteValidation(bloco_continuo_max_min=cenario.limite_foco)
        self.guardrails = GuardrailsReal(usar_llm=False)
        self.chamadas = Counter()
        self.traco = []
        self.falhas = []
        self.primeira = None
        self.primeira_validacao = None
        self.veredito = None
        self.degradou = False
        self.llm = 0
        self.decisoes = []

    def contar(self, porta):
        self.chamadas[porta] += 1
        falhou = porta in self.caso.falhas and self.chamadas[porta] == 1
        self.traco.append({"porta": porta, "evento": "falha" if falhou else "chamada"})
        if falhou:
            self.falhas.append(porta)
            raise FalhaInjetada(porta)

    def verificar(self, pedido):
        self.contar("guardrails")
        self.veredito = self.guardrails.verificar(pedido)
        return self.veredito

    def montar_contexto(self, estudante_id, semana_inicio, *, persistir=False):
        self.contar("research")
        assert not persistir and (estudante_id, semana_inicio) == (self.atual.estudante_id, self.atual.semana_inicio)
        return self.atual

    def propor(self, ctx, diretiva, *, restricoes=None):
        self.contar("propor")
        proposta = self.analysis.propor(ctx, diretiva, restricoes=restricoes or self.restricoes)
        proposta = self.plantar_conflito(proposta, ctx)
        if self.primeira is None:
            self.primeira = proposta
            if self.caso.mudanca == "checkin":
                self.atual = ctx.model_copy(update={"fadiga": 5})
            elif self.caso.mudanca == "compromisso":
                b = proposta.blocos[0]
                novo = Janela(dia=b.dia, inicio=b.inicio, fim=b.fim)
                self.atual = ctx.model_copy(update={"ocupados": [*ctx.ocupados, novo]})
        return proposta

    def plantar_conflito(self, proposta, ctx):
        if proposta.iteracao >= self.caso.conflitos:
            return proposta
        b = proposta.blocos[0]
        janela = ctx.refeicoes[0]
        fim = datetime.combine(janela.dia, janela.inicio) + timedelta(minutes=b.foco_min)
        conflito = b.model_copy(update={"dia": janela.dia, "inicio": janela.inicio, "fim": fim.time()})
        return proposta.model_copy(update={"blocos": [conflito, *proposta.blocos[1:]]})

    def reajustar(self, proposta, violacoes, ctx):
        self.contar("reajustar")
        return self.plantar_conflito(self.analysis.reajustar(proposta, violacoes, ctx), ctx)

    def validar(self, proposta, ctx):
        self.contar("validation")
        validacao = self.validation.validar(proposta, ctx)
        if self.chamadas["validation"] == 1:
            self.primeira_validacao = validacao
        return validacao

    def justificar(self, proposta, ctx):
        self.contar("justificar")
        return proposta, []

    def montar_mensagem(self, grade, checkin=None, evidencias=None):
        self.contar("communication")
        return MensagemFinal(markdown=f"Plano com {len(grade.blocos)} blocos.", tom="equilibrado")

    def aceitavel(self, proposta):
        """Auditoria fora da contagem das portas, contra o último snapshot publicado."""
        if proposta is None or not proposta.blocos or todas(proposta, self.atual):
            return False
        if exige_descanso(self.atual) and proposta.modo != "reducao_danos":
            return False
        if proposta.modo == "reducao_danos" and any(b.carga != "baixa" for b in proposta.blocos):
            return False
        reservas = [b.foco_min + b.pausa_min for b in proposta.blocos]
        if self.restricoes.duracao_bloco_min and any(n != self.restricoes.duracao_bloco_min for n in reservas):
            return False
        teto = self.restricoes.teto_semanal_min
        return (teto is None or sum(reservas) <= teto) and self.validation.validar(proposta, self.atual).status == "APROVADO"
