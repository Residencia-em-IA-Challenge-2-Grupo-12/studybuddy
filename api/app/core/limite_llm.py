"""Limites das rotas que chamam o LLM: cota por hora e por estudante, até 2 pedidos simultâneos por
estudante e uma fila com poucos pedidos ao mesmo tempo no total.

A GPU é uma só. Sem a cota, uma pessoa (ou um script com o token dela) ocupa o Ollama e trava o app para as
outras. Sem a fila, várias perguntas juntas disputam a GPU e todas ficam lentas, até passar do tempo limite
do túnel (125 s na Cloudflare). Com a fila, quem passa do limite espera alguns segundos e, se não houver vaga,
recebe 429 "ocupado" na hora, que a web já mostra como "tente de novo em instantes".

Os limites ficam na memória do processo: a API roda com um único worker.
"""

import asyncio
import re
import threading
import time

from app.core.config import settings
from app.core.limite_tentativas import LimiteTentativas

# Método e caminho da rota (sem o prefixo do proxy) de cada rota que chama um modelo
_ROTAS_LLM: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (metodo, re.compile(padrao)) for metodo, padrao in (
        ("POST", r"/assistente/perguntar"),
        ("POST", r"/fluxo/plano(/recalcular)?"),
        ("POST", r"/multimodal/(extrair|checkin-audio|transcrever)"),
        ("POST", r"/api/v1/mentor/turnos"),
        ("POST", r"/api/v1/planos/previas"),
        ("POST", r"/api/v1/planos/[^/]+/recalcular"),
        ("POST", r"/api/v1/materiais/extracoes"),
    )
)

POR_ESTUDANTE = LimiteTentativas(maximo=settings.llm_limite_por_hora, janela_s=60 * 60)


def rota_llm(metodo: str, caminho: str) -> bool:
    caminho = caminho.rstrip("/") or "/"
    return any(metodo == m and padrao.fullmatch(caminho) for m, padrao in _ROTAS_LLM)


def espera_da_cota(estudante_id: str) -> float:
    """Conta a requisição na cota do estudante. Devolve 0 se coube, ou os segundos até liberar."""
    POR_ESTUDANTE.maximo = settings.llm_limite_por_hora
    if POR_ESTUDANTE.maximo == 0:
        return 0.0
    espera = POR_ESTUDANTE.espera(estudante_id)
    if not espera:
        POR_ESTUDANTE.registrar(estudante_id)
    return espera


class Fila:
    """Semáforo com teto total e teto por estudante. Não depende do event loop: os testes criam um por cliente."""

    def __init__(self, relogio=time.monotonic):
        self._em_uso = 0
        self._por_estudante: dict[str, int] = {}
        self._trava = threading.Lock()
        self._relogio = relogio

    @property
    def em_uso(self) -> int:
        return self._em_uso

    def do_estudante(self, estudante_id: str) -> int:
        return self._por_estudante.get(estudante_id, 0)

    def _tentar(self, estudante_id: str) -> bool:
        with self._trava:
            # O teto por estudante também é conferido aqui, junto com a reserva: dois pedidos dele chegando ao
            # mesmo tempo passam juntos por `estudante_no_teto`, mas só um deles leva a última vaga
            if (self._em_uso >= settings.llm_concorrencia
                    or self._por_estudante.get(estudante_id, 0) >= settings.llm_concorrencia_por_estudante):
                return False
            self._em_uso += 1
            self._por_estudante[estudante_id] = self._por_estudante.get(estudante_id, 0) + 1
            return True

    def estudante_no_teto(self, estudante_id: str) -> bool:
        """O estudante já tem o máximo de pedidos em andamento: responde na hora, sem ocupar a fila."""
        with self._trava:
            return self._por_estudante.get(estudante_id, 0) >= settings.llm_concorrencia_por_estudante

    async def entrar(self, estudante_id: str, espera_s: float | None = None) -> bool:
        prazo = self._relogio() + (settings.llm_fila_espera_s if espera_s is None else espera_s)
        while not self._tentar(estudante_id):
            if self._relogio() >= prazo:
                return False
            await asyncio.sleep(0.2)
        return True

    def sair(self, estudante_id: str) -> None:
        with self._trava:
            self._em_uso = max(self._em_uso - 1, 0)
            restantes = self._por_estudante.get(estudante_id, 0) - 1
            if restantes > 0:
                self._por_estudante[estudante_id] = restantes
            else:
                self._por_estudante.pop(estudante_id, None)

    def zerar(self) -> None:
        with self._trava:
            self._em_uso = 0
            self._por_estudante.clear()


FILA = Fila()


def zerar() -> None:
    POR_ESTUDANTE.zerar()
    FILA.zerar()
