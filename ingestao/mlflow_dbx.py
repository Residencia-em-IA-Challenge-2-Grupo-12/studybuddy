"""Registro do portão de publicação no MLflow do Databricks ([7.5]).

Cada `python -m ingestao publicar` com portão vira um run no experimento `DATABRICKS_MLFLOW_EXPERIMENTO`
(padrão `/Shared/studybuddy/portao_publicacao`), pela REST API do MLflow que o workspace já tem: mesmo host e
mesmo token do `.env`, sem instalar o pacote `mlflow`.

  - parâmetros: versão, coleções comparadas, modelo de embedding, chunker, K, tolerância e tau do manifesto;
  - métricas: as do portão para a coleção nova (`nova_*`) e para a ativa (`ativa_*`), e `aprovado` (1 ou 0);
  - tags: resultado, motivos de bloqueio e se a coleção foi ativada.

Falha no registro não derruba a publicação: o portão já decidiu e o resultado fica em `rag.publicacao_ativa.portao` e em `gold.portao_recuperacao`.
"""

from __future__ import annotations

import json
import time

from ingestao.databricks import Databricks

EXPERIMENTO_PADRAO = "/Shared/studybuddy/portao_publicacao"
METRICAS = ("acerto_tema_at_k", "auc_separacao", "recusa_sem_erro", "tau_calibrado", "d1_em_escopo_max")


def _api(dbx: Databricks, metodo: str, rota: str, **kw) -> dict:
    resposta = dbx._pedir(metodo, f"/api/2.0/mlflow/{rota}", **kw)
    return resposta.json() if resposta.content else {}


def experimento(dbx: Databricks, nome: str = EXPERIMENTO_PADRAO) -> str:
    """Id do experimento, criando-o na primeira vez."""
    achado = dbx._pedir("GET", "/api/2.0/mlflow/experiments/get-by-name", aceitar=(404,),
                        params={"experiment_name": nome})
    if achado.status_code == 200:
        return achado.json()["experiment"]["experiment_id"]
    return _api(dbx, "POST", "experiments/create", json={"name": nome})["experiment_id"]


def montar_run(resumo_portao: dict, contexto: dict) -> tuple[list[dict], list[dict], list[dict]]:
    """Parâmetros, métricas e tags do run (parte pura, sem rede)."""
    agora = int(time.time() * 1000)
    params = [{"key": k, "value": str(v)[:500]} for k, v in contexto.items() if v not in (None, "")]
    params.append({"key": "tolerancia", "value": str(resumo_portao["tolerancia"])})
    metricas = [{"key": "aprovado", "value": 1.0 if resumo_portao["aprovado"] else 0.0, "timestamp": agora, "step": 0}]
    for lado in ("nova", "ativa"):
        valores = resumo_portao.get(lado) or {}
        for nome in METRICAS:
            if valores.get(nome) is not None:
                metricas.append({"key": f"{lado}_{nome}", "value": float(valores[nome]), "timestamp": agora, "step": 0})
    tags = [
        {"key": "resultado", "value": "aprovado" if resumo_portao["aprovado"] else "barrado"},
        {"key": "motivos", "value": "; ".join(resumo_portao["motivos"])[:5000] or "-"},
        {"key": "comparadas", "value": ", ".join(resumo_portao.get("comparadas") or []) or "-"},
        {"key": "mlflow.source.name", "value": "python -m ingestao publicar"},
    ]
    return params, metricas, tags


def registrar_portao(dbx: Databricks, resumo_portao: dict, contexto: dict, *, ativada: bool,
                     nome_experimento: str = EXPERIMENTO_PADRAO) -> dict:
    """Cria o run, grava tudo num log-batch e o finaliza. Devolve ids e o link para a interface."""
    exp_id = experimento(dbx, nome_experimento)
    inicio = int(time.time() * 1000)
    nome_run = f"{contexto.get('versao', '?')} {'aprovado' if resumo_portao['aprovado'] else 'barrado'}"
    run = _api(dbx, "POST", "runs/create", json={
        "experiment_id": exp_id, "start_time": inicio, "run_name": nome_run,
        "tags": [{"key": "mlflow.runName", "value": nome_run}],
    })["run"]["info"]
    run_id = run["run_id"]
    params, metricas, tags = montar_run(resumo_portao, contexto)
    tags.append({"key": "ativada", "value": "sim" if ativada else "nao"})
    _api(dbx, "POST", "runs/log-batch", json={"run_id": run_id, "params": params, "metrics": metricas, "tags": tags})
    _api(dbx, "POST", "runs/set-tag", json={
        "run_id": run_id, "key": "relatorio_json",
        "value": json.dumps({k: resumo_portao.get(k) for k in ("nova", "ativa")}, ensure_ascii=False)[:5000],
    })
    _api(dbx, "POST", "runs/update", json={"run_id": run_id, "status": "FINISHED",
                                           "end_time": int(time.time() * 1000)})
    return {"experimento": nome_experimento, "experiment_id": exp_id, "run_id": run_id,
            "url": f"{dbx.host}/ml/experiments/{exp_id}/runs/{run_id}"}
