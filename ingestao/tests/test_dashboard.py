from ingestao import dashboard
from ingestao.busca import Tema

TEMAS = [Tema(id="sono", nome="sono", meta=2500, termos=["sleep"], fontes=["doaj"])]
SQL = """-- Cabeçalho; com ponto e vírgula no comentário
-- Documentos por tema
SELECT tema, count(*) AS n FROM studybuddy.bronze.documentos_brutos GROUP BY tema;

-- Metas
SELECT b.tema, m.meta FROM studybuddy.bronze.documentos_brutos b
JOIN (VALUES ('sono', 1)) AS m(tema, meta) ON b.tema = m.tema;
"""


def test_blocos_usam_o_ultimo_comentario_como_titulo_e_trocam_catalogo_e_metas():
    b = dashboard.blocos(SQL, "outro_catalogo", TEMAS)
    assert [t for t, _ in b] == ["Documentos por tema", "Metas"]
    assert "`outro_catalogo`.bronze.documentos_brutos" in b[0][1] and not b[0][1].endswith(";")
    assert "VALUES ('sono', 2500)" in b[1][1]


def test_arquivo_do_repositorio_gera_todas_as_consultas():
    texto = dashboard.SQL.read_text(encoding="utf-8")
    b = dashboard.blocos(texto, "studybuddy", TEMAS)
    assert len(b) == texto.count(";\n") and all(q.lstrip().upper().startswith("SELECT") for _, q in b)


def test_serializacao_tem_um_dataset_e_uma_tabela_por_bloco():
    d = dashboard.montar([("A", "SELECT 1 AS x", ["x"]), ("B", "SELECT 2 AS y", ["y"])])
    assert [x["name"] for x in d["datasets"]] == ["d00", "d01"]
    widgets = d["pages"][0]["layout"]
    assert widgets[1]["position"]["x"] == 3 and widgets[0]["widget"]["spec"]["frame"]["title"] == "A"
