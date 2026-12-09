"""Limiares determinísticos do check-in e proteção de sono, compartilhados pelos agentes."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, time, timedelta
from typing import Literal

from app.core.config import settings

from .contratos import CheckIn, Janela

_SEGUNDOS_DIA = 24 * 60 * 60
_FIM_DIA_SONO_SEG = 23 * 3600 + 59 * 60  # convenção de contratos.py: sono cruzando meia-noite termina em 23:59

Intervalo = tuple[int, int]  # [inicio_seg, fim_seg) dentro do dia


@dataclass(frozen=True)
class LimiaresEfetivos:
    """Limiares de sobrecarga após aplicar eventual corte automático do check-in."""

    carga_max_diaria_min: int
    bloco_continuo_max_min: int
    percentual_corte_aplicado: float
    motivos_corte: tuple[str, ...] = ()


def _para_segundos(t: time) -> int:
    return t.hour * 3600 + t.minute * 60 + t.second


def _unir(intervalos: Iterable[Intervalo], *, unir_adjacentes: bool = True) -> list[Intervalo]:
    out: list[Intervalo] = []
    for ini, fim in sorted(intervalos):
        if out and (ini <= out[-1][1] if unir_adjacentes else ini < out[-1][1]):
            out[-1] = (out[-1][0], max(out[-1][1], fim))
        else:
            out.append((ini, fim))
    return out


def _subtrair(base: list[Intervalo], cortes: list[Intervalo]) -> list[Intervalo]:
    out: list[Intervalo] = []
    for a, b in base:
        pedacos = [(a, b)]
        for c, d in cortes:
            pedacos = [
                p
                for x, y in pedacos
                for p in ((x, min(y, c)), (max(x, d), y))
                if p[0] < p[1]
            ]
        out.extend(pedacos)
    return _unir(out, unir_adjacentes=True)


def _por_dia(janelas: Iterable[Janela], *, unir_adjacentes: bool = True) -> dict[date, list[Intervalo]]:
    dias: dict[date, list[Intervalo]] = defaultdict(list)
    for j in janelas:
        dias[j.dia].append((_para_segundos(j.inicio), _para_segundos(j.fim)))
    return {dia: _unir(ivs, unir_adjacentes=unir_adjacentes) for dia, ivs in dias.items()}


def calcular_limiares(
    checkin: CheckIn,
    *,
    carga_max_diaria_min: int | None = None,
    bloco_continuo_max_min: int | None = None,
    percentual_corte: float | None = None,
    estresse_alto: int | None = None,
    sono_min_horas: float | None = None,
) -> LimiaresEfetivos:
    """Calcula os limiares efetivos de carga diária e foco contínuo a partir do check-in.

    - Sem estresse alto nem privação de sono: aplica 100% dos limiares de `config.py`.
    - Com 1 sinal moderado (ex.: estresse == 4 ou sono entre 5h e 6h): metade do corte configurado.
    - Com sinal severo (estresse >= 5 ou sono < 5h) ou ambos os sinais presentes: aplica o corte
      completo (`validation_percentual_corte`, padrão 30%).
    """
    base_diaria = settings.validation_carga_max_diaria_min if carga_max_diaria_min is None else carga_max_diaria_min
    base_continuo = (
        settings.validation_bloco_continuo_max_min if bloco_continuo_max_min is None else bloco_continuo_max_min
    )
    teto_corte = settings.validation_percentual_corte if percentual_corte is None else percentual_corte
    teto_corte = max(0.0, min(0.9, teto_corte))
    limiar_estresse = settings.validation_estresse_alto if estresse_alto is None else estresse_alto
    limiar_sono = settings.validation_sono_min_horas if sono_min_horas is None else sono_min_horas

    motivos: list[str] = []
    severidade = 0.0

    if checkin.estresse >= limiar_estresse:
        motivos.append(f"estresse alto ({checkin.estresse}/5)")
        severidade += 1.0 if checkin.estresse > limiar_estresse else 0.5

    if checkin.horas_sono < limiar_sono:
        motivos.append(f"privação de sono ({checkin.horas_sono:g}h)")
        severidade += 1.0 if checkin.horas_sono < (limiar_sono - 1.0) else 0.5

    fator = min(1.0, severidade)
    corte_aplicado = round(teto_corte * fator, 4)

    diaria_efetiva = max(1, round(base_diaria * (1.0 - corte_aplicado)))
    continuo_efetivo = max(1, round(base_continuo * (1.0 - corte_aplicado)))
    return LimiaresEfetivos(
        carga_max_diaria_min=diaria_efetiva,
        bloco_continuo_max_min=continuo_efetivo,
        percentual_corte_aplicado=corte_aplicado,
        motivos_corte=tuple(motivos),
    )


def janelas_higiene_sono(
    sono: Iterable[Janela],
    *,
    higiene_sono_min: int | None = None,
) -> dict[date, list[Intervalo]]:
    """Calcula a janela de higiene do sono (ex.: 60 min antes de dormir) para cada início de sono.

    Respeita a convenção de `contratos.py` para sono que cruza a meia-noite: quando um dia
    termina dormindo (fim >= 23:59) e o dia seguinte começa dormindo em 00:00, trata 00:00
    como continuação do mesmo sono, sem gerar higiene falsa no meio da madrugada.
    """
    margem = settings.validation_margem_sono_min if higiene_sono_min is None else higiene_sono_min
    if margem <= 0:
        return {}

    higiene_seg = margem * 60
    sono_por_dia = _por_dia(sono, unir_adjacentes=True)
    dias_cruza_meia_noite = {
        dia for dia, ivs in sono_por_dia.items() if any(fim >= _FIM_DIA_SONO_SEG for _, fim in ivs)
    }

    brutas: dict[date, list[Intervalo]] = defaultdict(list)
    for dia, ivs in sono_por_dia.items():
        for ini, _ in ivs:
            if ini == 0 and (dia - timedelta(days=1)) in dias_cruza_meia_noite:
                continue
            if ini >= higiene_seg:
                brutas[dia].append((ini - higiene_seg, ini))
            else:
                if ini > 0:
                    brutas[dia].append((0, ini))
                falta = higiene_seg - ini
                brutas[dia - timedelta(days=1)].append((_SEGUNDOS_DIA - falta, _SEGUNDOS_DIA))

    resultado: dict[date, list[Intervalo]] = {}
    for dia, ivs in brutas.items():
        limpas = _subtrair(_unir(ivs, unir_adjacentes=True), sono_por_dia.get(dia, []))
        if limpas:
            resultado[dia] = limpas
    return resultado



EstadoCheckIn = Literal["descanso", "fadiga", "normal", "energia_alta"]


def estado_checkin(
    checkin: CheckIn, *, humor: int | None = None, fadiga: int | None = None,
    limiares: LimiaresEfetivos | None = None,
) -> EstadoCheckIn:
    """Decide o estado operacional pelos sinais observados e pelos limiares efetivos."""
    if fadiga == 5 or humor == 1 or checkin.horas_sono < settings.validation_sono_min_horas - 1:
        return "descanso"
    limiares = limiares or calcular_limiares(checkin)
    if (fadiga == 4 or humor == 2 or checkin.energia <= 2
            or limiares.percentual_corte_aplicado > 0):
        return "fadiga"
    if checkin.energia >= 4 and (fadiga is None or fadiga <= 2):
        return "energia_alta"
    return "normal"
