"""Técnica padrão por carga, usada quando o LLM não é chamado ou falha.

Cita artigos da camada ouro (`artigo_<sha256[:12]>`, publicados com `python -m ingestao publicar`):
  - artigo_43717b184f19: Karpicke et al. (2016), Retrieval-Based Learning: Positive Effects of Retrieval
    Practice in Elementary School Children (doi:10.3389/fpsyg.2016.00350);
  - artigo_400535161ee2: Ismail et al. (2022), Pomodoro Technique Analysis in Zoom-Based Classrooms
    (doi:10.30762/jeels.v9i1.4298);
  - artigo_79facf527fea: Lafleur (2020), The indirect spaced repetition concept (doi:10.7820/vli.v09.2.lafleur).
"""

from app.modules.agentes.contratos import CargaCognitiva

RECUPERACAO_ATIVA = "artigo_43717b184f19"
POMODORO = "artigo_400535161ee2"
REPETICAO_ESPACADA = "artigo_79facf527fea"

TECNICA_PADRAO: dict[CargaCognitiva, tuple[str, str, list[str]]] = {
    "alta": (
        "Pomodoro com active recall",
        "Alta carga no pico de energia: resolver sem consultar e conferir depois fortalece a retenção "
        f"[Fonte: {RECUPERACAO_ATIVA}], em ciclos de foco com pausa [Fonte: {POMODORO}].",
        [RECUPERACAO_ATIVA, POMODORO],
    ),
    "baixa": (
        "Flashcards com repetição espaçada",
        "Baixa carga no vale: revisões curtas e espaçadas ao longo da semana rendem mais que uma sessão longa "
        f"[Fonte: {REPETICAO_ESPACADA}].",
        [REPETICAO_ESPACADA],
    ),
}
