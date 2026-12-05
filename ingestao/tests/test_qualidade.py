import json

import httpx

from ingestao import cli, qualidade
from ingestao.busca import Tema
from ingestao.databricks import Databricks

SHA = "f2bf9ce58cba2460a474309460dbe38e3b2c60c4c8170efba5781faf5856cae7"
TEMAS = [
    Tema(id="sono", nome="sono", meta=100, termos=["sleep"], fontes=["doaj"]),
    Tema(id="pausas", nome="pausas", meta=50, termos=["breaks"], fontes=["doaj"]),
]


class WarehouseBronzeFalso:
    """Responde cada consulta de qualidade.consultas() pelo trecho do SQL."""

    def __init__(self, respostas: dict[str, tuple[list[str], list[list]]]):
        self.respostas, self.comandos = respostas, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        sql = json.loads(request.content)["statement"]
        self.comandos.append(sql)
        chave = next(k for k in self.respostas if k in sql)
        colunas, linhas = self.respostas[chave]
        return httpx.Response(200, json={
            "statement_id": "s1", "status": {"state": "SUCCEEDED"},
            "manifest": {"schema": {"columns": [{"name": c} for c in colunas]}},
            "result": {"data_array": linhas},
        })


def _respostas(duplicados=(), licencas=(("cc-by", "8"), ("cc-by-nc-nd", "2"))):
    return {
        "sum(tamanho_bytes)": (["linhas", "pdfs", "bytes"], [["10", str(10 - len(duplicados)), str(5 * 1024 ** 2)]]),
        "HAVING": (["content_sha256", "linhas", "urls"], [list(d) for d in duplicados]),
        "GROUP BY licenca": (["licenca", "n"], [list(l) for l in licencas]),
        "GROUP BY tema": (["tema", "n"], [["sono", "10"]]),
        "GROUP BY fonte": (["fonte", "n"], [["doaj", "6"], ["europepmc", "4"]]),
        "date(received_at)": (["dia", "n"], [["2026-12-02", "7"], ["2026-12-03", "3"]]),
    }


def _dbx(falso) -> Databricks:
    return Databricks(httpx.Client(transport=httpx.MockTransport(falso)), "https://dbc", "tok", "wh",
                      "studybuddy", espera_base=0)


def test_bronze_sem_problema_mostra_metas_e_tema_sem_documento():
    falso = WarehouseBronzeFalso(_respostas())
    r = qualidade.avaliar(_dbx(falso), TEMAS)
    assert r["ok"] and r["problemas"] == []
    assert r["por_tema"]["sono"] == {"coletados": 10, "meta": 100, "percentual_meta": 10.0, "falta": 90,
                                     "precisao_estimada": None}
    assert r["temas_sem_documento"] == ["pausas"]
    assert r["totais"] == {"linhas": 10, "pdfs": 10, "megabytes": 5.0, "meta": 150, "percentual_meta": 6.7}
    assert r["por_fonte"] == {"doaj": 6, "europepmc": 4} and r["por_dia"]["2026-12-02"] == 7
    assert all("`studybuddy`.bronze.documentos_brutos" in c for c in falso.comandos)


def test_hash_duplicado_e_licenca_fora_de_cc_sao_problemas():
    falso = WarehouseBronzeFalso(_respostas(
        duplicados=[(SHA, "2", '["https://a.org/1.pdf","https://a.org/2.pdf"]')],
        licencas=[("cc-by", "7"), ("all-rights-reserved", "1"), (None, "1")],
    ))
    r = qualidade.avaliar(_dbx(falso), TEMAS)
    assert not r["ok"] and len(r["problemas"]) == 2
    assert r["duplicados"][0]["content_sha256"] == SHA and r["duplicados"][0]["linhas"] == 2
    assert r["licencas_fora_de_cc"] == {"all-rights-reserved": 1, "sem_licenca": 1}


def test_precisao_estimada_vem_da_analise_da_amostra_rotulada():
    relevancia = {"precisao_geral_acima_do_corte": 0.81,
                  "por_tema": {"sono": {"precisao_acima_do_corte": 0.9}}}
    r = qualidade.avaliar(_dbx(WarehouseBronzeFalso(_respostas())), TEMAS, relevancia)
    assert r["por_tema"]["sono"]["precisao_estimada"] == 0.9
    assert r["por_tema"]["pausas"]["precisao_estimada"] is None
    assert r["precisao_geral_estimada"] == 0.81


def test_comando_qualidade_sai_com_1_quando_ha_problema(monkeypatch, capsys):
    falso = WarehouseBronzeFalso(_respostas(duplicados=[(SHA, "2", "[]")]))
    monkeypatch.setattr(cli.dados, "conectar", lambda cfg: _ContextoFixo(_dbx(falso)))
    assert cli.main(["qualidade"]) == 1
    assert json.loads(capsys.readouterr().out)["duplicados"][0]["content_sha256"] == SHA


class _ContextoFixo:
    def __init__(self, dbx):
        self.dbx = dbx

    def __enter__(self):
        return self.dbx

    def __exit__(self, *exc):
        return False
