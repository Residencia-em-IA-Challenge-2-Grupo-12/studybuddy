"""Núcleo RAG compartilhado pelos dois pipelines (clássico e multiagente).

Tudo aqui reproduz o notebook pesquisa/rag_pipeline_semana2.ipynb (T3 + porteiro): mesmo índice,
mesmo embedding, mesmo k, mesmo prompt e mesmo corte do porteiro. Assim, a única diferença entre
os pipelines é a orquestração.
"""

import json
from functools import lru_cache
from pathlib import Path


@lru_cache
def carregar_perfis() -> dict[str, dict]:
    return json.loads(Path(__file__).with_name("modelos.json").read_text(encoding="utf-8"))
