"""Acervo de materiais do estudante e base científica curada no pgvector ([2.3] Issue #14).

Responsabilidades:
  1. Metadados de cada evidência (`bloco_tematico`, `carga_recomendada`, `tecnica_principal`, `autor_ano`)
     derivados dos metadados que a camada ouro grava no índice (`tema`, `autores`, `ano`), via
     `python -m ingestao publicar` ([7.1]). A base legada de 20 resumos foi aposentada e está em
     `pesquisa/dados/base_legada/`.
  2. Recuperação semântica na base científica no pgvector com filtro por metadados e validação pelo
     porteiro de distância L2 (`app/core/busca_cientifica.py`, implementada em `app/modules/rag/repository.py`).
  3. Classificação e normalização de materiais acadêmicos do estudante (`Material`), inferindo
     `carga` cognitiva (`"alta"` vs. `"baixa"`) e consultas científicas associadas.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from langchain_core.documents import Document

from app.core.config import settings
from app.modules.agentes.contratos import CargaCognitiva, Contrato, Material
from app.core import busca_cientifica as rag_repo
from app.modules.rag.fontes import nome_fonte

logger = logging.getLogger("studybuddy.research.acervo")

BlocoTematico = Literal[
    "retencao_neurociencia",
    "foco_produtividade",
    "comportamento_procrastinacao",
    "planejamento_editais",
]


_TERMOS_ALTA_CARGA = (
    "calculo", "cálculo", "algebra", "álgebra", "fisica", "física", "quimica", "química",
    "programacao", "programação", "algoritmo", "estrutura de dados", "machine learning",
    "estatistica", "estatística", "exercicios", "exercícios", "lista", "resolucao", "resolução",
    "projeto", "codigo", "código", "matematica", "matemática", "derivada", "integral", "recursao", "recursão",
)

_TERMOS_BAIXA_CARGA = (
    "flashcard", "leitura", "resumo", "revisao", "revisão", "vocabulario", "vocabulário",
    "historia", "história", "ingles", "inglês", "mapa mental", "fichamento", "videoaula",
)


class EvidenciaRecuperada(Contrato):
    """Um trecho recuperado do pgvector com metadados enriquecidos e distância L2."""

    source: str
    chunk_id: int | str
    score_l2: float
    texto: str
    bloco_tematico: str = "geral"
    carga_recomendada: str = "ambas"
    tecnica_principal: str = ""
    autor_ano: str = ""


# Tema da ingestão (ingestao/consultas.yaml) -> bloco temático e técnica que o Research usa
TEMA_PARA_BLOCO: dict[str, tuple[BlocoTematico, str]] = {
    "sono": ("retencao_neurociencia", "Higiene do sono"),
    "repeticao_espacada": ("retencao_neurociencia", "Repetição espaçada e prática de recuperação"),
    "pausas": ("foco_produtividade", "Pausas e blocos de foco"),
    "esgotamento": ("foco_produtividade", "Produtividade sustentável"),
    "humor": ("foco_produtividade", "Regulação emocional"),
    "procrastinacao": ("comportamento_procrastinacao", "Autorregulação contra a procrastinação"),
    "planejamento": ("planejamento_editais", "Planejamento e gestão do tempo"),
    "trabalho_estudo": ("planejamento_editais", "Conciliar trabalho e estudo"),
}


def _autor_ano(autores: str, ano) -> str:
    """"Ana Souza; Bruno Lima" e 2021 -> "Souza et al. (2021)"."""
    nomes = [a.strip() for a in str(autores or "").split(";") if a.strip()]
    sobrenome = nomes[0].split()[-1] if nomes else ""
    autor = f"{sobrenome} et al." if len(nomes) > 1 else sobrenome
    ano_txt = str(ano) if ano else ""
    if autor and ano_txt:
        return f"{autor} ({ano_txt})"
    return autor or ano_txt


def metadados_do_artigo(metadata: dict) -> dict[str, str]:
    """Metadados do Research a partir dos metadados do chunk no índice (os que a ouro grava)."""
    bloco, tecnica = TEMA_PARA_BLOCO.get(str(metadata.get("tema") or ""), ("geral", "Estudo estruturado"))
    return {
        "bloco_tematico": bloco,
        "carga_recomendada": "ambas",
        "tecnica_principal": tecnica,
        "autor_ano": _autor_ano(metadata.get("autores", ""), metadata.get("ano")),
    }


def inferir_carga_cognitiva(
    disciplina: str,
    titulo: str,
    dificuldade: int = 3,
) -> CargaCognitiva:
    """Classifica deterministicamente a carga cognitiva (`alta` ou `baixa`) de um material."""
    texto = f"{disciplina} {titulo}".lower()
    pontos_alta = sum(1 for termo in _TERMOS_ALTA_CARGA if termo in texto)
    pontos_baixa = sum(1 for termo in _TERMOS_BAIXA_CARGA if termo in texto)

    if pontos_alta > pontos_baixa:
        return "alta"
    if pontos_baixa > pontos_alta:
        return "baixa"
    return "alta" if dificuldade >= 3 else "baixa"


def criar_material(
    *,
    id: str,
    disciplina: str,
    titulo: str,
    horas_estimadas: float,
    dificuldade: int = 3,
    carga: CargaCognitiva | None = None,
    prazo: date | str | None = None,
) -> Material:
    """Cria e valida um objeto `Material` do contrato, inferindo a carga cognitiva se omitida."""
    carga_final = carga or inferir_carga_cognitiva(disciplina, titulo, dificuldade)
    if isinstance(prazo, str):
        prazo_final = date.fromisoformat(prazo) if prazo.strip() else None
    else:
        prazo_final = prazo
    return Material(
        id=id.strip(),
        disciplina=disciplina.strip(),
        titulo=titulo.strip(),
        carga=carga_final,
        horas_estimadas=horas_estimadas,
        dificuldade=dificuldade,
        prazo=prazo_final,
    )


def buscar_evidencias(
    consulta: str,
    *,
    k: int = 5,
    carga_filtro: CargaCognitiva | None = None,
    bloco_tematico: BlocoTematico | None = None,
    apenas_conteudo: bool = False,
    aplicar_porteiro: bool = True,
    buscador: Callable[[str, int], list[tuple[Document, float]]] | None = None,
) -> list[EvidenciaRecuperada]:
    """Recupera evidências científicas do pgvector com enriquecimento de metadados e filtragem opcional.

    Respeita o porteiro de distância L2 de `app/core/busca_cientifica.py` quando `aplicar_porteiro=True`.
    Aceita um `buscador` injetável para testes unitários sem depender de servidor Ollama/Postgres ativo.
    """
    fn_busca = buscador or (lambda q, top_k: rag_repo.buscar(q, k=top_k))
    # Busca uma janela um pouco maior quando há filtros pós-busca para manter até k resultados
    k_busca = k * 2 if (carga_filtro or bloco_tematico or apenas_conteudo) else k
    brutos = fn_busca(consulta, k_busca)

    if aplicar_porteiro and brutos:
        d1 = float(brutos[0][1])
        if rag_repo.barrada(d1):
            return []

    evidencias: list[EvidenciaRecuperada] = []
    for doc, score in brutos:
        dist = float(score)
        if aplicar_porteiro and rag_repo.barrada(dist):
            continue

        source_raw = str(doc.metadata.get("source", "desconhecida"))
        arquivo = nome_fonte(source_raw)
        meta_cat = metadados_do_artigo(doc.metadata)

        bloco_doc = str(doc.metadata.get("bloco_tematico") or meta_cat["bloco_tematico"])
        carga_doc = str(doc.metadata.get("carga_recomendada") or meta_cat["carga_recomendada"])
        tecnica_doc = str(doc.metadata.get("tecnica_principal") or meta_cat["tecnica_principal"])
        autor_doc = str(doc.metadata.get("autor_ano") or meta_cat["autor_ano"])

        texto = doc.page_content.strip()
        eh_cabecalho = texto.startswith("TÍTULO:") and len(texto) <= 235

        if apenas_conteudo and eh_cabecalho:
            continue
        if bloco_tematico and bloco_doc != bloco_tematico:
            continue
        if carga_filtro and carga_doc not in (carga_filtro, "ambas"):
            continue

        evidencias.append(
            EvidenciaRecuperada(
                source=arquivo,
                chunk_id=doc.metadata.get("chunk_id", "N/A"),
                score_l2=round(dist, 4),
                texto=texto,
                bloco_tematico=bloco_doc,
                carga_recomendada=carga_doc,
                tecnica_principal=tecnica_doc,
                autor_ano=autor_doc,
            )
        )
        if len(evidencias) >= k:
            break

    return evidencias
