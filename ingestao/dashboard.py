"""Dashboard da base de artigos no Databricks SQL ([7.11]), gerado de `ingestao/sql/dashboard.sql`.

Cada bloco do arquivo (um comentário `-- Título` seguido de uma consulta terminada em `;`) vira um dataset e uma
tabela no dashboard "StudyBuddy: base de artigos", em `/Shared/studybuddy`. O comando cria o dashboard na
primeira vez e o atualiza nas seguintes (procura pelo nome), publica com as credenciais de quem roda e dá
leitura ao grupo `users` do workspace: a equipe toda vê, sem precisar de token.

    python -m ingestao dashboard

As metas por tema saem de `consultas.yaml` na hora (o VALUES do arquivo é só uma cópia para leitura) e o
catálogo vem de `DATABRICKS_CATALOG`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ingestao.busca import Tema
from ingestao.databricks import Databricks

SQL = Path(__file__).parent / "sql" / "dashboard.sql"
NOME = "StudyBuddy: base de artigos"
PASTA = "/Shared/studybuddy"
_VALUES_METAS = re.compile(r"JOIN \(VALUES .*?\) AS m\(tema, meta\)", re.S)


def blocos(texto: str, catalogo: str, temas: list[Tema]) -> list[tuple[str, str]]:
    """(título, consulta) de cada bloco, com o catálogo e as metas de `consultas.yaml` aplicados."""
    metas = ", ".join(f"('{t.id}', {int(t.meta)})" for t in temas)
    saida, titulo, consulta = [], None, []
    for linha in texto.splitlines():
        if linha.startswith("--"):  # comentário: o último antes da consulta é o título (pode conter ";")
            titulo = linha[2:].strip()
            continue
        if not linha.strip():
            continue
        consulta.append(linha)
        if linha.rstrip().endswith(";"):
            sql = "\n".join(consulta).rstrip().rstrip(";")
            sql = re.sub(r"\bstudybuddy\.", f"`{catalogo}`.", sql)
            sql = _VALUES_METAS.sub(f"JOIN (VALUES {metas}) AS m(tema, meta)", sql)
            saida.append((titulo or f"Consulta {len(saida) + 1}", sql))
            titulo, consulta = None, []
    return saida


def colunas(dbx: Databricks, consulta: str) -> list[str]:
    r = dbx.sql(f"SELECT * FROM ({consulta}) LIMIT 0")
    return [c["name"] for c in r["manifest"]["schema"]["columns"]]


def montar(blocos_com_colunas: list[tuple[str, str, list[str]]]) -> dict:
    """O `serialized_dashboard` do Lakeview: um dataset e uma tabela por bloco, em duas colunas."""
    datasets, layout = [], []
    for i, (titulo, consulta, cols) in enumerate(blocos_com_colunas):
        nome = f"d{i:02d}"
        datasets.append({"name": nome, "displayName": titulo, "queryLines": [consulta]})
        layout.append({
            "widget": {
                "name": f"w{i:02d}",
                "queries": [{"name": "main_query", "query": {
                    "datasetName": nome, "disaggregated": True,
                    "fields": [{"name": c, "expression": f"`{c}`"} for c in cols]}}],
                "spec": {"version": 1, "widgetType": "table",
                         "encodings": {"columns": [{"fieldName": c, "displayName": c} for c in cols]},
                         "frame": {"showTitle": True, "title": titulo}},
            },
            "position": {"x": 3 * (i % 2), "y": 6 * (i // 2), "width": 3, "height": 6},
        })
    return {"datasets": datasets,
            "pages": [{"name": "base", "displayName": "Base de artigos", "layout": layout}]}


def _existente(dbx: Databricks) -> str | None:
    token = None
    while True:
        params = {"page_size": 100, **({"page_token": token} if token else {})}
        r = dbx._pedir("GET", "/api/2.0/lakeview/dashboards", params=params).json()
        for d in r.get("dashboards", []):
            if d.get("display_name") == NOME and d.get("lifecycle_state") != "TRASHED":
                return d["dashboard_id"]
        token = r.get("next_page_token")
        if not token:
            return None


def publicar(dbx: Databricks, temas: list[Tema], log=print) -> dict:
    lista = [(t, q, colunas(dbx, q)) for t, q in blocos(SQL.read_text(encoding="utf-8"), dbx.catalogo, temas)]
    corpo = {"display_name": NOME, "warehouse_id": dbx.warehouse_id,
             "serialized_dashboard": json.dumps(montar(lista), ensure_ascii=False)}
    painel = _existente(dbx)
    if painel:
        dbx._pedir("PATCH", f"/api/2.0/lakeview/dashboards/{painel}", json=corpo)
        log(f"dashboard: atualizado ({len(lista)} consultas)")
    else:
        painel = dbx._pedir("POST", "/api/2.0/lakeview/dashboards", json={**corpo, "parent_path": PASTA}).json()["dashboard_id"]
        log(f"dashboard: criado ({len(lista)} consultas)")
    dbx._pedir("POST", f"/api/2.0/lakeview/dashboards/{painel}/published",
               json={"warehouse_id": dbx.warehouse_id, "embed_credentials": True})
    compartilhado = dbx._pedir("PATCH", f"/api/2.0/permissions/dashboards/{painel}", aceitar=(400, 403), json={
        "access_control_list": [{"group_name": "users", "permission_level": "CAN_READ"}]}).status_code == 200
    log("dashboard: publicado" + (" e compartilhado com o grupo users" if compartilhado else
                                  "; não consegui compartilhar (peça a quem administra o workspace)"))
    return {"dashboard_id": painel, "compartilhado": compartilhado,
            "url": f"{dbx.host}/dashboardsv3/{painel}/published"}
