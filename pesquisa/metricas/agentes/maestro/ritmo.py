"""Limites de ciclo observáveis, compartilhados pela auditoria de todas as ferramentas."""
from app.modules.agentes.analysis.pomodoro import ritmo_por_checkin
from app.modules.agentes.limiares import calcular_limiares


def ciclo(ctx, reducao, restricoes):
    limites = calcular_limiares(ctx.checkin)
    ritmo = ritmo_por_checkin(ctx.checkin, humor=ctx.humor, fadiga=ctx.fadiga,
                             limiares=limites, reducao_danos=reducao)
    duracao = restricoes.duracao_bloco_min if restricoes else None
    pausa = min(ritmo.pausa_min, duracao - 1) if duracao else ritmo.pausa_min
    foco = min(ritmo.foco_min if duracao is None else duracao - pausa,
               limites.bloco_continuo_max_min)
    if duracao:
        pausa = duracao - foco
    return foco, pausa, limites, reducao
