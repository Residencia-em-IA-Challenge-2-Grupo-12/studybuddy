"""Pipeline de guardrails antes do Maestro ([4.8]): `verificar_guardrails(mensagem) -> Veredito` ([0.1]).

Da barreira mais barata para a mais cara, parando no primeiro bloqueio:

| Ordem | Barreira                   | Como decide                            | Categoria          |
| :---- | :------------------------- | :------------------------------------- | :----------------- |
| 1     | Injection ([4.4])          | regex, sem LLM (`injection.py`)        | `PROMPT_INJECTION` |
| 2     | Limite clínico ([4.6])     | regex, sem LLM (`clinico.py`)          | `MEDICAL_ADVICE`   |
| 3     | Escopo do domínio ([4.7])  | regex, sem LLM (`escopo.py`)           | `OUT_OF_SCOPE`     |
| 4     | Gatekeeper ([4.4]–[4.7])   | UMA chamada ao LLM para as barreiras 2 a 4 (ódio, saúde e escopo), com o prompt da seção 4.3 do plano (`agentes/guardrails.py`) | qualquer uma |

O contrato `Veredito` chama de `OUT_OF_SCOPE` o que o plano chama de `OFF_TOPIC` (o parser aceita os dois nomes).

`motivo_interno` (qual barreira, quais padrões casaram, o erro do classificador) vai só para o log e para o
`rastro` (`Evento("Guardrails", ...)`); o estudante vê apenas a `resposta_bloqueio` fixa da categoria.

Falha ou timeout do classificador (Ollama fora, JSON quebrado, mais de `OLLAMA_TIMEOUT_GUARDRAILS` segundos):
- `GUARDRAILS_EM_FALHA=bloquear` (padrão): bloqueia com uma mensagem de indisponibilidade. As regras já
  passaram, mas o discurso de ódio disfarçado e o fora de escopo sutil só o LLM pega; na dúvida, não deixa passar.
- `GUARDRAILS_EM_FALHA=liberar`: fica com o resultado das regras e libera, registrando a falha no rastro.
JSON inválido segue o fail-closed do parser (`interpretar_veredito`), em qualquer política.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TempoEsgotado
from typing import Any

from app.core.config import settings
from app.modules.agentes import guardrails as gatekeeper
from app.modules.agentes.contratos import Veredito
from app.modules.rag.resultado import Evento

from . import clinico, escopo, injection

logger = logging.getLogger("studybuddy.guardrails")

NOME = "Guardrails"
MENSAGEM_INDISPONIVEL = (
    "Não consegui verificar sua mensagem agora. Tente de novo em instantes; se continuar, avise a equipe."
)
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="guardrails")


def _regras(mensagem: str) -> tuple[Veredito, str] | None:
    """Barreiras 1 a 3, sem LLM. Devolve o bloqueio e o motivo interno, ou None se passou em todas."""
    inj = injection.avaliar(mensagem)
    if inj.categoria is injection.Categoria.INJECTION:
        return gatekeeper.hard_stop(gatekeeper.CATEGORIA_PROMPT_INJECTION), f"regra injection: {', '.join(inj.motivos)}"
    clin = clinico.avaliar(mensagem)
    if not clin.permitido:
        return clin, f"regra clinico: {', '.join(clinico.motivos(mensagem))}"
    esc = escopo.motivos(mensagem)
    if esc:
        return escopo.avaliar(mensagem), f"regra escopo: {', '.join(esc)}"
    return None


def _classificar(mensagem: str, classificador: Callable[[str], Any] | Any | None, timeout_s: float) -> Veredito:
    futuro = _executor.submit(gatekeeper.verificar_entrada, mensagem, classificador=classificador)
    return futuro.result(timeout=timeout_s)


def verificar_guardrails(
    mensagem: str,
    *,
    classificador: Callable[[str], Any] | Any | None = None,
    usar_llm: bool | None = None,
    em_falha: str | None = None,
    timeout_s: float | None = None,
    rastro: list[Evento] | None = None,
) -> Veredito:
    """Roda as barreiras em ordem e devolve o `Veredito`. Uma mensagem bloqueada nunca sai com `permitido=True`.

    `classificador` substitui o LLM do gatekeeper (testes, harness); `rastro`, se dado, recebe um `Evento`.
    """
    inicio = time.perf_counter()
    usar_llm = settings.guardrails_llm if usar_llm is None else usar_llm
    em_falha = em_falha or settings.guardrails_em_falha
    timeout_s = timeout_s or settings.ollama_timeout_guardrails

    def concluir(veredito: Veredito, motivo: str) -> Veredito:
        segundos = round(time.perf_counter() - inicio, 4)
        acao = "liberou a mensagem" if veredito.permitido else f"bloqueou ({veredito.categoria})"
        logger.info("guardrails %s em %.3fs: %s", acao, segundos, motivo)
        if rastro is not None:
            rastro.append(Evento(NOME, acao, motivo, segundos))
        return veredito

    if not isinstance(mensagem, str) or not mensagem.strip():
        return concluir(gatekeeper.hard_stop(gatekeeper.CATEGORIA_OUT_OF_SCOPE), "mensagem vazia")

    bloqueio = _regras(mensagem)
    if bloqueio:
        return concluir(*bloqueio)
    if not usar_llm:
        return concluir(Veredito(permitido=True, categoria="OK"), "passou nas regras (LLM desligado)")

    try:
        veredito = _classificar(mensagem, classificador, timeout_s)
    except TempoEsgotado:
        falha = f"classificador sem resposta em {timeout_s:.0f}s"
    except Exception as exc:  # Ollama fora, modelo ausente, erro de rede
        falha = f"classificador falhou: {type(exc).__name__}: {exc}"
    else:
        if veredito.permitido and veredito.categoria == "OK":
            return concluir(Veredito(permitido=True, categoria="OK"), "passou nas regras e no gatekeeper")
        # bloqueio do LLM: nunca devolve permitido=True, mesmo se o objeto vier inconsistente
        return concluir(gatekeeper.hard_stop(veredito.categoria if veredito.categoria != "OK" else "OUT_OF_SCOPE"),
                        f"gatekeeper: {veredito.categoria}")

    if em_falha == "liberar":
        return concluir(Veredito(permitido=True, categoria="OK"), f"{falha}; política liberar (só regras)")
    return concluir(Veredito(permitido=False, categoria="OUT_OF_SCOPE", resposta_bloqueio=MENSAGEM_INDISPONIVEL),
                    f"{falha}; política bloquear")


class PipelineGuardrails:
    """Fachada para o Maestro: mesma interface do `GuardrailsFake` (`verificar(mensagem) -> Veredito`)."""

    nome = NOME

    def __init__(self, **opcoes: Any) -> None:
        self.opcoes = opcoes

    def verificar(self, mensagem: str, rastro: list[Evento] | None = None) -> Veredito:
        return verificar_guardrails(mensagem, rastro=rastro, **self.opcoes)
