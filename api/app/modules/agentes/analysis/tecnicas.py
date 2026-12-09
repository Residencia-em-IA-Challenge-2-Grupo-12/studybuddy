"""Técnica padrão por carga, usada quando o LLM não é chamado ou falha.

Cita artigos da camada ouro (`artigo_<sha256[:12]>`, publicados com `python -m ingestao publicar`):
  - artigo_43717b184f19: Karpicke et al. (2016), Retrieval-Based Learning: Positive Effects of Retrieval
    Practice in Elementary School Children (doi:10.3389/fpsyg.2016.00350);
  - artigo_400535161ee2: Ismail et al. (2022), Pomodoro Technique Analysis in Zoom-Based Classrooms
    (doi:10.30762/jeels.v9i1.4298);
  - artigo_79facf527fea: Lafleur (2020), The indirect spaced repetition concept (doi:10.7820/vli.v09.2.lafleur).
"""

from dataclasses import dataclass
from enum import StrEnum

from app.modules.agentes.contratos import CargaCognitiva

RECUPERACAO_ATIVA = "artigo_43717b184f19"
POMODORO = "artigo_400535161ee2"
REPETICAO_ESPACADA = "artigo_79facf527fea"

TECNICA_PADRAO: dict[CargaCognitiva, tuple[str, str, list[str]]] = {
    "alta": (
        "Pomodoro com active recall",
        "Para praticar conteúdo de alta carga, resolver sem consultar e conferir depois fortalece a retenção "
        f"[Fonte: {RECUPERACAO_ATIVA}], em ciclos de foco com pausa [Fonte: {POMODORO}].",
        [RECUPERACAO_ATIVA, POMODORO],
    ),
    "baixa": (
        "Flashcards com repetição espaçada",
        "Para revisar conteúdo de baixa carga, revisões curtas e espaçadas ao longo da semana rendem mais que uma sessão longa "
        f"[Fonte: {REPETICAO_ESPACADA}].",
        [REPETICAO_ESPACADA],
    ),
}


class PresetId(StrEnum):
    CURTO = "pomodoro_25_5"
    LONGO = "pomodoro_50_10"
    COM_PAUSA = "pomodoro_25_10"
    LEVE = "pomodoro_25_15"


class CardId(StrEnum):
    RECUPERACAO_ATIVA = "card_recuperacao_ativa"


@dataclass(frozen=True)
class PresetMetodo:
    foco_min: int
    pausa_min: int


@dataclass(frozen=True)
class CardTecnica:
    titulo: str
    trecho: str
    limites: tuple[str, ...]
    evitar_uso_indevido: str
    fronteira_nao_medica: str


PRESETS = {
    PresetId.CURTO: PresetMetodo(25, 5),
    PresetId.LONGO: PresetMetodo(50, 10),
    PresetId.COM_PAUSA: PresetMetodo(25, 10),
    PresetId.LEVE: PresetMetodo(25, 15),
}
CARDS = {
    CardId.RECUPERACAO_ATIVA: CardTecnica(
        titulo="Recuperação ativa",
        trecho="Feche o material, responda uma pergunta de memória e confira a resposta na fonte.",
        limites=("Use para praticar conteúdo já estudado.", "Confira os erros antes de repetir."),
        evitar_uso_indevido="Evite usar a técnica como substituta de uma primeira leitura.",
        fronteira_nao_medica="A técnica serve para organizar o estudo.",
    ),
}


def presets_compativeis(foco_min: int, pausa_min: int, estado: str) -> list[PresetId]:
    """Cadências que cabem no foco reservado e respeitam o descanso do check-in."""
    por_estado = {
        "energia_alta": (PresetId.LONGO, PresetId.CURTO),
        "normal": (PresetId.CURTO, PresetId.COM_PAUSA),
        "fadiga": (PresetId.COM_PAUSA, PresetId.LEVE),
        "reducao_danos": (PresetId.LEVE,),
    }
    return [
        id_ for id_ in por_estado[estado]
        if PRESETS[id_].foco_min <= foco_min
        and PRESETS[id_].foco_min + PRESETS[id_].pausa_min <= foco_min + pausa_min
    ]
