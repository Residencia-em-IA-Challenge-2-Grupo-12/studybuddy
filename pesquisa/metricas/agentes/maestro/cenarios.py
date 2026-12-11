"""Conjunto de avaliação do Maestro ([1.6]): carrega `cenarios.json` e põe `api/` no sys.path."""

import json
import sys
from datetime import date
from pathlib import Path

AQUI = Path(__file__).resolve().parent
API_DIR = AQUI.parents[3] / "api"
for pasta in (API_DIR, API_DIR / "tests"):  # `fakes` mora nos testes da API
    if str(pasta) not in sys.path:
        sys.path.insert(0, str(pasta))

ARQUIVO = AQUI / "cenarios.json"
SEMANA = date(2026, 11, 30)  # a semana das fixtures de contexto


def carregar() -> dict:
    return json.loads(ARQUIVO.read_text(encoding="utf-8"))
