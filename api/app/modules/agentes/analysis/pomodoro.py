"""[3.2] Pomodoro adaptativo: tamanho do bloco e da pausa pelo índice de capacidade do check-in.

| Índice de capacidade               | Estado        | Foco | Pausa |
| :--------------------------------- | :------------ | ---: | ----: |
| >= ANALYSIS_INDICE_ALTO (0,7)      | energia alta  | 50   | 10    |
| entre os dois limiares             | normal        | 25   | 5     |
| <  ANALYSIS_INDICE_BAIXO (0,4)     | fadiga        | 25   | 10    |
| rota reducao_danos (Maestro)       | dia leve      | 25   | ANALYSIS_REDUCAO_PAUSA_MIN (15) |

Com energia alta, blocos longos aproveitam o foco profundo; no normal fica o ciclo clássico 25/5 da técnica
Pomodoro (Ismail et al., 2022, artigo_400535161ee2 da camada ouro); com fadiga o foco continua curto e a pausa
cresce, porque o cansaço reduz a atenção sustentada (tema `pausas` e `sono` da base).
Os limiares ficam em config.py e podem ser trocados por variável de ambiente.
"""

from dataclasses import dataclass

from app.core.config import settings
from app.modules.agentes.contratos import CheckIn
from app.modules.agentes.limiares import LimiaresEfetivos, estado_checkin


@dataclass(frozen=True)
class Ritmo:
    estado: str
    foco_min: int
    pausa_min: int


def ritmo(indice_capacidade: float, *, reducao_danos: bool = False) -> Ritmo:
    if reducao_danos:
        return Ritmo("reducao_danos", 25, settings.analysis_reducao_pausa_min)
    if indice_capacidade >= settings.analysis_indice_alto:
        return Ritmo("energia_alta", 50, 10)
    if indice_capacidade < settings.analysis_indice_baixo:
        return Ritmo("fadiga", 25, 10)
    return Ritmo("normal", 25, 5)


def ritmo_por_checkin(
    checkin: CheckIn, *, humor: int | None = None, fadiga: int | None = None,
    limiares: LimiaresEfetivos | None = None, reducao_danos: bool = False,
) -> Ritmo:
    """Sugere uma cadência pelos sinais do check-in."""
    if reducao_danos:
        return Ritmo("reducao_danos", 25, settings.analysis_reducao_pausa_min)
    estado = estado_checkin(checkin, humor=humor, fadiga=fadiga, limiares=limiares)
    if estado == "energia_alta":
        return Ritmo(estado, 50, 10)
    if estado in ("fadiga", "descanso"):
        return Ritmo("fadiga", 25, 10)
    return Ritmo("normal", 25, 5)
