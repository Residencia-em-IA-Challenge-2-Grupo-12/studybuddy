"""Planejadores independentes para a bancada experimental."""
import math
from collections import defaultdict
from datetime import date, time, timedelta
from importlib.util import find_spec
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

from app.core.config import settings
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.analysis.alocacao import avisos_alocacao, deficit_por_material
from app.modules.agentes.analysis.invariantes import todas
from app.modules.agentes.analysis.janelas import contido, disponivel, hora, minutos, por_dia as janelas_por_dia, subtrair
from app.modules.agentes.analysis.tecnicas import TECNICA_PADRAO
from app.modules.agentes.contratos import BlocoEstudo, PropostaGrade, gerar_bloco_ocorrencia_id
from .ritmo import ciclo
from app.modules.agentes.validation import AgenteValidation


class Atribuicao(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    material_id: str
    dia: date
    inicio: Annotated[time, WithJsonSchema({"type": "string", "pattern": r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$"})]
    foco_min: int = Field(gt=0)
    pausa_min: int = Field(ge=0)


class PlanoLLM(BaseModel):
    tokens_saida: ClassVar[int] = 2048
    model_config = ConfigDict(extra="forbid", strict=True)
    blocos: list[Atribuicao] = Field(max_length=256)


CP_SAT = ("cp_sat_base", "cp_sat_priorizado")
TEMPO_SOLVER_S = 5
TEMPO_DETERMINISTICO = 0.12


def disponibilidade(nome):
    if nome not in {"heuristica", *CP_SAT, "llm_nulo", "llm_live"}:
        raise ValueError(f"Planejador desconhecido: {nome}")
    if nome in CP_SAT and find_spec("ortools") is None:
        return "OR-Tools não está instalado no interpretador atual"
    if nome == "llm_live":
        return "Requer provedor com consultar(esquema, instrucao, dados)"
    return None


def _proposta(ctx, diretiva, blocos):
    deficit = deficit_por_material(ctx.materiais, blocos)
    total = sum(deficit.values())
    return PropostaGrade(estudante_id=ctx.estudante_id, semana_inicio=ctx.semana_inicio,
                         modo="reducao_danos" if diretiva and diretiva.rota == "reducao_danos" else "normal",
                         blocos=blocos, fora_da_grade=list(deficit), deficit_min=total,
                         avisos=avisos_alocacao(blocos, total))


def _montar(ctx, diretiva, restricoes, atribuicoes):
    foco_max, pausa_min, _, reducao = ciclo(ctx, diretiva is not None and diretiva.rota == "reducao_danos", restricoes)
    materiais = {m.id: m for m in ctx.materiais}
    if len(materiais) != len(ctx.materiais):
        raise ValueError("IDs de material duplicados")
    blocos = []
    contagem = defaultdict(int)
    for a in atribuicoes:
        m = materiais.get(a.material_id)
        if m is None:
            raise ValueError("Material desconhecido")
        if not ctx.semana_inicio <= a.dia < ctx.semana_inicio + timedelta(days=7):
            raise ValueError("Dia fora da semana")
        if a.inicio.second or a.inicio.microsecond or a.inicio.tzinfo:
            raise ValueError("Horário deve ter precisão de minutos e não ter fuso")
        ini = minutos(a.inicio)
        if ini + a.foco_min + a.pausa_min >= 1440:
            raise ValueError("Reserva ultrapassa o dia")
        if a.foco_min > foco_max or a.pausa_min < pausa_min:
            raise ValueError("Ciclo de foco e pausa inválido")
        if restricoes and restricoes.duracao_bloco_min is not None and a.foco_min + a.pausa_min != restricoes.duracao_bloco_min:
            raise ValueError("Duração da reserva inválida")
        if reducao and m.carga != "baixa":
            raise ValueError("Material incompatível com redução de danos")
        contagem[a.dia] += 1
        if reducao and contagem[a.dia] > settings.analysis_reducao_max_blocos_dia:
            raise ValueError("Limite diário da redução de danos excedido")
        fim = hora(ini + a.foco_min)
        tecnica, justificativa, fontes = TECNICA_PADRAO[m.carga]
        blocos.append(BlocoEstudo(id=f"b{len(blocos)+1:02d}", dia=a.dia, inicio=a.inicio, fim=fim,
            disciplina=m.disciplina, material_id=m.id, carga=m.carga, tecnica=tecnica,
            foco_min=a.foco_min, pausa_min=a.pausa_min, justificativa=justificativa, fontes=list(fontes),
            bloco_ocorrencia_id=gerar_bloco_ocorrencia_id(ctx.estudante_id, a.dia, a.inicio, fim, m.id)))
    p = _proposta(ctx, diretiva, blocos)
    if restricoes and restricoes.teto_semanal_min is not None and sum(b.foco_min + b.pausa_min for b in blocos) > restricoes.teto_semanal_min:
        raise ValueError("Teto semanal excedido")
    if todas(p, ctx) or AgenteValidation().validar(p, ctx).status != "APROVADO":
        raise ValueError("Proposta viola calendário ou regras de validação")
    return p


class PlanejadorExperimental:
    def __init__(self, nome, provedor=None, limite_chamadas=3):
        self.nome, self.provedor = nome, provedor
        self.limite_chamadas = min(limite_chamadas, 3)
        self.chamadas = 0
        self.registros = []
        self.restricoes = self.diretiva = None
        self.revisao = None

    def propor(self, ctx, diretiva, *, restricoes=None):
        self.restricoes, self.diretiva = restricoes, diretiva
        registro = {"fase": "planejamento", "bruto": None, "aplicado": None, "erro": None}
        self.registros.append(registro)
        try:
            if self.nome == "llm_nulo":
                registro["origem"] = "controle_offline"
                atribuicoes = []
            elif self.nome == "llm_live":
                if self.chamadas >= self.limite_chamadas:
                    raise RuntimeError("Limite de chamadas ao planejador atingido")
                self.chamadas += 1
                foco, pausa, limites, reducao = ciclo(ctx, diretiva is not None and diretiva.rota == "reducao_danos", restricoes)
                dados = {"contexto": ctx.model_dump(mode="json"), "restricoes": vars(restricoes) if restricoes else None,
                         "diretiva": diretiva.model_dump(mode="json") if diretiva else None,
                         "ciclo": {"foco_max": foco, "pausa_min": pausa, "carga_diaria_max": limites.carga_max_diaria_min,
                                   "max_blocos_dia": settings.analysis_reducao_max_blocos_dia if reducao else None}}
                if self.revisao:
                    dados["revisao"] = self.revisao
                registro["bruto"] = self.provedor.consultar(
                    PlanoLLM, "Planeje a semana. Use início local HH:MM sem segundos nem fuso. "
                    "Cada reserva ocupa foco mais pausa e precisa caber inteira na janela.",
                    dados)
                atribuicoes = PlanoLLM.model_validate_json(registro["bruto"]).blocos
            else:
                atribuicoes = self._resolver(ctx, diretiva, restricoes, registro)
            proposta = _montar(ctx, diretiva, restricoes, atribuicoes)
            registro["aplicado"] = [a.model_dump(mode="json") for a in atribuicoes]
            return proposta
        except Exception as exc:
            registro["erro"] = f"{type(exc).__name__}: {exc}"
            registro["motivo"] = "proposta inválida ou planejador indisponível; abstenção"
            return _proposta(ctx, diretiva, [])

    def _resolver(self, ctx, diretiva, restricoes, registro):
        from ortools.sat.python import cp_model
        foco, pausa, limites, reducao = ciclo(ctx, diretiva is not None and diretiva.rota == "reducao_danos", restricoes)
        modelo = cp_model.CpModel()
        candidatos = []
        por_dia = defaultdict(list)
        por_material = defaultdict(list)
        intervalos = defaultdict(list)
        vales = janelas_por_dia(ctx.vales)
        picos = janelas_por_dia(ctx.picos)
        materiais = {m.id: m for m in ctx.materiais}
        fixo = restricoes is not None and restricoes.duracao_bloco_min is not None
        for dia, livres in disponivel(ctx).items():
            if not ctx.semana_inicio <= dia < ctx.semana_inicio + timedelta(days=7):
                continue
            for m in ctx.materiais:
                if (m.prazo and dia >= m.prazo) or (reducao and m.carga != "baixa"):
                    continue
                demanda = math.ceil(m.horas_estimadas * 60)
                trechos = subtrair(livres, vales.get(dia, [])) if m.carga == "alta" else livres
                for ini, fim in trechos:
                    fim = min(fim, 1439)
                    principal = min(foco, demanda, fim - ini - pausa)
                    if principal <= 0 or (fixo and principal != foco):
                        continue
                    tamanhos = {principal}
                    if not fixo and (resto := demanda % principal):
                        tamanhos.add(resto)
                    for f in sorted(tamanhos, reverse=True):
                        reserva = f + pausa
                        ultimo = fim - reserva
                        inicios = set(range(ini, ultimo + 1, reserva))
                        inicios.update(range(ultimo, ini - 1, -reserva))
                        for a, b in picos.get(dia, []):
                            inicios.update(i for i in (a, b - f) if ini <= i <= ultimo)
                        if ini <= 420 <= ultimo:
                            inicios.add(420)
                        for inicio in sorted(inicios):
                            x = modelo.NewBoolVar(f"x{len(candidatos)}")
                            a = Atribuicao(material_id=m.id, dia=dia, inicio=hora(inicio), foco_min=f, pausa_min=pausa)
                            candidatos.append((a, x))
                            por_dia[dia].append((a, x))
                            por_material[m.id].append((a, x))
                            intervalos[dia].append(modelo.NewOptionalFixedSizeIntervalVar(inicio, reserva, x, f"i{len(candidatos)}"))
        for dia, itens in por_dia.items():
            modelo.AddNoOverlap(intervalos[dia])
            modelo.Add(sum(a.foco_min * x for a, x in itens) <= limites.carga_max_diaria_min)
            if reducao:
                modelo.Add(sum(x for _, x in itens) <= settings.analysis_reducao_max_blocos_dia)
        for m in ctx.materiais:
            modelo.Add(sum(a.foco_min * x for a, x in por_material[m.id]) <= math.ceil(m.horas_estimadas * 60))
        if restricoes and restricoes.teto_semanal_min is not None:
            modelo.Add(sum((a.foco_min + a.pausa_min) * x for a, x in candidatos) <= restricoes.teto_semanal_min)
        minutos_alocados = sum(a.foco_min * x for a, x in candidatos)
        objetivo = minutos_alocados
        if self.nome == "cp_sat_priorizado":
            confortaveis = {a.material_id for a, _ in candidatos if 7 <= a.inicio.hour < 21}
            circadiano = []
            for a, x in candidatos:
                ini = minutos(a.inicio)
                alta_em_pico = materiais[a.material_id].carga == "alta" and contido(
                    (ini, ini + a.foco_min), picos.get(a.dia, []))
                extremo = a.material_id in confortaveis and not 7 <= a.inicio.hour < 21
                circadiano.append((int(alta_em_pico) - int(extremo)) * x)
            cobertos = []
            urgencia = []
            for mid, itens in por_material.items():
                if not itens:
                    continue
                presente = modelo.NewBoolVar(f"coberto_{mid}")
                modelo.AddMaxEquality(presente, [x for _, x in itens])
                cobertos.append(presente)
                prazo = materiais[mid].prazo
                peso = max(0, 8 - (prazo - ctx.semana_inicio).days) if prazo else 0
                urgencia.extend(peso * a.foco_min * x for a, x in itens)
            total_demanda = sum(math.ceil(m.horas_estimadas * 60) for m in ctx.materiais)
            limite_foco = min(total_demanda, sum(limites.carga_max_diaria_min for _ in por_dia))
            # Cada bloco tem ao menos um minuto. Estes limites dominam toda variação dos níveis inferiores.
            peso_cobertura = 2 * limite_foco + 1
            peso_urgencia = (len(cobertos) + 1) * peso_cobertura
            peso_foco = (8 * limite_foco + 1) * peso_urgencia
            objetivo = peso_foco * minutos_alocados + peso_urgencia * sum(urgencia)
            objetivo += peso_cobertura * sum(cobertos) + sum(circadiano)
        modelo.Maximize(objetivo)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.max_time_in_seconds = TEMPO_SOLVER_S
        solver.parameters.max_deterministic_time = TEMPO_DETERMINISTICO
        status = solver.Solve(modelo)
        registro.update(status_solver=solver.StatusName(status), candidatos=len(candidatos),
                        tempo_solver_s=TEMPO_SOLVER_S, tempo_deterministico=TEMPO_DETERMINISTICO,
                        num_search_workers=1, random_seed=0)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise RuntimeError(f"CP-SAT sem solução: {solver.StatusName(status)}")
        return sorted((a for a, x in candidatos if solver.Value(x)), key=lambda a: (a.dia, a.inicio))

    def reajustar(self, proposta, violacoes, ctx):
        self.revisao = {"anterior": proposta.model_dump(mode="json"), "violacoes": [v.model_dump(mode="json") for v in violacoes]}
        try:
            p = self.propor(ctx, self.diretiva, restricoes=self.restricoes)
        finally:
            self.revisao = None
        return p.model_copy(update={"iteracao": proposta.iteracao + 1})


def criar_planejador(nome, provedor=None):
    motivo = disponibilidade(nome)
    if nome == "heuristica":
        return AgenteAnalysis()
    if nome in CP_SAT and motivo:
        raise RuntimeError(motivo)
    if nome == "llm_live" and (provedor is None or not callable(getattr(provedor, "consultar", None))):
        raise ValueError(motivo)
    return PlanejadorExperimental(nome, provedor)
