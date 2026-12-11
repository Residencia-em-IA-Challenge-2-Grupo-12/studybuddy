"""Planejadores independentes para a bancada experimental."""
import math
from collections import defaultdict
from datetime import date, time, timedelta
from importlib.util import find_spec
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.modules.agentes.analysis.agente import AgenteAnalysis
from app.modules.agentes.analysis.alocacao import avisos_alocacao, deficit_por_material
from app.modules.agentes.analysis.invariantes import todas
from app.modules.agentes.analysis.janelas import disponivel, hora, minutos, por_dia as janelas_por_dia, sobrepoe
from app.modules.agentes.analysis.tecnicas import TECNICA_PADRAO
from app.modules.agentes.contratos import BlocoEstudo, PropostaGrade, gerar_bloco_ocorrencia_id
from .ritmo import ciclo
from app.modules.agentes.validation import AgenteValidation


class Atribuicao(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    material_id: str
    dia: date
    inicio: time
    foco_min: int = Field(gt=0)
    pausa_min: int = Field(ge=0)


class PlanoLLM(BaseModel):
    tokens_saida: ClassVar[int] = 2048
    model_config = ConfigDict(extra="forbid", strict=True)
    blocos: list[Atribuicao] = Field(max_length=256)


def disponibilidade(nome):
    if nome not in {"heuristica", "cp_sat", "llm_nulo", "llm_live"}:
        raise ValueError(f"Planejador desconhecido: {nome}")
    if nome == "cp_sat" and find_spec("ortools") is None:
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
                    PlanoLLM, "Planeje do zero a semana; retorne somente JSON com blocos de material_id, dia, inicio, foco_min e pausa_min. Respeite disponibilidade, pausas e limites.",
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
        for dia, livres in disponivel(ctx).items():
            if not ctx.semana_inicio <= dia < ctx.semana_inicio + timedelta(days=7):
                continue
            for m in ctx.materiais:
                if (m.prazo and dia >= m.prazo) or (reducao and m.carga != "baixa"):
                    continue
                f = min(foco, math.ceil(m.horas_estimadas * 60))
                # Com duração fixa, foco menor não corresponde ao ciclo contratado.
                if restricoes and restricoes.duracao_bloco_min is not None and f != foco:
                    continue
                for ini, fim in livres:
                    for inicio in range(ini, min(fim - f - pausa, 1439 - f - pausa) + 1, 15):
                        if m.carga == "alta" and sobrepoe((inicio, inicio + f + pausa), vales.get(dia, [])):
                            continue
                        x = modelo.NewBoolVar(f"x{len(candidatos)}")
                        a = Atribuicao(material_id=m.id, dia=dia, inicio=hora(inicio), foco_min=f, pausa_min=pausa)
                        candidatos.append((a, x))
                        por_dia[dia].append((a, x))
                        por_material[m.id].append((a, x))
                        intervalos[dia].append(modelo.NewOptionalIntervalVar(inicio, f + pausa, inicio + f + pausa, x, f"i{len(candidatos)}"))
        for dia, itens in por_dia.items():
            modelo.AddNoOverlap(intervalos[dia])
            modelo.Add(sum(a.foco_min * x for a, x in itens) <= limites.carga_max_diaria_min)
            if reducao:
                modelo.Add(sum(x for _, x in itens) <= settings.analysis_reducao_max_blocos_dia)
        for m in ctx.materiais:
            modelo.Add(sum(a.foco_min * x for a, x in por_material[m.id]) <= math.ceil(m.horas_estimadas * 60))
        if restricoes and restricoes.teto_semanal_min is not None:
            modelo.Add(sum((a.foco_min + a.pausa_min) * x for a, x in candidatos) <= restricoes.teto_semanal_min)
        modelo.Maximize(sum(a.foco_min * x for a, x in candidatos))
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.max_time_in_seconds = 5
        status = solver.Solve(modelo)
        registro.update(status_solver=solver.StatusName(status), candidatos=len(candidatos))
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise RuntimeError(f"CP-SAT sem solução: {solver.StatusName(status)}")
        return [a for a, x in candidatos if solver.Value(x)]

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
    if nome == "cp_sat" and motivo:
        raise RuntimeError(motivo)
    if nome == "llm_live" and (provedor is None or not callable(getattr(provedor, "consultar", None))):
        raise ValueError(motivo)
    return PlanejadorExperimental(nome, provedor)
