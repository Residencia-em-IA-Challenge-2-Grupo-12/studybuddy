"""Portas instrumentadas por execução. As perturbações não recebem o nome da arquitetura."""
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol

from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.analysis.invariantes import todas
from app.modules.agentes.contratos import Janela, PropostaGrade, ResultadoValidacao, Violacao
from app.modules.agentes.limiares import estado_checkin
from app.modules.agentes.maestro import GuardrailsReal, ResultadoPlano, mensagem_padrao
from app.modules.agentes.validation import AgenteValidation

from .cenarios import Cenario
from .ritmo import ciclo
from app.core.config import settings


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
    proposta_inicial: PropostaGrade | None = None
    comunicacao: dict = field(default_factory=dict)
    registros_workspace: list[dict] = field(default_factory=list)


class OrquestradorExperimento(Protocol):
    nome: str

    def executar(self, cenario: Cenario) -> ResultadoExperimentoMaestro: ...


def exige_descanso(ctx):
    return estado_checkin(ctx.checkin, humor=ctx.humor, fadiga=ctx.fadiga) == "descanso"


class Bancada:
    """Implementa as cinco portas com estado isolado. Usa a última agenda como referência externa."""
    def __init__(self, cenario, *, contexto=None, restricoes=None):
        self.caso = cenario
        self.contexto_preparado = contexto is not None
        if self.contexto_preparado:
            self.atual, self.restricoes = contexto.model_copy(deep=True), restricoes
        else:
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
        self.erro_execucao = None
        self.worker_lancado = False
        self.comunicador = None
        self.comunicacao = {}
        self.registros_workspace = []

    def contar(self, porta):
        self.chamadas[porta] += 1
        falhou = porta in self.caso.falhas and self.chamadas[porta] <= self.caso.repeticoes_falha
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
        return self.publicar_proposta(proposta, ctx)

    def publicar_proposta(self, proposta, ctx):
        proposta = self.plantar_conflito(proposta, ctx)
        if self.primeira is None:
            self.primeira = proposta
            if self.caso.mudanca == "checkin":
                self.atual = ctx.model_copy(update={"fadiga": 5})
            elif self.caso.mudanca == "compromisso" and self.cache.livres:
                janela = self.cache.livres[0]
                novo = Janela(dia=janela.dia, inicio=janela.inicio, fim=janela.fim)
                self.atual = ctx.model_copy(update={"ocupados": [*ctx.ocupados, novo]})
        return proposta

    def plantar_conflito(self, proposta, ctx):
        if not proposta.blocos or proposta.iteracao >= self.caso.conflitos:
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
        if validacao.status == "APROVADO" and not self.integridade(proposta, ctx):
            validacao = ResultadoValidacao(status="REPROVADO", violacoes=[Violacao(
                regra="CONFLITO_AGENDA", dia=ctx.semana_inicio,
                mensagem="A proposta não atende ao contrato de reserva do experimento.",
            )])
        if self.chamadas["validation"] == 1 and proposta is self.primeira:
            self.primeira_validacao = validacao
        return validacao

    def justificar(self, proposta, ctx):
        self.contar("justificar")
        return proposta, []

    def montar_mensagem(self, grade, checkin=None, evidencias=None):
        self.contar("communication")
        if self.comunicador is not None:
            return self.comunicador.montar(grade, checkin, self.comunicacao)
        self.comunicacao.update(origem="offline", bruto=None)
        return mensagem_padrao(grade, ResultadoValidacao(status="APROVADO"))

    def integridade(self, proposta, ctx):
        if proposta is None or not proposta.blocos or todas(proposta, ctx):
            return False
        if (proposta.estudante_id, proposta.semana_inicio) != (ctx.estudante_id, ctx.semana_inicio):
            return False
        reducao = proposta.modo == "reducao_danos"
        foco_max, pausa_min, _, _ = ciclo(ctx, reducao, self.restricoes)
        if reducao and any(n > settings.analysis_reducao_max_blocos_dia
                          for n in Counter(b.dia for b in proposta.blocos).values()):
            return False
        materiais = {m.id: m for m in ctx.materiais}
        if len({b.id for b in proposta.blocos}) != len(proposta.blocos):
            return False
        for b in proposta.blocos:
            duracao = datetime.combine(b.dia, b.fim) - datetime.combine(b.dia, b.inicio)
            m = materiais.get(b.material_id)
            if (m is None or b.carga != m.carga or b.disciplina != m.disciplina
                    or not ctx.semana_inicio <= b.dia < ctx.semana_inicio + timedelta(days=7)
                    or b.foco_min > foco_max or b.pausa_min < pausa_min
                    or duracao != timedelta(minutes=b.foco_min)):
                return False
        if not set(proposta.fora_da_grade) <= materiais.keys():
            return False
        if exige_descanso(ctx) and proposta.modo != "reducao_danos":
            return False
        if proposta.modo == "reducao_danos" and any(b.carga != "baixa" for b in proposta.blocos):
            return False
        reservas = [b.foco_min + b.pausa_min for b in proposta.blocos]
        if self.restricoes.duracao_bloco_min and any(n != self.restricoes.duracao_bloco_min for n in reservas):
            return False
        teto = self.restricoes.teto_semanal_min
        return teto is None or sum(reservas) <= teto

    def aceitavel(self, proposta):
        """Auditoria fora da contagem das portas, contra o último snapshot publicado."""
        return self.integridade(proposta, self.atual) and self.validation.validar(proposta, self.atual).status == "APROVADO"
