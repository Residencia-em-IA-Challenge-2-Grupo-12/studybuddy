"""Rotina de longo prazo: busca e baixa aos poucos, com pausas curtas e longas e teto diário.

Uma rodada = coletar até `paginas_por_rodada` páginas + baixar até `downloads_por_rodada` PDFs em lotes,
com pausa curta entre lotes. Entre rodadas, pausa longa. Batido o teto do dia, dorme até a meia-noite.
Tudo fica no banco, então parar e subir de novo retoma de onde estava.
"""

import random
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable


@dataclass(frozen=True)
class Ritmo:
    paginas_por_rodada: int = 40
    downloads_por_rodada: int = 300
    lote: int = 50
    pausa_curta: tuple[float, float] = (60, 180)          # segundos entre lotes
    pausa_longa: tuple[float, float] = (90 * 60, 180 * 60)  # segundos entre rodadas
    max_downloads_dia: int = 1500


def ate_amanha(agora: datetime) -> float:
    amanha = (agora + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    return (amanha - agora).total_seconds()


def rodar(
    ritmo: Ritmo,
    coletar: Callable[[int], dict],                # max_paginas -> resumo (com "paginas")
    baixar: Callable[[int], dict],                 # limite -> resumo (com "contagens" e "rejeicoes")
    baixados_hoje: Callable[[], int],
    rodadas: int | None = None,                    # None: para sempre
    sincronizar: Callable[[], dict] | None = None,  # envia a bronze ao Databricks ao fim da rodada
    dormir: Callable[[float], None] = time.sleep,
    agora: Callable[[], datetime] = datetime.now,
    sortear: Callable[[float, float], float] = random.uniform,
    log=print,
    fatais: tuple[type[BaseException], ...] = (),   # erros que não passam na próxima rodada (ex.: banco caiu)
) -> None:
    rodada = 0
    while rodadas is None or rodada < rodadas:
        rodada += 1
        log(f"[{agora():%Y-%m-%d %H:%M}] rodada {rodada}")
        try:
            dormiu_ate_amanha = _rodada(ritmo, coletar, baixar, baixados_hoje, dormir, agora, sortear, log)
            if sincronizar:
                sincronizar()
        except fatais:  # sem recuperação dentro do processo: sai, e o Docker (restart) sobe de novo
            log("  erro fatal (conexão perdida?); encerrando para o container reiniciar:\n" + traceback.format_exc())
            raise
        except Exception:  # um erro numa rodada não derruba a rotina: registra e tenta na próxima
            log("  rodada falhou:\n" + traceback.format_exc())
            dormiu_ate_amanha = False

        if rodadas is not None and rodada >= rodadas:
            break
        if dormiu_ate_amanha:  # já esperou a virada do dia: a pausa longa só atrasaria o novo dia
            continue
        espera = sortear(*ritmo.pausa_longa)
        log(f"  próxima rodada em {espera / 60:.0f} min")
        dormir(espera)


def _rodada(ritmo, coletar, baixar, baixados_hoje, dormir, agora, sortear, log) -> bool:
    """Roda uma rodada. Devolve True se parou no teto diário e já dormiu até a virada do dia."""
    coletar(ritmo.paginas_por_rodada)
    restante = ritmo.downloads_por_rodada
    while restante > 0:
        folga_dia = ritmo.max_downloads_dia - baixados_hoje()
        if folga_dia <= 0:
            espera = ate_amanha(agora())
            log(f"  teto de {ritmo.max_downloads_dia} PDFs no dia; dormindo {espera / 3600:.1f} h")
            dormir(espera)
            return True
        pedidos = min(ritmo.lote, restante, folga_dia)
        resumo = baixar(pedidos)
        processados = sum(resumo["contagens"].values()) + sum(resumo["rejeicoes"].values())
        restante -= pedidos
        if processados < pedidos:  # a fila acabou: o resto da rodada não tem o que baixar
            break
        if restante > 0:
            dormir(sortear(*ritmo.pausa_curta))
    return False
