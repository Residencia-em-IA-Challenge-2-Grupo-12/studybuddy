import json

import httpx

from ingestao import mlflow_dbx, publicar, rag_pg
from ingestao.databricks import Databricks
from ingestao.tests.pg_falso import ConexaoPgFake
from ingestao.tests.test_publicar import WarehouseOuroFalso, _linha_chunk, _linha_manifesto


class MlflowFalso:
    """Experimentos e runs do MLflow do workspace em memória; o resto vai para o warehouse falso."""

    def __init__(self, warehouse=None, experimento_existe=False, falhar=False):
        self.warehouse, self.falhar = warehouse, falhar
        self.experimentos = {"/Shared/studybuddy/portao_publicacao": "7"} if experimento_existe else {}
        self.chamadas: list[tuple[str, dict]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        rota = request.url.path
        if not rota.startswith("/api/2.0/mlflow/"):
            return self.warehouse(request)
        if self.falhar:
            return httpx.Response(403, text="sem permissao")
        corpo = json.loads(request.content) if request.content else dict(request.url.params)
        self.chamadas.append((rota.removeprefix("/api/2.0/mlflow/"), corpo))
        if rota.endswith("experiments/get-by-name"):
            nome = request.url.params["experiment_name"]
            if nome not in self.experimentos:
                return httpx.Response(404, json={"error_code": "RESOURCE_DOES_NOT_EXIST"})
            return httpx.Response(200, json={"experiment": {"experiment_id": self.experimentos[nome]}})
        if rota.endswith("experiments/create"):
            self.experimentos[corpo["name"]] = "9"
            return httpx.Response(200, json={"experiment_id": "9"})
        if rota.endswith("runs/create"):
            return httpx.Response(200, json={"run": {"info": {"run_id": "r1"}}})
        return httpx.Response(200, json={})

    def rota(self, nome):
        return [c for r, c in self.chamadas if r == nome]


def _dbx(transporte) -> Databricks:
    return Databricks(httpx.Client(transport=httpx.MockTransport(transporte)), "https://dbc", "tok", "wh",
                      "studybuddy", espera_base=0)


RESUMO = {
    "aprovado": False, "motivos": ["auc_separacao caiu de 0.9 para 0.8 (tolerância 0.05)"],
    "comparadas": ["auc_separacao"], "tolerancia": 0.05,
    "nova": {"k": 5, "acerto_tema_at_k": 0.7, "auc_separacao": 0.8, "recusa_sem_erro": None, "tau_calibrado": 1.1},
    "ativa": {"auc_separacao": 0.9, "colecao": "artigos_v1"},
}


def test_registra_run_com_parametros_metricas_e_tags_e_cria_o_experimento():
    falso = MlflowFalso()
    run = mlflow_dbx.registrar_portao(_dbx(falso), RESUMO, {"versao": "v3", "colecao": "artigos_v3", "limite": None},
                                      ativada=False)
    assert run["url"] == "https://dbc/ml/experiments/9/runs/r1" and run["experiment_id"] == "9"
    assert falso.rota("experiments/create") == [{"name": "/Shared/studybuddy/portao_publicacao"}]
    lote = falso.rota("runs/log-batch")[0]
    metricas = {m["key"]: m["value"] for m in lote["metrics"]}
    assert metricas == {"aprovado": 0.0, "nova_acerto_tema_at_k": 0.7, "nova_auc_separacao": 0.8,
                        "nova_tau_calibrado": 1.1, "ativa_auc_separacao": 0.9}
    params = {p["key"]: p["value"] for p in lote["params"]}
    assert params == {"versao": "v3", "colecao": "artigos_v3", "tolerancia": "0.05"}  # vazio fica de fora
    tags = {t["key"]: t["value"] for t in lote["tags"]}
    assert tags["resultado"] == "barrado" and "auc_separacao caiu" in tags["motivos"] and tags["ativada"] == "nao"
    assert falso.rota("runs/update")[0]["status"] == "FINISHED"
    assert falso.rota("runs/create")[0]["run_name"] == "v3 barrado"


def test_reusa_experimento_existente():
    falso = MlflowFalso(experimento_existe=True)
    run = mlflow_dbx.registrar_portao(_dbx(falso), {**RESUMO, "aprovado": True, "motivos": []}, {"versao": "v2"},
                                      ativada=True)
    assert run["experiment_id"] == "7" and not falso.rota("experiments/create")


def _publicar(falso_mlflow, experimento="/Shared/studybuddy/portao_publicacao", conn=None):
    falso_mlflow.warehouse = WarehouseOuroFalso([_linha_manifesto("v2")], [_linha_chunk("v2")])
    metricas = {"k": 5, "perguntas_em_escopo": 18, "acerto_tema_at_k": 0.8, "auc_separacao": 0.9,
                "recusa_sem_erro": 0.6, "tau_calibrado": 1.0}
    return publicar.publicar_pg(
        _dbx(falso_mlflow), conn or ConexaoPgFake(), versao="v2", embedder=lambda t, m: [[0.1] for _ in t],
        avaliador=lambda _c, _v: metricas, verificar_versao=lambda _c, _v: False, migrar=False,
        experimento_mlflow=experimento, log=lambda *_: None,
    )


def test_publicar_registra_o_portao_e_devolve_o_link():
    falso = MlflowFalso()
    res = _publicar(falso)
    assert res["ativada"] is True and res["mlflow"]["url"].endswith("/runs/r1")
    params = {p["key"]: p["value"] for p in falso.rota("runs/log-batch")[0]["params"]}
    assert params["versao"] == "v2" and params["versao_chunker"] == "sentence-section-v2"


def test_falha_no_mlflow_nao_impede_a_publicacao():
    conn = ConexaoPgFake()
    res = _publicar(MlflowFalso(falhar=True), conn=conn)
    assert res["ativada"] is True and res["mlflow"] is None
    assert rag_pg.ler_publicacao_ativa(conn)["colecao"] == "artigos_v2"


def test_sem_experimento_nao_chama_o_mlflow():
    falso = MlflowFalso()
    res = _publicar(falso, experimento=None)
    assert res["mlflow"] is None and falso.chamadas == []
