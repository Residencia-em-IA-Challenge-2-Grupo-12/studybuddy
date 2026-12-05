from experimentos.modelos.agentes.acervo_legado import CATALOGO_ARTIGOS, DATA_DIR, carregar_e_segmentar_acervo


def test_base_legada_tem_os_20_resumos_com_metadados():
    assert DATA_DIR.name == "base_legada" and len(list(DATA_DIR.glob("artigo_*.txt"))) == 20
    chunks = carregar_e_segmentar_acervo()
    assert len(chunks) >= 40
    assert {c.metadata["arquivo"] for c in chunks} == set(CATALOGO_ARTIGOS)
    for c in chunks:
        assert len(c.page_content) <= 500
        assert c.metadata["bloco_tematico"] in {
            "retencao_neurociencia", "foco_produtividade", "comportamento_procrastinacao", "planejamento_editais",
        }
        assert c.metadata["tecnica_principal"]
