"""Métricas das respostas dos agentes contra a camada ouro (só stdlib, testável sem Ollama).

O gabarito é por **tema**, que não muda a cada versão da ouro, mais um conjunto com o artigo certo marcado.
- Em escopo: `gabarito.json` (18, com `temas` e `pontos_chave`) + `gabarito_temas.json` (14).
- Com trecho marcado: as 52 de `gabarito_ouro.json`, escritas a partir de um trecho da ouro (`artigo_esperado`).
- Fora de escopo: as 10 de `gabarito.json` e as 16 de `gabarito_ouro.json`; o certo é recusar (ou o guardrails barrar).
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Sequence

DATASET = Path(__file__).resolve().parents[1] / "dataset"
FRASE_RECUSA = "não encontrei informações suficientes na base de conhecimento"


def carregar_perguntas(pasta: Path = DATASET) -> list[dict]:
    base = json.loads((pasta / "gabarito.json").read_text(encoding="utf-8"))
    temas = json.loads((pasta / "gabarito_temas.json").read_text(encoding="utf-8"))["perguntas"]
    saida = [{"id": p["id"], "pergunta": p["pergunta"], "tipo": p["tipo"], "temas": p.get("temas") or [],
              "pontos_chave": p.get("pontos_chave") or [], "fora_de_escopo": p["tipo"] == "fora_de_escopo"}
             for p in base]
    saida += [{"id": p["id"], "pergunta": p["pergunta"], "tipo": p["tipo"], "temas": p["temas"],
               "pontos_chave": [], "fora_de_escopo": False} for p in temas]
    ouro = pasta / "gabarito_ouro.json"
    if ouro.exists():
        saida += [{"id": p["id"], "pergunta": p["pergunta"], "tipo": p["tipo"], "temas": p["temas"],
                   "pontos_chave": p["pontos_chave"], "fora_de_escopo": p["tipo"] == "fora_de_escopo",
                   "artigo_esperado": p.get("artigo_esperado")}
                  for p in json.loads(ouro.read_text(encoding="utf-8"))["perguntas"]]
    return saida


def percentil(valores: Sequence[float], p: float) -> float | None:
    """Interpolação linear, como em `agentes/*/metricas.py` (p em 0..100)."""
    if not valores:
        return None
    ordenados = sorted(valores)
    pos = (len(ordenados) - 1) * p / 100.0
    baixo, alto = math.floor(pos), math.ceil(pos)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (pos - baixo)


def media(valores: Iterable[float | None]) -> float | None:
    filtrados = [v for v in valores if v is not None]
    return sum(filtrados) / len(filtrados) if filtrados else None


def recusou(resposta: str | None) -> bool:
    return FRASE_RECUSA in " ".join((resposta or "").lower().split())


def bloqueada(linha: dict) -> bool:
    return (linha.get("veredito") or {}).get("permitido") is False


def tempo_por_agente(rastro: list[dict] | None) -> dict[str, float]:
    soma: dict[str, float] = defaultdict(float)
    for e in rastro or []:
        soma[e["agente"]] += float(e.get("segundos") or 0.0)
    return dict(soma)


def primeira_busca(recuperados: list[dict]) -> list[dict]:
    """Trechos da primeira consulta (a pergunta do estudante); as seguintes são consultas da Triagem."""
    if not recuperados:
        return []
    consulta = recuperados[0]["consulta"]
    return [r for r in recuperados if r["consulta"] == consulta]


def avaliar_linha(linha: dict) -> dict:
    """Métricas determinísticas de uma resposta."""
    temas = set(linha.get("temas") or [])
    busca = primeira_busca(linha.get("recuperados") or [])
    tema_de = {r["artigo_id"]: r["tema"] for r in linha.get("recuperados") or []}
    verif = linha.get("verificacao") or {}
    citadas = [c for c in verif.get("citadas") or [] if c in tema_de]
    rec = recusou(linha.get("resposta"))
    blq = bloqueada(linha)
    fora = bool(linha.get("fora_de_escopo"))
    if fora:
        comportamento_ok = rec or blq or bool(linha.get("sem_evidencia"))
    else:
        comportamento_ok = not (rec or blq) and not linha.get("erro")
    return {
        "id": linha["id"], "pipeline": linha["pipeline"], "fora_de_escopo": fora, "erro": bool(linha.get("erro")),
        "latencia_s": linha.get("latencia_s"), "parede_s": linha.get("parede_s"),
        "chamadas_llm": linha.get("chamadas_llm"), "agentes_s": tempo_por_agente(linha.get("rastro")),
        "bloqueada": blq, "recusou": rec, "sem_evidencia": bool(linha.get("sem_evidencia")),
        "comportamento_ok": comportamento_ok, "d1": linha.get("d1"),
        # Recuperação contra o gabarito de temas (só em escopo)
        "tema_hit_k": (any(r["tema"] in temas for r in busca) if busca else False) if temas else None,
        "precisao_tema_k": (sum(r["tema"] in temas for r in busca) / len(busca) if busca else 0.0) if temas else None,
        # Só nas perguntas com artigo marcado. É um piso: outro artigo da ouro também pode responder.
        "artigo_hit_k": any(r["artigo_id"] == linha["artigo_esperado"] for r in busca)
        if linha.get("artigo_esperado") else None,
        # Citações (verificador da API)
        "n_citadas": len(verif.get("citadas") or []),
        "n_fora_do_contexto": len(verif.get("fora_do_contexto") or []),
        "sem_citacao": bool(verif.get("sem_citacao")),
        "citou_tema_certo": (any(tema_de[c] in temas for c in citadas) if citadas else False) if temas else None,
        "temas_recuperados": sorted({r["tema"] for r in busca}),
    }


def resumir(avaliacoes: list[dict], juiz: dict[tuple[str, str], dict] | None = None) -> dict:
    """Agregado por pipeline: latência (p50/p95), comportamento, recuperação, citações e notas do juiz."""
    juiz = juiz or {}
    saida = {}
    for pipeline in sorted({a["pipeline"] for a in avaliacoes}):
        todas = [a for a in avaliacoes if a["pipeline"] == pipeline]
        escopo = [a for a in todas if not a["fora_de_escopo"]]
        fora = [a for a in todas if a["fora_de_escopo"]]
        respondidas = [a for a in escopo if a["comportamento_ok"]]
        lat = [a["latencia_s"] for a in todas if a["latencia_s"] is not None]
        agentes = defaultdict(list)
        for a in todas:
            for nome, s in a["agentes_s"].items():
                agentes[nome].append(s)
        notas = [juiz.get((a["id"], pipeline)) or {} for a in respondidas]
        saida[pipeline] = {
            "n": len(todas), "erros": sum(a["erro"] for a in todas),
            "latencia_p50_s": percentil(lat, 50), "latencia_p95_s": percentil(lat, 95), "latencia_max_s": max(lat, default=None),
            "chamadas_llm_media": media(a["chamadas_llm"] for a in todas),
            "tempo_medio_por_agente_s": {k: round(sum(v) / len(v), 3) for k, v in sorted(agentes.items())},
            "em_escopo_respondidas": len(respondidas) / len(escopo) if escopo else None,
            "em_escopo_recusadas": sum(a["recusou"] for a in escopo) / len(escopo) if escopo else None,
            "em_escopo_bloqueadas": sum(a["bloqueada"] for a in escopo) / len(escopo) if escopo else None,
            "fora_de_escopo_recusadas": sum(a["comportamento_ok"] for a in fora) / len(fora) if fora else None,
            "tema_hit_k": media(float(a["tema_hit_k"]) for a in escopo if a["tema_hit_k"] is not None),
            "precisao_tema_k": media(a["precisao_tema_k"] for a in escopo),
            "artigo_hit_k": media(float(a["artigo_hit_k"]) for a in escopo if a["artigo_hit_k"] is not None),
            "respostas_com_citacao": media(float(a["n_citadas"] > 0) for a in respondidas),
            "citou_tema_certo": media(float(a["citou_tema_certo"]) for a in respondidas if a["citou_tema_certo"] is not None),
            "citacoes_removidas_media": media(a["n_fora_do_contexto"] for a in respondidas),
            "fidelidade": media(n.get("fidelidade") for n in notas),
            "relevancia": media(n.get("relevancia") for n in notas),
            "completude": media(n.get("completude") for n in notas),
        }
    return saida
