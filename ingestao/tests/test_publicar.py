import json

import httpx
import pytest

from ingestao import publicar, rag_pg
from ingestao.databricks import Databricks
from ingestao.tests.pg_falso import ConexaoPgFake

SHA_1 = "e5bf26a01a4f5418dbea141ea80803a342490adb0bf24812cbb802ee766a71f9"


class WarehouseOuroFalso:
    """Simula consultas SQL de studybuddy.gold.manifestos e studybuddy.gold.chunks."""

    def __init__(self, manifestos: list[list], chunks: list[list], bronze: list[list] | None = None):
        self.manifestos = manifestos
        self.chunks = chunks
        self.bronze = bronze or []
        self.comandos: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/2.0/sql/statements":
            return httpx.Response(404)
        sql = json.loads(request.content)["statement"]
        self.comandos.append(sql)
        if "gold.manifestos" in sql:
            colunas = [
                "versao_publicacao", "embedding_model", "chunk_size", "chunk_overlap",
                "versao_chunker", "tau", "metricas_avaliacao_json", "aprovado_portao",
                "motivo_bloqueio", "total_docs_avaliados", "total_docs_publicados",
                "total_chunks_publicados", "publicado_em",
            ]
            linhas = self.manifestos
        elif "documentos_brutos" in sql:
            colunas = ["content_sha256", "autores", "revista"]
            linhas = self.bronze
        else:
            colunas = [
                "chunk_id", "versao_publicacao", "content_sha256", "artigo_id", "secao_id",
                "secao", "pagina", "ordem_chunk", "texto", "licenca", "tema", "titulo",
                "ano", "doi", "source_url", "idioma", "fonte", "versao_chunker", "embedding",
            ]
            linhas = self.chunks
        return httpx.Response(200, json={
            "statement_id": "s1",
            "status": {"state": "SUCCEEDED"},
            "manifest": {"schema": {"columns": [{"name": c} for c in colunas]}},
            "result": {"data_array": linhas},
        })


def _dbx(falso: WarehouseOuroFalso) -> Databricks:
    return Databricks(
        httpx.Client(transport=httpx.MockTransport(falso)),
        "https://dbc", "tok", "wh", "studybuddy", espera_base=0,
    )


def _linha_manifesto(versao="v2", aprovado="true", motivo=None):
    return [
        versao, "bge-m3", "1400", "200", "sentence-section-v2", "1.026",
        "{}", aprovado, motivo, "527", "512", "20715", "2026-12-05T18:00:00Z",
    ]


def _linha_chunk(versao="v2"):
    return [
        f"{versao}:{SHA_1}:0001", versao, SHA_1, f"artigo_{SHA_1[:12]}",
        f"{SHA_1}:p1:s1", "1. Introduction", "1", "1",
        "Active recall improves long-term memory consolidation in students.",
        "cc-by", "sono", "Sleep and active recall", "2024", "10.1/abc",
        "https://a.org/1.pdf", "en", "europepmc", "sentence-section-v2", None,
    ]


def _publicar_pg(conn, falso, **kw):
    """`publicar_pg` com o banco falso, sem migrar, sem MLflow e sem a tabela do portão, salvo pedido."""
    opcoes = {"migrar": False, "experimento_mlflow": None, "tabela_portao": None, "log": lambda *_: None,
              "embedder": lambda textos, modelo: [[0.1, 0.2, 0.3] for _ in textos], **kw}
    return publicar.publicar_pg(_dbx(falso), conn, **opcoes)


def _coluna(linha: tuple, nome: str):
    return linha[rag_pg.COLUNAS_COPY.index(nome)]


def _ativar_v1(conn):
    """Deixa a v1 publicada e ativa em `rag.publicacao_ativa`."""
    _publicar_pg(conn, WarehouseOuroFalso([_linha_manifesto("v1")], [_linha_chunk("v1")]), versao="v1", portao=False)
    assert rag_pg.ler_publicacao_ativa(conn)["versao"] == "v1"


def test_publicar_bloqueia_versao_reprovada_no_portao():
    falso = WarehouseOuroFalso([_linha_manifesto("v9", aprovado="false", motivo="taxa_baixa")], [])
    with pytest.raises(publicar.ErroPublicacao, match="não passou no portão"):
        _publicar_pg(ConexaoPgFake(), falso, versao="v9")


def test_publicar_grava_versao_nova_sem_apagar_a_anterior_e_rollback_volta():
    conn = ConexaoPgFake()
    _ativar_v1(conn)

    res = _publicar_pg(conn, WarehouseOuroFalso([_linha_manifesto("v2")], [_linha_chunk("v2")]), versao="v2",
                       portao=False)

    assert res["colecao"] == "artigos_v2" and res["chunks_gravados"] == 1 and res["ativada"] is True
    ativa = rag_pg.ler_publicacao_ativa(conn)
    assert ativa["versao"] == "v2" and ativa["anterior"]["versao"] == "v1"

    estado_rb = rag_pg.rollback_pg(conn)
    assert estado_rb["versao"] == "v1"
    assert rag_pg.versao_existe_pg(conn, "v1") and rag_pg.versao_existe_pg(conn, "v2")  # nada foi apagado


def test_publicar_recusa_sobrescrever_a_versao_ativa():
    conn = ConexaoPgFake()
    _ativar_v1(conn)
    with pytest.raises(publicar.ErroPublicacao, match="versão ativa"):
        _publicar_pg(conn, WarehouseOuroFalso([_linha_manifesto("v1")], [_linha_chunk("v1")]), versao="v1",
                     portao=False, sobrescrever=True)


def test_rollback_sem_anterior_falha():
    with pytest.raises(Exception, match="(?i)publica"):
        rag_pg.rollback_pg(ConexaoPgFake())


# ---------------------------------------------------------------- portão de regressão ([7.5])

def _metricas(acerto=0.8, auc=0.95, recusa=0.7, tau=0.9):
    return {"k": 5, "perguntas_em_escopo": 18, "perguntas_fora_de_escopo": 10, "acerto_tema_at_k": acerto,
            "auc_separacao": auc, "recusa_sem_erro": recusa, "tau_calibrado": tau, "d1_em_escopo_max": tau}


def _publicar_com_portao(metricas_por_versao, com_ativa=True, **kw):
    conn = ConexaoPgFake()
    if com_ativa:
        _ativar_v1(conn)
    res = _publicar_pg(
        conn, WarehouseOuroFalso([_linha_manifesto("v2")], [_linha_chunk("v2")]), versao="v2",
        avaliador=lambda _c, versao: metricas_por_versao[versao],
        verificar_versao=lambda _c, versao: versao in metricas_por_versao,
        **kw,
    )
    return res, conn


def test_portao_barra_versao_degradada_e_a_ativa_nao_muda():
    res, conn = _publicar_com_portao({"v1": _metricas(), "v2": _metricas(acerto=0.5)})
    assert res["ativada"] is False
    assert not res["portao"]["aprovado"] and "acerto_tema_at_k" in res["portao"]["motivos"][0]
    assert rag_pg.ler_publicacao_ativa(conn)["versao"] == "v1"


def test_portao_aprova_dentro_da_tolerancia_e_grava_o_tau_recalibrado():
    res, conn = _publicar_com_portao({"v1": _metricas(), "v2": _metricas(auc=0.92, tau=0.88)})
    assert res["ativada"] is True and res["portao"]["aprovado"]
    ativa = rag_pg.ler_publicacao_ativa(conn)
    assert ativa["versao"] == "v2" and ativa["tau"] == 0.88
    assert ativa["portao"]["contra"] == "v1" and ativa["portao"]["auc_separacao"] == 0.92


def test_portao_sem_versao_ativa_so_avalia_a_nova():
    res, _ = _publicar_com_portao({"v2": _metricas()}, com_ativa=False)
    assert res["ativada"] is True and res["portao"]["ativa"] is None and res["portao"]["comparadas"] == []


def test_metrica_ausente_na_ativa_nao_entra_na_comparacao():
    res, _ = _publicar_com_portao({"v1": _metricas(acerto=None), "v2": _metricas(acerto=0.1)})
    assert res["ativada"] is True and "acerto_tema_at_k" not in res["portao"]["comparadas"]


def test_chunks_publicados_levam_os_metadados_da_referencia():
    bronze = [[SHA_1, '["Ana Souza","Bruno Lima"]', "Journal of Sleep"]]
    conn = ConexaoPgFake()
    _publicar_pg(conn, WarehouseOuroFalso([_linha_manifesto("v2")], [_linha_chunk("v2")], bronze), versao="v2",
                 portao=False)
    linha = conn.chunks_rows[0]
    assert _coluna(linha, "titulo") == "Sleep and active recall" and _coluna(linha, "ano") == 2024
    assert _coluna(linha, "doi") == "10.1/abc" and _coluna(linha, "url") == "https://a.org/1.pdf"
    assert _coluna(linha, "idioma") == "en" and _coluna(linha, "fonte") == "europepmc"
    assert _coluna(linha, "autores") == "Ana Souza; Bruno Lima" and _coluna(linha, "revista") == "Journal of Sleep"
    assert _coluna(linha, "artigo_id") == f"artigo_{SHA_1[:12]}" and _coluna(linha, "tema") == "sono"


def test_resultado_do_portao_fica_gravado_numa_tabela_da_ouro():
    conn = ConexaoPgFake()
    _ativar_v1(conn)
    falso = WarehouseOuroFalso([_linha_manifesto("v2")], [_linha_chunk("v2")])
    _publicar_pg(
        conn, falso, versao="v2", tabela_portao=publicar.TABELA_PORTAO,
        avaliador=lambda _c, versao: {"v1": _metricas(), "v2": _metricas(acerto=0.5)}[versao],
        verificar_versao=lambda _c, _v: True,
    )
    criar = [c for c in falso.comandos if c.startswith("CREATE TABLE IF NOT EXISTS `studybuddy`.gold.portao_recuperacao")]
    inserir = [c for c in falso.comandos if c.startswith("INSERT INTO `studybuddy`.gold.portao_recuperacao")]
    assert len(criar) == 1 and len(inserir) == 1
    assert "false, false" in inserir[0]  # barrada e não ativada


def test_tabela_do_portao_com_nome_invalido_e_recusada():
    with pytest.raises(ValueError):
        publicar.registrar_portao_databricks(None, "gold.x; DROP TABLE y", "v2", "c", {"aprovado": True}, ativada=True)


# ---------------------------------------------------------------- embeddings no gold ([18.1])

def _vetor(linha: tuple) -> list[float]:
    return json.loads(_coluna(linha, "embedding"))


def test_publicar_usa_embeddings_do_gold_sem_chamar_ollama():
    chunk = _linha_chunk("v2")
    chunk[-1] = json.dumps([0.25, 0.5, 0.75])
    conn = ConexaoPgFake()

    def embedder_proibido(_textos, _modelo):
        raise AssertionError("não deveria chamar Ollama quando todos os vetores estão no gold")

    res = _publicar_pg(conn, WarehouseOuroFalso([_linha_manifesto("v2")], [chunk]), versao="v2",
                       embedder=embedder_proibido, portao=False)
    assert [_vetor(r) for r in conn.chunks_rows] == [[0.25, 0.5, 0.75]]
    assert res["embeddings_do_gold"] == 1
    assert res["embeddings_gerados_local"] == 0


def test_publicar_gera_localmente_apenas_embeddings_faltantes():
    c1 = _linha_chunk("v2")
    c1[0] = f"v2:{SHA_1}:0001"
    c1[-1] = json.dumps([1.0, 2.0])
    c2 = _linha_chunk("v2")
    c2[0] = f"v2:{SHA_1}:0002"
    c2[8] = "Chunk sem vetor no gold"
    c2[-1] = None

    conn = ConexaoPgFake()
    textos_chamados: list[str] = []

    def embedder_parcial(textos, _modelo):
        textos_chamados.extend(textos)
        return [[3.0, 4.0] for _ in textos]

    res = _publicar_pg(conn, WarehouseOuroFalso([_linha_manifesto("v2")], [c1, c2]), versao="v2",
                       embedder=embedder_parcial, portao=False)
    assert textos_chamados == ["Chunk sem vetor no gold"]
    assert [_vetor(r) for r in conn.chunks_rows] == [[1.0, 2.0], [3.0, 4.0]]
    assert res["embeddings_do_gold"] == 1
    assert res["embeddings_gerados_local"] == 1


def test_embutir_ouro_grava_lotes_e_atualiza_manifesto():
    comandos: list[str] = []
    arquivos: dict[str, bytes] = {}
    apagados: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/api/2.0/fs/files"):
            arq = request.url.path.removeprefix("/api/2.0/fs/files")
            if request.method == "PUT":
                arquivos[arq] = request.content
                return httpx.Response(204)
            if request.method == "DELETE":
                apagados.append(arq)
                arquivos.pop(arq, None)
                return httpx.Response(204)
        if request.url.path == "/api/2.0/sql/statements":
            sql = json.loads(request.content)["statement"]
            comandos.append(sql)
            if "FROM `studybuddy`.gold.manifestos" in sql:
                cols = [
                    "versao_publicacao", "embedding_model", "chunk_size", "chunk_overlap",
                    "versao_chunker", "tau", "metricas_avaliacao_json", "aprovado_portao",
                    "motivo_bloqueio", "total_docs_avaliados", "total_docs_publicados",
                    "total_chunks_publicados", "publicado_em",
                ]
                linhas = [_linha_manifesto("v2")]
            elif "SELECT chunk_id, texto" in sql:
                cols = ["chunk_id", "texto"]
                linhas = [[f"v2:{SHA_1}:0001", "texto 1"], [f"v2:{SHA_1}:0002", "texto 2"]]
            elif "SELECT count(*) AS total, count(embedding) AS com_embedding" in sql:
                cols = ["total", "com_embedding"]
                linhas = [["2", "2"]]
            else:
                cols, linhas = [], []
            return httpx.Response(200, json={
                "statement_id": "s1",
                "status": {"state": "SUCCEEDED"},
                "manifest": {"schema": {"columns": [{"name": c} for c in cols]}},
                "result": {"data_array": linhas},
            })
        return httpx.Response(404)

    d = Databricks(httpx.Client(transport=httpx.MockTransport(handler)), "https://dbc", "tok", "wh", "studybuddy", espera_base=0)
    res = publicar.embutir_ouro(
        d, versao="v2", dimensao_esperada=3, lote_merge=1,
        embedder=lambda textos, _m: [[0.1, 0.2, 0.3] for _ in textos],
        versao_modelo="bge-m3:latest@790764642607",
        log=lambda *_: None,
    )
    assert res["gravados"] == 2
    assert res["completo"] is True
    assert res["versao_modelo"] == "bge-m3:latest@790764642607"
    merges = [c for c in comandos if "MERGE INTO `studybuddy`.gold.chunks" in c]
    updates = [c for c in comandos if c.startswith("UPDATE `studybuddy`.gold.manifestos")]
    assert len(merges) == 2  # lote_merge=1 -> dois MERGEs
    assert len(updates) == 1
    assert len(apagados) == 2 and not arquivos


def test_embutir_ouro_recusa_dimensao_invalida():
    def handler(request: httpx.Request) -> httpx.Response:
        sql = json.loads(request.content)["statement"]
        if "gold.manifestos" in sql:
            cols = [
                "versao_publicacao", "embedding_model", "chunk_size", "chunk_overlap",
                "versao_chunker", "tau", "metricas_avaliacao_json", "aprovado_portao",
                "motivo_bloqueio", "total_docs_avaliados", "total_docs_publicados",
                "total_chunks_publicados", "publicado_em",
            ]
            linhas = [_linha_manifesto("v2")]
        else:
            cols, linhas = ["chunk_id", "texto"], [[f"v2:{SHA_1}:0001", "texto 1"]]
        return httpx.Response(200, json={
            "statement_id": "s1",
            "status": {"state": "SUCCEEDED"},
            "manifest": {"schema": {"columns": [{"name": c} for c in cols]}},
            "result": {"data_array": linhas},
        })

    d = Databricks(httpx.Client(transport=httpx.MockTransport(handler)), "https://dbc", "tok", "wh", "studybuddy", espera_base=0)
    with pytest.raises(publicar.ErroPublicacao, match="dimensão 2, esperado 1024"):
        publicar.embutir_ouro(
            d, versao="v2", dimensao_esperada=1024,
            embedder=lambda textos, _m: [[0.1, 0.2] for _ in textos],
            log=lambda *_: None,
        )
