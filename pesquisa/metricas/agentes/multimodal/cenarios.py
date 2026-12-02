"""Carregador dos conjuntos de avaliação versionados do módulo multimodal ([6.7]).

Não importa nenhum outro agente (`Analysis`, `Validation`, `Communication`, `Research` ou `Maestro`).
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PASTA_ATUAL = Path(__file__).resolve().parent
REPO_ROOT = PASTA_ATUAL.parents[3]
API_DIR = REPO_ROOT / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.modules.agentes.contratos import ResultadoExtracao  # noqa: E402

DATASET_DIR = PASTA_ATUAL / "dataset"
ARQUIVO_CASOS_EXTRACAO = DATASET_DIR / "casos_extracao.json"
ARQUIVO_CASOS_PERGUNTAS = DATASET_DIR / "casos_perguntas_material.json"


@dataclass(frozen=True)
class CasoExtracao:
    id: str
    grupo: str  # pdf_limpo | pdf_escaneado | imagem_nitida | imagem_degradada | ilegivel
    tipo: str  # pdf | imagem
    arquivo: Path
    referencia_data: date
    degradacao: str
    par_limpo_id: str | None
    texto_fonte: dict[int, str]
    esperado: ResultadoExtracao


@dataclass(frozen=True)
class CasoPerguntaMaterial:
    id: str
    caso_extracao_id: str
    pergunta: str
    fora_do_material: bool
    arquivo_esperado: str | None
    pagina_esperada: int | None
    pontos_chave: tuple[str, ...]


def carregar_casos_extracao(caminho: Path = ARQUIVO_CASOS_EXTRACAO) -> list[CasoExtracao]:
    bruto = json.loads(caminho.read_text(encoding="utf-8"))
    casos: list[CasoExtracao] = []
    for item in bruto:
        arq = REPO_ROOT / item["arquivo"]
        texto_fonte = {int(k): str(v) for k, v in item["texto_fonte"].items()}
        casos.append(
            CasoExtracao(
                id=item["id"],
                grupo=item["grupo"],
                tipo=item["tipo"],
                arquivo=arq,
                referencia_data=date.fromisoformat(item["referencia_data"]),
                degradacao=item["degradacao"],
                par_limpo_id=item.get("par_limpo_id"),
                texto_fonte=texto_fonte,
                esperado=ResultadoExtracao.model_validate(item["esperado"]),
            )
        )
    return casos


def carregar_casos_perguntas(caminho: Path = ARQUIVO_CASOS_PERGUNTAS) -> list[CasoPerguntaMaterial]:
    bruto = json.loads(caminho.read_text(encoding="utf-8"))
    return [
        CasoPerguntaMaterial(
            id=item["id"],
            caso_extracao_id=item["caso_extracao_id"],
            pergunta=item["pergunta"],
            fora_do_material=bool(item["fora_do_material"]),
            arquivo_esperado=item.get("arquivo_esperado"),
            pagina_esperada=item.get("pagina_esperada"),
            pontos_chave=tuple(item.get("pontos_chave", [])),
        )
        for item in bruto
    ]
