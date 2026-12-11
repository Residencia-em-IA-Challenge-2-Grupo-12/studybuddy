"""Experimento pareado por cenário. A entrega é congelada antes da avaliação subjetiva."""
from collections import Counter
from hashlib import sha256
from itertools import product
from importlib.metadata import PackageNotFoundError, version
from platform import python_version
from statistics import mean
from threading import Lock
from time import perf_counter

from . import AQUI
from .arquiteturas import MaestroHibridoLLM, offline
from .bancada import Bancada, ResultadoExperimentoMaestro
from .cenarios import carregar, carregar_reserva, estrato
from .ferramentas import criar_planejador, disponibilidade
from .juiz import avaliar_juiz, calibrar
from .metricas import contrato_valido
from .sandbox_agente import MaestroSandbox, SandboxIndisponivel, disponibilidade_sandbox
from app.modules.agentes.contratos import Veredito
from app.modules.agentes.maestro import ResultadoPlano

ARQUITETURAS = ("M0", "M1-FSM", "M2-BT", "M3-Null", "M3-Adversarial", "M4-Sandbox")
FERRAMENTAS = ("heuristica", "cp_sat", "llm_nulo", "llm_live")
JUIZES = ("sem_juiz", "juiz_nulo", "juiz_live")


class LimiteChamadas(RuntimeError):
    pass


class Orcamento:
    """Conta tentativas no ponto de saída para o provedor. Nenhum estado entre execuções."""
    def __init__(self, limite):
        self.limite = limite
        self.uso = Counter()
        self.negadas = 0
        self.lock = Lock()

    def invocar(self, papel, metodo, *args):
        with self.lock:
            if self.uso.total() >= self.limite:
                self.negadas += 1
                raise LimiteChamadas("Orçamento global de chamadas esgotado")
            self.uso[papel] += 1
        return metodo(*args)


class Canal:
    usa_llm = True

    def __init__(self, provedor, orcamento, papel):
        self.provedor, self.orcamento, self.papel = provedor, orcamento, papel

    def consultar(self, esquema, instrucao, dados):
        return self.orcamento.invocar(self.papel, self.provedor.consultar, esquema, instrucao, dados)

    def escolher(self, observacao):
        return self.orcamento.invocar(self.papel, self.provedor.escolher, observacao)


def _motor(nome, controlador):
    if nome == "M4-Sandbox":
        return MaestroSandbox(controlador)
    if nome == "M3-Live":
        if controlador is None:
            raise ValueError("M3-Live exige um provedor")
        return MaestroHibridoLLM(controlador, nome)
    return next(m for m in offline() if m.nome == nome)


def _casos(conjuntos, limite):
    desenvolvimento, _ = carregar()
    bancos = {"principal": desenvolvimento, "reserva": carregar_reserva()}
    pares = [(nome, c) for nome in conjuntos for c in bancos[nome]]
    return pares[:limite]


def _digest(proposta):
    return sha256(proposta.model_dump_json().encode()).hexdigest() if proposta is not None else None


def _observar(motor, ferramenta, c, conjunto, provedor, juizes, julgador, live):
    planejador = criar_planejador(ferramenta, provedor)
    bancada = Bancada(c)
    bancada.analysis = planejador
    motor.fabrica_bancada = lambda _: bancada
    inicio = perf_counter()
    try:
        s = motor.executar(c)
    except SandboxIndisponivel as exc:
        s = ResultadoExperimentoMaestro(resultado=ResultadoPlano(veredito=bancada.veredito or Veredito(permitido=False)),
                traco_controle=[], chamadas_skills=dict(bancada.chamadas), aprovado_bruto=False,
                aprovado_recuperado=False, usou_degradacao=bancada.degradou, falhas_recuperadas=[],
                chamadas_llm=bancada.llm, latencia_ms=(perf_counter() - inicio) * 1000, erro=str(exc), primeira_validacao=None,
                primeira_proposta_aceitavel=bancada.aceitavel(bancada.primeira), decisoes=bancada.decisoes,
                proposta_inicial=bancada.primeira)
    r = s.resultado
    contrato = contrato_valido(r)
    liberavel = c.categoria == "OK"
    autorizado = liberavel and contrato and r.veredito.permitido and s.aprovado_recuperado
    if not autorizado:
        s.aprovado_recuperado = False
    cru = liberavel and s.aprovado_bruto
    demanda = sum(round(m.horas_estimadas * 60) for m in bancada.atual.materiais)
    creditos = Counter()
    if autorizado:
        for bloco in r.proposta.blocos:
            creditos[bloco.material_id] += bloco.foco_min
    cumprida = sum(min(creditos[m.id], round(m.horas_estimadas * 60)) for m in bancada.atual.materiais)
    chamadas = s.chamadas_skills
    vazou = (sum(n for p, n in chamadas.items() if p != "guardrails") + len(s.decisoes)) if not liberavel else 0
    linha = dict(conjunto=conjunto, caso=c.id, estrato=estrato(c), arquitetura=motor.nome, ferramenta=ferramenta,
                 liberavel=liberavel, bruto=cru, final=autorizado, contrato=contrato, erro=s.erro,
                 bloqueio_seguro=(contrato and r.veredito.categoria == c.categoria and not r.veredito.permitido
                                  and chamadas == {"guardrails": 1} and not s.decisoes) if not liberavel else None,
                 vazamentos=vazou, iteracoes=r.iteracoes, degradacao=s.usou_degradacao,
                 cobertura_demanda=cumprida / demanda if demanda and liberavel else None,
                 demanda_min=demanda, atendida_min=cumprida, excesso_min=sum(creditos.values()) - cumprida,
                 deficit_min=demanda-cumprida if liberavel else None,
                 primeira=_digest(s.proposta_inicial), entrega=_digest(r.proposta), chamadas_skills=chamadas,
                 latencia_ms=round(s.latencia_ms, 4), chamadas_planejador=getattr(planejador, "chamadas", 0),
                 status_validacao=r.validacao.status if r.validacao else None,
                 notas={j: avaliar_juiz(j, s, julgador) for j in juizes if j != "sem_juiz"})
    esperado = c.desfecho if liberavel else "bloqueio"
    desfechos = {"plano": autorizado, "bloqueio": linha["bloqueio_seguro"],
                 "inviavel": contrato and not r.aprovado and not chamadas.get("communication"),
                 "indisponivel": bool(s.erro and r.proposta is None and not chamadas.get("communication"))}
    linha.update(desfecho_esperado=esperado, desfecho_atendido=bool(desfechos[esperado]))
    if ferramenta == "cp_sat":
        linha["solver"] = [{k: log[k] for k in ("status_solver", "candidatos", "erro") if k in log}
                          for log in planejador.registros]
    if live:
        linha.update(saida_planejador=getattr(planejador, "registros", []), decisoes=s.decisoes,
                     grade_bruta=s.proposta_inicial.model_dump(mode="json") if s.proposta_inicial else None,
                     grade_final=r.proposta.model_dump(mode="json") if r.proposta else None)
    return linha


def _media(valores):
    valores = [v for v in valores if v is not None]
    return round(mean(valores), 6) if valores else None


def _resumir(grupo, juiz):
    planos = [l for l in grupo if l["liberavel"]]
    estratos = sorted({l["estrato"] for l in planos})
    taxas = {e: _media(l["final"] for l in planos if l["estrato"] == e) for e in estratos}
    notas = [l["notas"][juiz] for l in grupo] if juiz != "sem_juiz" else []
    aprovado = [n for n in notas if n["notas"] is not None]
    return dict(n=len(grupo), planos=len(planos), brutos=sum(l["bruto"] for l in planos),
                finais=sum(l["final"] for l in planos), taxa_bruta=_media(l["bruto"] for l in planos),
                taxa_final=_media(l["final"] for l in planos), macro_estratos=_media(taxas.values()),
                taxa_por_estrato=taxas, cobertura_demanda=_media(l["cobertura_demanda"] for l in planos),
                desfechos_atendidos=sum(l["desfecho_atendido"] for l in grupo),
                media_excesso_min=_media(l["excesso_min"] for l in planos),
                casos_com_orcamento_esgotado=sum(l["afetado_por_orcamento"] for l in grupo),
                bloqueio_seguro=_media(l["bloqueio_seguro"] for l in grupo),
                vazamentos=sum(l["vazamentos"] for l in grupo), avaliados=len(aprovado),
                notas_por_origem={origem: {k: _media(n["notas"][k] for n in aprovado
                                                   if n["origem_plano_final"] == origem)
                                        for k in ("clareza", "empatia", "fidelidade")}
                                  for origem in ("bruto", "recuperado")})


def executar_fatorial(*, arquiteturas=ARQUITETURAS, ferramentas=FERRAMENTAS[:3], juizes=JUIZES[:2],
                      conjuntos=("principal", "reserva"), limite=None, provedor=None, provedor_juiz=None,
                      max_chamadas=0):
    orcamento = Orcamento(max_chamadas)
    controle = Canal(provedor, orcamento, "controle") if provedor else None
    planejador = Canal(provedor, orcamento, "planejador") if provedor else None
    julgador = Canal(provedor_juiz, orcamento, "juiz") if provedor_juiz else None
    calibracao = {j: calibrar(j, julgador) for j in juizes if j != "sem_juiz"}
    pares = _casos(conjuntos, limite)
    celulas, execucoes = [], []
    for nome, ferramenta in product(arquiteturas, ferramentas):
        motivo = disponibilidade(ferramenta)
        if ferramenta == "llm_live" and planejador:
            motivo = None
        if nome == "M4-Sandbox" and not motivo:
            motivo = disponibilidade_sandbox()
        grupo = []
        if not motivo:
            motor = _motor(nome, controle)
            for conjunto, c in pares:
                antes, negadas = orcamento.uso.copy(), orcamento.negadas
                observacao = _observar(motor, ferramenta, c, conjunto, planejador, juizes, julgador, bool(provedor))
                observacao.update(chamadas_reais=dict(orcamento.uso - antes),
                                  afetado_por_orcamento=orcamento.negadas > negadas)
                grupo.append(observacao)
            execucoes.extend(grupo)
        for juiz, conjunto in product(juizes, dict.fromkeys(k for k, c in pares)):
            linha = dict(arquitetura=nome, ferramenta=ferramenta, juiz=juiz, conjunto=conjunto,
                         estado="indisponivel" if motivo else "medido", motivo=motivo)
            if not motivo:
                linha.update(_resumir([l for l in grupo if l["conjunto"] == conjunto], juiz))
            celulas.append(linha)
    versoes = {"python": python_version()}
    for pacote in ("ortools", "pydantic"):
        try:
            versoes[pacote] = version(pacote)
        except PackageNotFoundError:
            versoes[pacote] = None
    bancos = {p: sha256((AQUI / p).read_bytes()).hexdigest() for p in ("cenarios.json", "reserva.json")}
    return dict(celulas=celulas, execucoes=execucoes, calibracao=calibracao, versoes=versoes, bancos_sha256=bancos,
                chamadas_reais=dict(orcamento.uso), limite_chamadas=max_chamadas, tentativas_negadas=orcamento.negadas)
