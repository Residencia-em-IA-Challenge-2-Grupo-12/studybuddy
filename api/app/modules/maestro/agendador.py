"""Check-in matinal agendado ([1.4]).

Escolha do agendador: um laço no processo da API (tarefa do `lifespan`), sem APScheduler nem cron. O trabalho é uma
conferência por minuto, e quem garante um aviso por dia é a restrição única da tabela, não a memória do
agendador: restart, dois processos ou um minuto perdido não repetem nem pulam o aviso.

O disparo é um evento de sistema para o Maestro, que devolve a diretiva com a intenção "check-in"; o resultado é uma
notificação pendente. Nada mexe no plano: sem resposta do estudante, o dia segue como estava.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.modules.agentes.maestro import evento_checkin_matinal

from .notificacoes import FUSO_PADRAO, Alvo, RepositorioNotificacoes

logger = logging.getLogger("studybuddy.maestro.agendador")

INTERVALO_S = 60
JANELA = timedelta(hours=4)  # API fora do ar na hora de acordar: o aviso ainda sai, mas não vira cobrança à noite


def _zona(fuso: str) -> ZoneInfo:
    try:
        return ZoneInfo(fuso)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("fuso horário inválido; usando o padrão")
        return ZoneInfo(FUSO_PADRAO)


def hoje_no_fuso(fuso: str, agora: datetime) -> date:
    return agora.astimezone(_zona(fuso)).date()


def dia_do_disparo(alvo: Alvo, agora: datetime) -> date | None:
    """O dia do check-in que está na hora de pedir, ou None. `agora` precisa ter fuso."""
    local = agora.astimezone(_zona(alvo.fuso)).replace(tzinfo=None)
    for dia in (local.date(), local.date() - timedelta(days=1)):  # quem acorda às 23h tem a janela virando o dia
        if timedelta(0) <= local - datetime.combine(dia, alvo.acordar) < JANELA:
            return dia
    return None


class AgendadorCheckin:
    def __init__(self, repositorio: Callable[[], RepositorioNotificacoes],
                 relogio: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._repositorio = repositorio
        self._relogio = relogio

    def disparar(self) -> int:
        """Uma passada: cria as notificações que venceram e devolve quantas."""
        repo, agora, criadas = self._repositorio(), self._relogio(), 0
        for alvo in repo.alvos():
            dia = dia_do_disparo(alvo, agora)
            if dia is None:
                continue
            try:
                if repo.tem_checkin(alvo.estudante_id, dia):
                    continue
                diretiva, mensagem = evento_checkin_matinal()
                criadas += repo.criar(alvo.estudante_id, dia, diretiva.intencao, mensagem)
            except Exception:  # um estudante com problema não tira o aviso dos outros
                logger.exception("falha ao agendar o check-in de um estudante")
        if criadas:
            logger.info("check-in matinal: %d notificação(ões)", criadas)
        return criadas

    async def rodar(self, intervalo_s: float = INTERVALO_S) -> None:
        while True:
            try:
                await asyncio.to_thread(self.disparar)
            except Exception:  # banco fora do ar: tenta no próximo minuto
                logger.warning("agendador do check-in sem acesso ao banco; nova tentativa em %ss", intervalo_s)
            await asyncio.sleep(intervalo_s)
