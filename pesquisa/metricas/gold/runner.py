"""Roda as perguntas do gabarito pelos pipelines do /assistente contra a camada ouro publicada no Postgres (pgvector).

Mede o sistema como a API responde: guardrails, porteiro, Triagem/Planejador (pipeline `agentes`) ou o RAG
clássico, e o verificador de citações. Grava uma linha JSON por (pergunta, pipeline) e retoma de onde parou.

Rodar a partir de `pesquisa/`, com a API no PYTHONPATH e a ouro publicada em `DATABASE_URL` (`python -m ingestao publicar`):

    PYTHONPATH=../api:. python -m metricas.gold.runner --nome v2
    PYTHONPATH=../api:. python -m metricas.gold.runner --nome v2 --pipelines agentes --limite 5

`DATABASE_URL` aponta para outro banco (ex.: uma publicação de teste).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from metricas.gold.metricas import carregar_perguntas

RELATORIOS = Path(__file__).resolve().parents[1] / "relatorios"


def _instrumentar_busca(capturados: list[dict]) -> None:
    """Registra cada trecho que a API recupera (consulta, distância, artigo e tema), sem mudar a busca."""
    from app.modules.rag import repository

    original = repository.buscar

    def buscar(consulta, k=None):
        pares = original(consulta, k=k)
        for d, dist in pares:
            m = d.metadata
            capturados.append({"consulta": consulta, "dist": round(float(dist), 4), "artigo_id": m.get("artigo_id"),
                               "tema": m.get("tema"), "titulo": m.get("titulo"), "texto": d.page_content})
        return pares

    repository.buscar = buscar


def rodar(destino: Path, pipelines: list[str], limite: int | None = None) -> None:
    from app.modules.assistente import service
    from app.modules.rag import repository

    capturados: list[dict] = []
    _instrumentar_busca(capturados)
    info = service.info().model_dump()
    print(f"índice: {repository.colecao_ativa()} ({info.get('versao_indice')}), tau={info.get('porteiro_tau')}, "
          f"llm={info.get('llm')}", flush=True)

    feitos = set()
    if destino.exists():
        feitos = {(l["id"], l["pipeline"]) for l in map(json.loads, destino.read_text().splitlines()) if l}
    perguntas = carregar_perguntas()[:limite] if limite else carregar_perguntas()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("a", encoding="utf-8") as f:
        for pipeline in pipelines:
            for p in perguntas:
                if (p["id"], pipeline) in feitos:
                    continue
                capturados.clear()
                inicio = time.perf_counter()
                erro, r = None, {}
                try:
                    r = service.responder(p["pergunta"], pipeline).model_dump()
                except Exception as e:  # a falha também é resultado: entra no relatório
                    erro = f"{type(e).__name__}: {e}"
                parede = time.perf_counter() - inicio
                linha = {
                    **p, "pipeline": pipeline, "erro": erro, "parede_s": round(parede, 3), "indice": info,
                    "recuperados": list(capturados),
                    **{k: r.get(k) for k in ("resposta", "fontes", "referencias", "d1", "sem_evidencia",
                                             "chamadas_llm", "diagnostico", "verificacao", "veredito",
                                             "latencia_s", "rastro")},
                }
                f.write(json.dumps(linha, ensure_ascii=False, default=str) + "\n")
                f.flush()
                print(f"{pipeline:8} {p['id']:4} {parede:6.1f}s llm={r.get('chamadas_llm')} "
                      f"fontes={len(r.get('fontes') or [])}{' ERRO ' + erro if erro else ''}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nome", required=True, help="sufixo do arquivo em relatorios/ (ex.: v2)")
    ap.add_argument("--pipelines", default="classico,agentes")
    ap.add_argument("--limite", type=int, help="só as N primeiras perguntas (teste rápido)")
    args = ap.parse_args()
    rodar(RELATORIOS / f"gold_{args.nome}.jsonl", args.pipelines.split(","), args.limite)


if __name__ == "__main__":
    main()
