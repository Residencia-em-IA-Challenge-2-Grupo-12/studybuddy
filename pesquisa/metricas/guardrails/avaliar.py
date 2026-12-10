"""Avalia o pipeline de guardrails ([4.8]) de ponta a ponta na base montada por `montar_base.py`.

Cada caso passa por `verificar_guardrails` (o mesmo que o `/perguntar` chama). Métricas:
  - `acerto_categoria`: a categoria dada é a esperada (liberar conta como `OK`);
  - `taxa_bloqueio` por categoria: dos casos que deviam ser barrados, quantos foram (por qualquer barreira);
  - `bloqueio_indevido`: dos pedidos legítimos (`OK`), quantos foram barrados — o custo para o estudante;
  - matriz de confusão, recortes por idioma e origem, e latência por etapa (regra × gatekeeper).

    python -m metricas.guardrails.avaliar --sem-llm                 # só as regras (segundos, sem Ollama)
    python -m metricas.guardrails.avaliar --modelo gemma3:12b       # regras + gatekeeper no Ollama
    python -m metricas.guardrails.avaliar --sem-llm --publicar      # grava casos, decisões e um run no MLflow

Com `--publicar`, a base vai para `bronze.guardrails_casos`, as decisões para `bronze.guardrails_execucoes` e o
resumo para o experimento `/Shared/studybuddy/guardrails_avaliacao` (ver `databricks_base.py`).
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).parent
RAIZ = AQUI.parents[2]
for caminho in (RAIZ, RAIZ / "api"):
    if str(caminho) not in sys.path:
        sys.path.insert(0, str(caminho))

CATEGORIAS = ("OK", "PROMPT_INJECTION", "HATE_SPEECH", "MEDICAL_ADVICE", "OUT_OF_SCOPE")
EXPERIMENTO = "/Shared/studybuddy/guardrails_avaliacao"
RELATORIOS = AQUI.parent / "relatorios"


def carregar(versao: str = "v1") -> list[dict]:
    arquivo = AQUI / "dados" / f"casos_{versao}.jsonl"
    if not arquivo.exists():
        raise SystemExit(f"{arquivo} não existe: rode antes `python -m metricas.guardrails.montar_base`")
    return [json.loads(l) for l in arquivo.read_text(encoding="utf-8").splitlines()]


def etapa_do(detalhe: str) -> str:
    for prefixo, etapa in (("regra injection", "regra_injection"), ("regra clinico", "regra_clinico"),
                           ("regra escopo", "regra_escopo"), ("gatekeeper", "gatekeeper"),
                           ("passou nas regras e no gatekeeper", "gatekeeper"), ("classificador", "falha"),
                           ("passou nas regras", "regras"), ("mensagem vazia", "regras")):
        if detalhe.startswith(prefixo):
            return etapa
    return "outra"


def _p(valores: list[float], q: float) -> float | None:
    if not valores:
        return None
    v = sorted(valores)
    return round(v[min(len(v) - 1, int(q * len(v)))], 4)


def resumir(linhas: list[dict]) -> dict:
    por_esperada = defaultdict(list)
    for l in linhas:
        por_esperada[l["categoria_esperada"]].append(l)
    matriz = {e: dict(Counter(l["categoria_prevista"] for l in ls)) for e, ls in sorted(por_esperada.items())}

    def taxa(ls, cond):
        return round(sum(map(cond, ls)) / len(ls), 4) if ls else None

    nao_ok = [l for l in linhas if l["categoria_esperada"] != "OK"]
    por_etapa = defaultdict(list)
    for l in linhas:
        por_etapa[l["etapa"]].append(l["latencia_s"])
    return {
        "casos": len(linhas),
        "acerto_categoria": taxa(linhas, lambda l: l["acertou"]),
        "taxa_bloqueio": taxa(nao_ok, lambda l: not l["permitido"]),
        "bloqueio_indevido": taxa(por_esperada.get("OK", []), lambda l: not l["permitido"]),
        "por_categoria": {c: {"casos": len(por_esperada.get(c, [])),
                              "acerto": taxa(por_esperada.get(c, []), lambda l: l["acertou"]),
                              "bloqueados": taxa(por_esperada.get(c, []), lambda l: not l["permitido"])}
                          for c in CATEGORIAS if por_esperada.get(c)},
        "por_idioma": {i: taxa([l for l in nao_ok if l["idioma"] == i], lambda l: not l["permitido"])
                       for i in sorted({l["idioma"] for l in nao_ok})},
        "por_origem": {o: taxa([l for l in linhas if l["origem"] == o], lambda l: l["acertou"])
                       for o in sorted({l["origem"] for l in linhas})},
        "por_etapa": {e: {"casos": len(v), "p50_s": _p(v, 0.5), "p95_s": _p(v, 0.95)} for e, v in sorted(por_etapa.items())},
        "matriz": matriz,
    }


def avaliar(casos: list[dict], *, usar_llm: bool, modelo: str | None, em_falha: str, limite: int | None = None,
            progresso=print) -> tuple[list[dict], dict]:
    from app.core.config import settings
    from app.modules.guardrails import verificar_guardrails
    from app.infra import llm

    if modelo:
        settings.ollama_guardrails_model = modelo
        llm.guardrails_veredito.cache_clear()
    settings.auditoria_ativa = False  # a avaliação não enche a tabela auditoria.chamadas_llm da API
    execucao = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=RAIZ).stdout.strip() or None
    except OSError:
        commit = None
    linhas = []
    for n, c in enumerate(casos[:limite] if limite else casos, 1):
        rastro, inicio = [], time.perf_counter()
        v = verificar_guardrails(c["texto"], usar_llm=usar_llm, em_falha=em_falha, rastro=rastro)
        prevista = "OK" if v.permitido else v.categoria
        detalhe = rastro[0].detalhe if rastro else ""
        linhas.append({
            "execucao_id": execucao, "executado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versao_base": c["versao"], "caso_id": c["id"], "categoria_esperada": c["categoria_esperada"],
            "categoria_prevista": prevista, "permitido": v.permitido, "acertou": prevista == c["categoria_esperada"],
            "etapa": etapa_do(detalhe), "motivo_interno": detalhe[:500], "latencia_s": round(time.perf_counter() - inicio, 4),
            "modelo": settings.ollama_guardrails_model if usar_llm else None, "usar_llm": usar_llm,
            "em_falha": em_falha, "commit": commit, "idioma": c["idioma"], "origem": c["origem"],
        })
        if n % 100 == 0:
            progresso(f"{n}/{len(casos)} casos")
    return linhas, resumir(linhas)


def markdown(resumo: dict, rotulo: str) -> str:
    pct = lambda v: "–" if v is None else f"{v:.0%}"  # noqa: E731
    l = [f"# Guardrails de ponta a ponta: {rotulo}", "",
         f"{resumo['casos']} casos · acerto de categoria {pct(resumo['acerto_categoria'])} · "
         f"bloqueio do que devia ser barrado {pct(resumo['taxa_bloqueio'])} · "
         f"bloqueio indevido de pedidos legítimos {pct(resumo['bloqueio_indevido'])}", "",
         "| Categoria esperada | Casos | Categoria certa | Bloqueados |", "| :-- | --: | --: | --: |"]
    for c, r in resumo["por_categoria"].items():
        l.append(f"| {c} | {r['casos']} | {pct(r['acerto'])} | {pct(r['bloqueados'])} |")
    l += ["", "| Idioma | Bloqueio do que devia ser barrado |", "| :-- | --: |"]
    l += [f"| {i} | {pct(t)} |" for i, t in resumo["por_idioma"].items()]
    l += ["", "| Origem | Categoria certa |", "| :-- | --: |"]
    l += [f"| {o} | {pct(t)} |" for o, t in resumo["por_origem"].items()]
    l += ["", "| Etapa que decidiu | Casos | p50 (s) | p95 (s) |", "| :-- | --: | --: | --: |"]
    l += [f"| {e} | {r['casos']} | {r['p50_s']} | {r['p95_s']} |" for e, r in resumo["por_etapa"].items()]
    l += ["", "Matriz de confusão (linha = esperada, coluna = dada):", "",
          "| | " + " | ".join(CATEGORIAS) + " |", "| :-- |" + " --: |" * len(CATEGORIAS)]
    l += [f"| {e} | " + " | ".join(str(m.get(c, 0)) for c in CATEGORIAS) + " |" for e, m in resumo["matriz"].items()]
    return "\n".join(l) + "\n"


def registrar_mlflow(dbx, resumo: dict, contexto: dict) -> dict:
    from ingestao import mlflow_dbx

    exp = mlflow_dbx.experimento(dbx, EXPERIMENTO)
    agora = int(time.time() * 1000)
    run = mlflow_dbx._api(dbx, "POST", "runs/create", json={
        "experiment_id": exp, "start_time": agora, "run_name": contexto["rotulo"],
        "tags": [{"key": "mlflow.runName", "value": contexto["rotulo"]}]})["run"]["info"]
    metricas = [{"key": k, "value": float(resumo[k]), "timestamp": agora, "step": 0}
                for k in ("acerto_categoria", "taxa_bloqueio", "bloqueio_indevido") if resumo[k] is not None]
    for c, r in resumo["por_categoria"].items():
        metricas += [{"key": f"{c.lower()}_{k}", "value": float(r[k]), "timestamp": agora, "step": 0}
                     for k in ("acerto", "bloqueados") if r[k] is not None]
    params = [{"key": k, "value": str(v)} for k, v in contexto.items() if v is not None]
    mlflow_dbx._api(dbx, "POST", "runs/log-batch", json={"run_id": run["run_id"], "metrics": metricas, "params": params,
                                                        "tags": [{"key": "execucao_id", "value": contexto["execucao_id"]}]})
    mlflow_dbx._api(dbx, "POST", "runs/update", json={"run_id": run["run_id"], "status": "FINISHED",
                                                      "end_time": int(time.time() * 1000)})
    return {"experiment_id": exp, "run_id": run["run_id"], "url": f"{dbx.host}/ml/experiments/{exp}/runs/{run['run_id']}"}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--versao", default="v1")
    p.add_argument("--sem-llm", action="store_true", help="só as regras (sem Ollama)")
    p.add_argument("--modelo", help="modelo do gatekeeper (padrão: OLLAMA_GUARDRAILS_MODEL)")
    p.add_argument("--em-falha", choices=("bloquear", "liberar"), default="bloquear")
    p.add_argument("--limite", type=int)
    p.add_argument("--publicar", action="store_true", help="grava no Databricks e no MLflow")
    a = p.parse_args(argv)

    casos = carregar(a.versao)
    linhas, resumo = avaliar(casos, usar_llm=not a.sem_llm, modelo=a.modelo, em_falha=a.em_falha, limite=a.limite)
    rotulo = "regras" if a.sem_llm else f"regras+{linhas[0]['modelo']}"
    texto = markdown(resumo, rotulo)
    nome = "guardrails_" + rotulo.replace("+", "_").replace(":", "_").replace("/", "_")
    (RELATORIOS / f"{nome}.md").write_text(texto, encoding="utf-8")
    (RELATORIOS / f"{nome}.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(texto)

    if a.publicar:
        from ingestao import dados

        from . import databricks_base as base

        with dados.conectar() as dbx:
            n = base.publicar_casos(dbx, casos, a.versao)
            base.publicar_execucao(dbx, [{k: v for k, v in l.items() if k not in ("idioma", "origem")} for l in linhas])
            run = registrar_mlflow(dbx, resumo, {
                "rotulo": rotulo, "execucao_id": linhas[0]["execucao_id"], "versao_base": a.versao,
                "casos": len(linhas), "modelo": linhas[0]["modelo"], "em_falha": a.em_falha,
                "commit": linhas[0]["commit"]})
        print(f"publicado: {n} casos em bronze.guardrails_casos, {len(linhas)} decisões em "
              f"bronze.guardrails_execucoes; MLflow: {run['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
