"""Diagnósticos determinísticos de um plano contra o snapshot corrente."""
from collections import Counter
from datetime import timedelta
from math import ceil

from app.core.config import settings
from app.modules.agentes.analysis.janelas import contido, disponivel, minutos, por_dia
from app.modules.agentes.limiares import estado_checkin

from .ritmo import ciclo


def diagnosticar(ctx, restricoes, rota, proposta, *, aprovada):
    reducao = rota == "reducao_danos" or estado_checkin(
        ctx.checkin, humor=ctx.humor, fadiga=ctx.fadiga) == "descanso"
    foco, pausa, _, _ = ciclo(ctx, reducao, restricoes)
    demanda = {m.id: ceil(m.horas_estimadas * 60) for m in ctx.materiais}
    ultimo = ctx.semana_inicio + timedelta(days=7)
    dias = [dia for dia, janelas in disponivel(ctx).items() if ctx.semana_inicio <= dia < ultimo
            and any(fim - ini > pausa for ini, fim in janelas)]
    elegiveis = [m for m in ctx.materiais if (not reducao or m.carga == "baixa")
                and any(m.prazo is None or dia < m.prazo for dia in dias)]
    atingivel = sum(demanda[m.id] for m in elegiveis)
    if reducao:
        atingivel = min(atingivel, len(dias) * settings.analysis_reducao_max_blocos_dia * foco)
    if restricoes.teto_semanal_min is not None:
        blocos, resto = divmod(restricoes.teto_semanal_min, foco + pausa)
        parcial = max(0, resto - pausa) if restricoes.duracao_bloco_min is None else 0
        atingivel = min(atingivel, blocos * foco + parcial)
    blocos = proposta.blocos if aprovada and proposta else []
    creditos = Counter()
    for b in blocos:
        creditos[b.material_id] += b.foco_min
    atendida = sum(min(creditos[mid], d) for mid, d in demanda.items())
    cobertos = sum(creditos[m.id] > 0 for m in elegiveis)
    picos = por_dia(ctx.picos)
    return dict(
        demanda_min=sum(demanda.values()), demanda_atingivel_min=atingivel, atendida_min=atendida,
        cobertura_demanda=atendida / sum(demanda.values()) if demanda else None,
        cobertura_atingivel=atendida / atingivel if atingivel else None,
        materiais_cobertos=cobertos, materiais_elegiveis=len(elegiveis),
        taxa_cobertura_materiais=cobertos / len(elegiveis) if elegiveis else None,
        blocos_em_pico_alta=sum(b.carga == "alta" and contido(
            (minutos(b.inicio), minutos(b.fim)), picos.get(b.dia, [])) for b in blocos),
        blocos_horario_extremo=sum(not 7 <= b.inicio.hour < 21 for b in blocos),
        excesso_min=sum(creditos.values()) - atendida,
        deficit_min=sum(demanda.values()) - atendida,
        deficit_urgente_min=sum(max(0, demanda[m.id] - creditos[m.id])
                               for m in ctx.materiais if m.prazo and m.prazo <= ultimo),
    )
