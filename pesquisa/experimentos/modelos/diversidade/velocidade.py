"""Custo de trocar de modelo na GPU: carga, velocidade e sequências do assistente e do plano.

    OLLAMA_BASE_URL=http://localhost:11434 python -m experimentos.modelos.diversidade.velocidade

Não mede qualidade e não lê banco: os prompts são sintéticos, com tamanho parecido ao dos agentes, para isolar o
custo de carregar e descarregar modelos. Grava `velocidade.json` nesta pasta. Rode sem mais nada usando a GPU.
"""
from __future__ import annotations

import json
import os
import statistics
import time
import urllib.request
from pathlib import Path

URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
SAIDA = Path(__file__).with_name("velocidade.json")
MODELOS = ["qwen3:4b-q8_0", "qwen3.5:4b", "phi4-mini", "qwen3:8b", "llama3.1:8b", "gemma4:e4b", "gemma3:12b"]
EMBEDDING = "bge-m3"
TEXTO = ("O estudante trabalha em regime CLT e tem duas horas livres a noite. "
         "A repetição espaçada melhora a retenção. ") * 45
RODADAS = 3  # a primeira é descartada: só ela paga a carga inicial
CARGA_MIN_S = 1.0  # `load_duration` acima disto conta como carga de modelo

# (guardrails, triagem, escrita, analysis, communication)
CENARIOS = {
    "atual (3 LLMs)": ("qwen3:4b-q8_0", "qwen3:8b", "qwen3:8b", "llama3.1:8b", "qwen3:8b"),
    "dois: qwen3:4b-q8 + qwen3:8b": ("qwen3:4b-q8_0",) + ("qwen3:8b",) * 4,
    **{f"um: {m}": (m,) * 5 for m in ("qwen3:8b", "llama3.1:8b", "qwen3.5:4b", "gemma4:e4b")},
}


def _pedir(caminho: str, corpo: dict | None = None) -> dict:
    req = urllib.request.Request(URL + caminho, json.dumps(corpo).encode() if corpo else None,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=400) as r:
        return json.loads(r.read())


def descarregar() -> None:
    for m in _pedir("/api/ps")["models"]:
        if m["name"].startswith(EMBEDDING):
            _pedir("/api/embed", {"model": m["name"], "input": "", "keep_alive": 0})
        else:
            _pedir("/api/generate", {"model": m["name"], "keep_alive": 0})
    time.sleep(2)


_caso = 0


def chamar(modelo: str, tokens: int) -> dict:
    """Uma chamada. O prompt muda a cada caso para o cache de prefixo não mascarar o tempo."""
    global _caso
    _caso += 1
    inicio = time.perf_counter()
    if modelo == EMBEDDING:
        r = _pedir("/api/embed", {"model": modelo, "input": f"pergunta {_caso}"})
    else:
        corpo = {"model": modelo, "stream": False, "options": {"temperature": 0, "num_predict": tokens},
                 "messages": [{"role": "user", "content": f"Caso {_caso}. {TEXTO}\nEscreva um texto longo "
                                                          "explicando como organizar a semana."}]}
        if not modelo.startswith("llama"):
            corpo["think"] = False
        r = _pedir("/api/chat", corpo)
    return {"s": time.perf_counter() - inicio, "carga_s": r.get("load_duration", 0) / 1e9,
            "tok_s": r["eval_count"] / (r["eval_duration"] / 1e9) if r.get("eval_duration") else None}


def assistente(g, t, e, a, c) -> list[tuple[str, int]]:
    return [(g, 60), (g, 60), (EMBEDDING, 0), (t, 150), (EMBEDDING, 0), (e, 300)]


def plano(g, t, e, a, c) -> list[tuple[str, int]]:
    return [(g, 60), (g, 60)] + [(a, 150)] * 4 + [(c, 150)]


def main() -> None:
    saida: dict = {"isolado": {}, "sequencias": {}}
    for modelo in MODELOS:
        descarregar()
        fria, quente = chamar(modelo, 100), chamar(modelo, 100)
        ps = next(m for m in _pedir("/api/ps")["models"] if m["name"].startswith(modelo))
        saida["isolado"][modelo] = {"carga_s": fria["carga_s"], "quente_s": quente["s"], "tok_s": quente["tok_s"],
                                    "memoria_gb": ps["size"] / 1e9, "vram_gb": ps["size_vram"] / 1e9}
        print(modelo, saida["isolado"][modelo], flush=True)
    for nome, papeis in CENARIOS.items():
        descarregar()
        total, carga, cargas = {"assistente": [], "plano": []}, {"assistente": [], "plano": []}, 0
        for _ in range(RODADAS):
            for fluxo, sequencia in (("assistente", assistente(*papeis)), ("plano", plano(*papeis))):
                r = [chamar(m, n) for m, n in sequencia]
                total[fluxo].append(sum(x["s"] for x in r))
                carga[fluxo].append(sum(x["carga_s"] for x in r))
                cargas += sum(x["carga_s"] > CARGA_MIN_S for x in r)
        saida["sequencias"][nome] = {
            **{f"{f}_s": statistics.mean(v[1:]) for f, v in total.items()},
            **{f"{f}_carga_s": statistics.mean(v[1:]) for f, v in carga.items()}, "cargas": cargas}
        print(nome, saida["sequencias"][nome], flush=True)
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
