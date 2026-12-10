"""Aritmética de intervalos em minutos do dia, [ini, fim). Funções puras, sem LLM."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, time
from typing import Iterable

from app.modules.agentes.contratos import ContextoEstudante, Janela

from app.modules.agentes.limiares import janelas_higiene_sono

Intervalo = tuple[int, int]


def minutos(t: time) -> int:
    return t.hour * 60 + t.minute


def hora(m: int) -> time:
    return time(m // 60, m % 60)


def por_dia(janelas: Iterable[Janela]) -> dict[date, list[Intervalo]]:
    dias: dict[date, list[Intervalo]] = defaultdict(list)
    for j in janelas:
        dias[j.dia].append((minutos(j.inicio), minutos(j.fim)))
    return {d: unir(v) for d, v in dias.items()}


def unir(intervalos: Iterable[Intervalo]) -> list[Intervalo]:
    """Ordena e junta intervalos que se tocam ou se sobrepõem."""
    out: list[Intervalo] = []
    for a, b in sorted(intervalos):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def subtrair(base: list[Intervalo], cortes: list[Intervalo]) -> list[Intervalo]:
    out = []
    for a, b in base:
        pedacos = [(a, b)]
        for c, d in cortes:
            pedacos = [p for x, y in pedacos for p in ((x, min(y, c)), (max(x, d), y)) if p[0] < p[1]]
        out += pedacos
    return unir(out)


def intersecao(base: list[Intervalo], outros: list[Intervalo]) -> list[Intervalo]:
    return unir((max(a, c), min(b, d)) for a, b in base for c, d in outros if max(a, c) < min(b, d))


def contido(intervalo: Intervalo, em: list[Intervalo]) -> bool:
    a, b = intervalo
    return any(x <= a and b <= y for x, y in em)


def sobrepoe(intervalo: Intervalo, outros: list[Intervalo]) -> bool:
    a, b = intervalo
    return any(max(a, c) < min(b, d) for c, d in outros)


def disponivel(ctx: ContextoEstudante) -> dict[date, list[Intervalo]]:
    """Arredonda as bordas para dentro da disponibilidade, preservando bloqueios com segundos."""
    livres: dict[date, list[Intervalo]] = defaultdict(list)
    bloqueios: dict[date, list[Intervalo]] = defaultdict(list)
    for j in ctx.livres:
        inicio = minutos(j.inicio) + bool(j.inicio.second or j.inicio.microsecond)
        if inicio < minutos(j.fim):
            livres[j.dia].append((inicio, minutos(j.fim)))
    for j in [*ctx.ocupados, *ctx.sono, *ctx.refeicoes]:
        fim = minutos(j.fim) + bool(j.fim.second or j.fim.microsecond)
        bloqueios[j.dia].append((minutos(j.inicio), fim))
    for dia, intervalos in janelas_higiene_sono(ctx.sono).items():
        bloqueios[dia].extend((inicio // 60, (fim + 59) // 60) for inicio, fim in intervalos)
    return {d: v for d, iv in sorted(livres.items()) if (v := subtrair(iv, bloqueios[d]))}


@dataclass(frozen=True)
class TrechoLivre:
    dia: date
    ini: int
    fim: int


def trechos_livres(ctx: ContextoEstudante) -> list[TrechoLivre]:
    """Disponibilidade contígua após remover os bloqueios rígidos."""
    return [TrechoLivre(dia, ini, fim) for dia, intervalos in disponivel(ctx).items() for ini, fim in intervalos]


def recortar(base: list[TrechoLivre], cortes: dict[date, list[Intervalo]]) -> list[TrechoLivre]:
    return [TrechoLivre(f.dia, a, b) for f in base for a, b in subtrair([(f.ini, f.fim)], cortes.get(f.dia, []))]
