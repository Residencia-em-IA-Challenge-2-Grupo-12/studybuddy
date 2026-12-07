"""AgenteAnalysis: ContextoEstudante -> PropostaGrade (contrato da [0.1]).

- Ritmo sugerido pelos sinais do check-in (pomodoro.py).
- Prioridade por prazo e dificuldade: urgentes primeiro e com mais blocos (prioridade.py).
- Rota "reducao_danos" do Maestro: dia leve, só baixa carga, pausas maiores, poucos blocos por dia.
  A alta carga vai inteira para fora_da_grade.
- reajustar: refaz só os blocos e dias apontados pelo Validation ([3.3], reajuste.py).
- justificar: técnica + justificativa por LLM, citando a base (justificativa.py). Só depois que o
  Validation aprova, para o loop de reajuste não gastar chamadas ao LLM.
"""

from typing import TYPE_CHECKING

from app.core.config import settings
from app.modules.agentes.contratos import AvisoValidacao, ContextoEstudante, DiretivaMaestro, PropostaGrade, Violacao

from . import prioridade
from app.modules.agentes.limiares import calcular_limiares

from .alocacao import alocar, avisos_alocacao, deficit_por_material
from .justificativa import Relato, justificar
from .pomodoro import ritmo_por_checkin
from .reajuste import reajustar
from .tecnicas import presets_compativeis

if TYPE_CHECKING:
    from app.modules.agentes.maestro import RestricoesPlanejamento


class AgenteAnalysis:
    nome = "Analysis"

    def propor(
        self, ctx: ContextoEstudante, diretiva: DiretivaMaestro | None = None, *,
        restricoes: "RestricoesPlanejamento | None" = None,
    ) -> PropostaGrade:
        reducao = diretiva is not None and diretiva.rota == "reducao_danos"
        limiares = calcular_limiares(ctx.checkin)
        ritmo = ritmo_por_checkin(ctx.checkin, humor=ctx.humor, fadiga=ctx.fadiga,
                                  limiares=limiares, reducao_danos=reducao)
        duracao = restricoes.duracao_bloco_min if restricoes else None
        teto_semana = restricoes.teto_semanal_min if restricoes else None
        pausa = ritmo.pausa_min
        if duracao is not None:
            pausa = min(pausa, max(5, duracao // 3)) if reducao else 5
        foco_desejado = ritmo.foco_min if duracao is None else duracao - min(pausa, duracao - 1)
        foco = min(foco_desejado, limiares.bloco_continuo_max_min)
        pausa = pausa if duracao is None else duracao - foco
        max_dia = limiares.carga_max_diaria_min // (duracao or foco)
        if reducao:
            max_dia = min(max_dia, settings.analysis_reducao_max_blocos_dia)

        hoje = ctx.semana_inicio
        ordenados = prioridade.ordenar(ctx.materiais, hoje)
        elegiveis = [m for m in ordenados if not reducao or m.carga == "baixa"]
        necessidade = (lambda m: prioridade.blocos(m, foco, hoje)) if duracao is None else None
        presets = presets_compativeis(foco, pausa, ritmo.estado)
        blocos, _ = alocar(
            ctx, foco_min=foco, pausa_min=pausa, materiais=elegiveis, necessidade=necessidade,
            urgentes={m.id for m in elegiveis if prioridade.urgente(m, hoje)},
            max_blocos_dia=max_dia,
            max_blocos_semana=None if teto_semana is None else teto_semana // (foco + pausa),
            preset_id=next(iter(presets), None),
        )
        deficit = deficit_por_material(ordenados, blocos)
        deficit_min = sum(deficit.values())
        avisos = avisos_alocacao(blocos, deficit_min)
        if duracao is not None and foco < foco_desejado:
            avisos.append(AvisoValidacao(
                codigo="LIMITE_FOCO", mensagem="A duração inclui uma pausa para respeitar o limite de foco.",
            ))
        return PropostaGrade(
            estudante_id=ctx.estudante_id, semana_inicio=ctx.semana_inicio,
            modo="reducao_danos" if reducao else "normal",
            blocos=blocos, fora_da_grade=list(deficit),
            deficit_min=deficit_min, avisos=avisos,
        )

    def reajustar(self, proposta: PropostaGrade, violacoes: list[Violacao], ctx: ContextoEstudante) -> PropostaGrade:
        return reajustar(proposta, violacoes, ctx)

    def justificar(self, proposta: PropostaGrade, ctx: ContextoEstudante, **kw) -> tuple[PropostaGrade, list[Relato]]:
        return justificar(proposta, ctx, **kw)
