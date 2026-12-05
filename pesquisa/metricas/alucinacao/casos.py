"""Fotografa os casos do Analysis (grade + trechos que o modelo recebeu) em `casos_analysis.json`.

As saídas salvas da harness (`experimentos/modelos/resultados/analysis/*.jsonl`) guardam só a resposta. Para
conferir números e horários sem Chroma nem Ollama no CI, este script remonta cada caso com a MESMA lógica da
harness (fixtures da [0.2] -> AgenteAnalysis heurístico -> busca de trechos) e salva o contexto e os blocos.

Precisa da API, do índice local e do Ollama com o embedding: rode de novo só quando a harness ou a base mudarem.

    python -m metricas.alucinacao.casos
"""

from __future__ import annotations

import json
from pathlib import Path

SAIDA = Path(__file__).parent / "casos_analysis.json"


def montar() -> dict[str, dict]:
    from experimentos.modelos.agentes import analysis as h  # põe api/ no sys.path

    from app.modules.agentes.contratos import ContextoEstudante, DiretivaMaestro

    agente = h.AgenteAnalysis()
    cenarios = [(p.stem, ContextoEstudante.model_validate_json(p.read_text(encoding="utf-8")), None)
                for p in sorted(h.FIXTURES.glob("*.json"))]
    fadiga = next(c for n, c, _ in cenarios if n == "fadiga")
    cenarios.append(("fadiga_reducao", fadiga, DiretivaMaestro(intencao="dia leve", rota="reducao_danos")))
    cache: dict[str, list] = {}
    casos: dict[str, dict] = {}
    for nome, ctx, diretiva in cenarios:
        proposta = agente.propor(ctx, diretiva)
        estado = h.j.estado_da_proposta(proposta, ctx)
        materiais = {m.id: m for m in ctx.materiais}
        for mid in dict.fromkeys(b.material_id for b in proposta.blocos):
            blocos = [b for b in proposta.blocos if b.material_id == mid]
            consulta = h.j.consulta(materiais[mid])
            trechos = cache.setdefault(consulta, h.j._buscar_padrao(consulta))
            prompt = h.j.montar_prompt(materiais[mid], blocos, ctx, trechos, estado)
            casos[f"{nome}/{mid}"] = {
                "contexto": h.contexto_do_juiz(prompt, trechos),
                "blocos": [{"dia": b.dia.isoformat(), "inicio": b.inicio.strftime("%H:%M"),
                            "fim": b.fim.strftime("%H:%M"), "pausa_min": b.pausa_min} for b in blocos],
            }
    return casos


if __name__ == "__main__":
    casos = montar()
    SAIDA.write_text(json.dumps(casos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(casos)} casos em {SAIDA}")
