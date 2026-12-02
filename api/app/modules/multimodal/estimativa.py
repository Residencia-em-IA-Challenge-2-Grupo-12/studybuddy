"""Estimativa determinística de carga cognitiva, horas e dificuldade pela natureza do tópico ([6.2]).

Quando a ementa ou o cronograma não informam explicitamente carga, horas estimadas ou dificuldade,
aplica heurísticas transparentes baseadas na natureza da disciplina/tópico e marca os campos
como estimativa (para aviso ao estudante e `requer_confirmacao=True`).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from app.modules.agentes.contratos import CargaCognitiva

_PALAVRAS_BAIXA_CARGA = (
    "leitura",
    "resumo",
    "flashcard",
    "etica",
    "debate",
    "revisao leve",
    "fichamento",
    "resenha",
    "documentario",
    "apresentacao",
    "metodologia",
    "sociologia",
    "filosofia",
)

_PALAVRAS_ALTA_CARGA = (
    "calculo",
    "fisica",
    "algebra",
    "probabilidade",
    "estatistica",
    "algoritmo",
    "estrutura de dados",
    "programacao",
    "banco de dados",
    "sql",
    "compilador",
    "sistema operacional",
    "sistemas operacionais",
    "redes",
    "arquitetura",
    "engenharia",
    "quimica",
    "integral",
    "derivada",
    "dinamica",
    "api",
    "projeto",
    "prova",
    "laboratorio",
    "numerico",
    "inteligencia artificial",
)


@dataclass(frozen=True)
class EstimativaTopico:
    carga: CargaCognitiva
    horas_estimadas: float
    dificuldade: int
    campos_estimados: tuple[str, ...]


def _norm(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.split())


def estimar_carga(disciplina: str, titulo: str) -> CargaCognitiva:
    combinado = _norm(f"{disciplina} {titulo}")
    tem_baixa = any(p in combinado for p in _PALAVRAS_BAIXA_CARGA)
    tem_alta = any(p in combinado for p in _PALAVRAS_ALTA_CARGA)
    if tem_baixa and not tem_alta:
        return "baixa"
    if tem_alta:
        return "alta"
    return "baixa"


def estimar_horas_e_dificuldade(disciplina: str, titulo: str, carga: CargaCognitiva) -> tuple[float, int]:
    combinado = _norm(f"{disciplina} {titulo}")
    if carga == "baixa":
        if "seminario" in combinado or "apresentacao" in combinado:
            return 2.0, 2
        return 1.5, 2

    if any(k in combinado for k in ("prova final", "substitutiva", "p1", "p2", "p3", "prova")):
        return 5.0, 4
    if any(k in combinado for k in ("projeto", "trabalho", "api", "laboratorio")):
        return 4.0, 4
    if any(k in combinado for k in ("seminario", "lista", "exercicio")):
        return 3.0, 3
    return 3.5, 3


def estimar_topico(
    disciplina: str,
    titulo: str,
    *,
    carga_informada: CargaCognitiva | None = None,
    horas_informadas: float | None = None,
    dificuldade_informada: int | None = None,
) -> EstimativaTopico:
    """Completa carga, horas e dificuldade ausentes e lista explicitamente o que foi estimado."""
    estimados: list[str] = []

    if carga_informada is not None:
        carga = carga_informada
    else:
        carga = estimar_carga(disciplina, titulo)
        estimados.append("carga")

    horas_est, dif_est = estimar_horas_e_dificuldade(disciplina, titulo, carga)

    if horas_informadas is not None and horas_informadas > 0:
        horas = float(horas_informadas)
    else:
        horas = horas_est
        estimados.append("horas_estimadas")

    if dificuldade_informada is not None and 1 <= dificuldade_informada <= 5:
        dificuldade = int(dificuldade_informada)
    else:
        dificuldade = dif_est
        estimados.append("dificuldade")

    return EstimativaTopico(
        carga=carga,
        horas_estimadas=horas,
        dificuldade=dificuldade,
        campos_estimados=tuple(estimados),
    )
