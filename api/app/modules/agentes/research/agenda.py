"""Agenda do estudante no domínio ([2.4] / ADR-0007): janelas sem cruzar a meia-noite e janelas livres.

O cliente do Google Calendar (somente leitura) fica em `app/infra/google_agenda.py`; aqui ficam as regras que
não dependem de HTTP e a `AgendaLocal`, usada quando o estudante não conectou a agenda.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta

from app.modules.agentes.analysis.janelas import hora, minutos, por_dia, subtrair, unir
from app.modules.agentes.contratos import Janela, ProvedorAgenda

logger = logging.getLogger("studybuddy.research.agenda")

FIM_DIA_MIN = 23 * 60 + 59


class ErroAgenda(RuntimeError):
    """Falha na leitura ou configuração da integração somente leitura do Google Calendar."""

    def __init__(self, mensagem: str, *, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


def iterar_dias(inicio: date, fim: date) -> list[date]:
    if fim < inicio:
        return []
    total = (fim - inicio).days + 1
    return [inicio + timedelta(days=i) for i in range(total)]


def quebrar_evento_em_janelas(
    dt_inicio: datetime,
    dt_fim: datetime,
    *,
    dia_min: date | None = None,
    dia_max: date | None = None,
) -> list[Janela]:
    """Converte um intervalo `[dt_inicio, dt_fim)` em uma ou mais `Janela`, sem cruzar a meia-noite."""
    if dt_fim <= dt_inicio:
        return []

    janelas: list[Janela] = []
    cursor = dt_inicio
    while cursor.date() < dt_fim.date():
        dia_atual = cursor.date()
        ini_t = time(cursor.hour, cursor.minute)
        if ini_t < time(23, 59):
            if (dia_min is None or dia_atual >= dia_min) and (dia_max is None or dia_atual <= dia_max):
                janelas.append(Janela(dia=dia_atual, inicio=ini_t, fim=time(23, 59)))
        cursor = datetime.combine(dia_atual + timedelta(days=1), time(0, 0), tzinfo=dt_inicio.tzinfo)

    dia_final = dt_fim.date()
    ini_final = time(cursor.hour, cursor.minute)
    fim_final = time(dt_fim.hour, dt_fim.minute)
    if ini_final < fim_final:
        if (dia_min is None or dia_final >= dia_min) and (dia_max is None or dia_final <= dia_max):
            janelas.append(Janela(dia=dia_final, inicio=ini_final, fim=fim_final))

    return janelas


def derivar_janelas_livres(
    dias: Iterable[date],
    *,
    ocupados: Iterable[Janela] = (),
    sono: Iterable[Janela] = (),
    refeicoes: Iterable[Janela] = (),
    expediente_estudo: tuple[time, time] = (time(7, 0), time(18, 0)),
) -> list[Janela]:
    """Deriva as janelas `livres` do dia recortando o horário ativo contra sono, refeições e ocupados."""
    ini_base = minutos(expediente_estudo[0])
    fim_base = minutos(expediente_estudo[1])
    if ini_base >= fim_base:
        ini_base, fim_base = 7 * 60, 18 * 60

    cortes_por_dia = por_dia([*sono, *refeicoes])
    ocupados_por_dia = por_dia(ocupados)

    livres: list[Janela] = []
    for dia in dias:
        base_dia = [(ini_base, fim_base)]
        cortes = unir([*cortes_por_dia.get(dia, []), *ocupados_por_dia.get(dia, [])])
        for a, b in subtrair(base_dia, cortes):
            if a < b:
                livres.append(Janela(dia=dia, inicio=hora(a), fim=hora(b)))
    return livres


class AgendaLocal(ProvedorAgenda):
    """Agenda sem Google: ocupados conhecidos (compromissos) e livres derivados do expediente, sono e refeições."""

    def __init__(
        self,
        *,
        livres: list[Janela] | None = None,
        ocupados: list[Janela] | None = None,
        sono: list[Janela] | None = None,
        refeicoes: list[Janela] | None = None,
        expediente_estudo: tuple[time, time] = (time(7, 0), time(18, 0)),
    ) -> None:
        self._livres_fixos = list(livres) if livres is not None else None
        self._ocupados = list(ocupados or [])
        self._sono = list(sono or [])
        self._refeicoes = list(refeicoes or [])
        self._expediente = expediente_estudo

    def ler_janelas(self, inicio: date, fim: date) -> tuple[list[Janela], list[Janela]]:
        ocupados_periodo = [j for j in self._ocupados if inicio <= j.dia <= fim]
        ocupados_periodo.extend(self._ocupados_extras(inicio, fim))
        ocupados_periodo.sort(key=lambda j: (j.dia, j.inicio, j.fim))

        if self._livres_fixos is not None:
            livres_periodo = [j for j in self._livres_fixos if inicio <= j.dia <= fim]
            return livres_periodo, ocupados_periodo

        dias = iterar_dias(inicio, fim)
        livres_derivados = derivar_janelas_livres(
            dias,
            ocupados=ocupados_periodo,
            sono=self._sono,
            refeicoes=self._refeicoes,
            expediente_estudo=self._expediente,
        )
        return livres_derivados, ocupados_periodo

    def _ocupados_extras(self, inicio: date, fim: date) -> list[Janela]:
        """Ponto de extensão para outras fontes de ocupados (os testes injetam eventos crus do Google)."""
        return []
