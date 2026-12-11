"""Controladores comparáveis sobre as mesmas portas de planejamento."""
from time import perf_counter

from app.modules.agentes.contratos import DiretivaMaestro, Veredito
from app.modules.agentes.maestro import Maestro, ResultadoPlano, escalas_para_communication, mensagem_padrao

from .bancada import Bancada, FalhaInjetada, ResultadoExperimentoMaestro, exige_descanso
from .bt_engine import Action, Blackboard, BudgetGuard, Condition, Retry, Selector, Sequence, Status
from .fsm_engine import EstadoMaestro as E
from .fsm_engine import LimitePassos, percorrer
from .roteadores import RoteadorAdversarialSimulado, RoteadorNuloDeterministico, decidir


class Experimento:
    fabrica_bancada = Bancada

    def executar(self, cenario):
        b = self.fabrica_bancada(cenario)
        r = ResultadoPlano(veredito=Veredito(permitido=True), contexto=b.atual if b.contexto_preparado else None)
        traco = []
        erro = None
        inicio = perf_counter()
        try:
            r = self.planejar(b, r, traco)
        except (FalhaInjetada, LimitePassos) as exc:
            erro = f"{type(exc).__name__}/{exc}"
            r = ResultadoPlano(veredito=b.veredito or r.veredito)
        latencia = (perf_counter() - inicio) * 1000
        if self.nome == "M0":
            anterior = "inicio"
            for chamada in b.traco:
                traco.append({**chamada, "origem": anterior, "destino": chamada["porta"]})
                anterior = chamada["porta"]
        final = r.aprovado and r.mensagem is not None and b.aceitavel(r.proposta)
        primeira = b.aceitavel(b.primeira)
        status = b.primeira_validacao.status if b.primeira_validacao else None
        bruto = bool(status == "APROVADO" and primeira and "research" not in b.falhas
                     and not any(d["erro"] for d in b.decisoes if d["fase"] in ("diretiva", "workspace"))
                     and (not self.nome.startswith("M4-") or final))
        return ResultadoExperimentoMaestro(
            r, traco, dict(b.chamadas), bruto, final, b.degradou, b.falhas if final else [],
            b.llm, latencia, erro or b.erro_execucao, status, primeira, b.decisoes, b.primeira,
            b.comunicacao, b.registros_workspace,
        )


class MaestroProceduralBaseline(Experimento):
    nome = "M0"

    def planejar(self, b, r, traco):
        maestro = Maestro(guardrails=b, research=b, analysis=b, validation=b, communication=b,
                          justificar=True, max_reajustes=b.caso.max_reajustes)
        if b.contexto_preparado:
            return maestro.planejar_contexto(b.atual, b.restricoes, rota=b.caso.rota)
        return maestro.planejar(b.atual.estudante_id, b.atual.semana_inicio, pedido=b.caso.pedido, rota=b.caso.rota)


class Fluxo:
    """Operações das folhas da BT e dos estados. O controlador escolhe a ordem."""
    def __init__(self, b, r):
        self.b, self.r = b, r
        self.snapshot = b.atual

    def guarda(self):
        self.r.veredito = self.b.verificar(self.b.caso.pedido)
        return self.r.veredito.permitido

    def research(self):
        ctx = self.b.atual
        self.r.contexto = self.b.montar_contexto(ctx.estudante_id, ctx.semana_inicio)

    def carregar_cache(self):
        self.r.contexto = self.b.cache

    def atualizar(self):
        if self.b.atual is self.snapshot:
            return False
        self.snapshot = self.b.atual
        self.r.contexto = self.snapshot
        self.r.proposta = self.r.validacao = None
        return True

    def diretiva(self, roteador=None):
        ctx = self.r.contexto
        rota = "reducao_danos" if exige_descanso(ctx) else self.b.caso.rota
        rota = decidir(roteador, self.b, "diretiva", rota, [rota], descanso=exige_descanso(ctx))
        self.r.diretiva = DiretivaMaestro(intencao=self.b.caso.pedido, rota=rota)

    def propor(self):
        self.r.proposta = self.b.propor(self.r.contexto, self.r.diretiva, restricoes=self.b.restricoes)
        self.r.validacao = None

    def validar(self):
        self.r.validacao = self.b.validar(self.r.proposta, self.r.contexto)
        return self.r.aprovado

    def reajustar(self):
        r = self.r
        r.proposta = self.b.reajustar(r.proposta, r.validacao.violacoes, r.contexto)
        r.iteracoes += 1
        r.validacao = None

    def pode_reduzir(self):
        r = self.r
        return (r.diretiva.rota != "reducao_danos" and r.validacao is not None
                and any(v.regra == "SOBRECARGA" for v in r.validacao.violacoes))

    def reduzir(self):
        self.r.diretiva = self.r.diretiva.model_copy(update={"rota": "reducao_danos"})
        self.b.degradou = True

    def justificar(self):
        r = self.r
        r.proposta, _ = self.b.justificar(r.proposta, r.contexto)

    def comunicar(self):
        r = self.r
        r.mensagem = self.b.montar_mensagem(r.proposta, escalas_para_communication(r.contexto))

    def mensagem_padrao(self):
        self.r.mensagem = mensagem_padrao(self.r.proposta, self.r.validacao)


class MaestroFSM(Experimento):
    nome = "M1-FSM"
    roteador = None

    def __init__(self, limite=32):
        self.limite = limite

    def planejar(self, b, r, traco):
        fluxo = Fluxo(b, r)

        def revisao():
            opcoes = []
            if r.iteracoes < b.caso.max_reajustes and not b.degradou:
                opcoes.append("reajustar")
            if fluxo.pode_reduzir():
                opcoes.append("reduzir")
            opcoes = opcoes or ["encerrar"]
            return decidir(self.roteador, b, "revisao", opcoes[0], opcoes,
                           iteracao=r.iteracoes, violacoes=[v.regra for v in r.validacao.violacoes])

        tarefas = {
            E.RESEARCH: fluxo.research, E.CONTEXTO_LOCAL: fluxo.carregar_cache,
            E.DIRETIVA: lambda: fluxo.diretiva(self.roteador), E.PROPOSTA: fluxo.propor,
            E.REAJUSTE: fluxo.reajustar, E.DEGRADACAO_CONTROLADA: fluxo.reduzir,
            E.JUSTIFICAR: fluxo.justificar, E.TECNICA_PADRAO: lambda: None,
            E.COMUNICAR: fluxo.comunicar, E.MENSAGEM_PADRAO: fluxo.mensagem_padrao,
        }

        def despachar(estado):
            if estado is E.GUARDA:
                return "liberado" if fluxo.guarda() else "bloqueado"
            if estado is E.REVISAO:
                return revisao()
            try:
                if estado in (E.VALIDACAO, E.REPETIR_VALIDACAO):
                    if fluxo.atualizar():
                        return "contexto_alterado"
                    return "aprovado" if fluxo.validar() else "reprovado"
                tarefas[estado]()
                return "ok"
            except Exception:
                if estado not in (E.RESEARCH, E.JUSTIFICAR, E.COMUNICAR, E.VALIDACAO):
                    raise
                return "falha"

        percorrer(despachar, traco, self.limite, inicio=E.DIRETIVA if b.contexto_preparado else E.GUARDA)
        return r


class MaestroHibridoLLM(MaestroFSM):
    def __init__(self, roteador, nome, limite=32):
        super().__init__(limite)
        self.roteador, self.nome = roteador, nome


S = Status


def folha(nome, operacao, *, recuperavel=False):
    def executar(bb):
        try:
            operacao()
        except Exception:
            if recuperavel:
                return S.FAILURE
            raise
        return S.SUCCESS
    return Action(nome, executar)


class MaestroBehaviorTree(Experimento):
    nome = "M2-BT"

    def __init__(self, limite=12):
        self.limite = limite

    def arvore(self, b, r):
        f = Fluxo(b, r)

        def guarda(bb):
            if b.contexto_preparado:
                return True
            return r.veredito.permitido if b.veredito is not None else f.guarda()

        def atualizar(bb):
            if f.atualizar() or r.diretiva is None:
                f.diretiva()
            return S.SUCCESS

        def propor(bb):
            if r.proposta is None:
                f.propor()
                return S.RUNNING  # publica a proposta; o próximo tick observa mudanças
            return S.SUCCESS

        def validar(bb):
            try:
                status = S.SUCCESS if f.validar() else S.FAILURE
                bb.memoria.pop("erro_validacao", None)
                return status
            except Exception:
                if bb.memoria.get("erro_validacao"):
                    raise
                bb.memoria["erro_validacao"] = True
                return S.RUNNING

        def tentar(bb):
            if r.validacao is not None and not r.aprovado:
                f.reajustar()
            return validar(bb)

        def degradar(bb):
            if not b.degradou:
                if not f.pode_reduzir():
                    return S.FAILURE
                f.reduzir()
                f.propor()
            return validar(bb)

        guarda_no = Condition("Guardrails", guarda)
        contexto = Selector("Contexto", Condition("ContextoPronto", lambda bb: r.contexto is not None),
                            folha("Research", f.research, recuperavel=True), folha("FallbackContext", f.carregar_cache))
        tentativas = Retry("Retry", Action("Validate/Reajustar", tentar), b.caso.max_reajustes + 1)
        plano = Selector("Plano",
                         Sequence("Planejar", Condition("ModoNormalDeControle", lambda bb: not b.degradou),
                                  Action("Propose", propor), tentativas),
                         Action("ControlledDegradationFallback", degradar))
        aprovado = Sequence("Entregar", plano,
                            Selector("Justificar", folha("LLMJustify", f.justificar, recuperavel=True),
                                     folha("KeepDefault", lambda: None)),
                            Selector("Comunicar", folha("LLMCommunicate", f.comunicar, recuperavel=True),
                                     folha("DeterministicMessage", f.mensagem_padrao)))
        raiz = Sequence("Semana", guarda_no, contexto, Action("ObservarContexto", atualizar),
                        Selector("Resultado", aprovado, folha("ExplicarReprovacao", f.mensagem_padrao)))
        return BudgetGuard("BudgetGuard", raiz, self.limite)

    def planejar(self, b, r, traco):
        raiz = self.arvore(b, r)
        bb = Blackboard(traco=traco)
        while raiz.tick(bb) == S.RUNNING:
            pass
        return r


def offline():
    return [MaestroProceduralBaseline(), MaestroFSM(), MaestroBehaviorTree(),
            MaestroHibridoLLM(RoteadorNuloDeterministico(), "M3-Null"),
            MaestroHibridoLLM(RoteadorAdversarialSimulado(), "M3-Adversarial")]
