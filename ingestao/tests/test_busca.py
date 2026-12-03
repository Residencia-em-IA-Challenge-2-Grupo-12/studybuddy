import pytest

from ingestao import busca
from ingestao.bronze import Candidato
from ingestao.cli import CONSULTAS
from ingestao.fontes.base import ErroFonte
from ingestao.tests.memoria import FilaMemoria


def cand(url, doi=None, nota=0.9):
    return Candidato(fonte="openalex", source_url=url, doi=doi, licenca="cc-by", metadados={"nota": nota})


def tema(meta=3, termos=("t1",), fontes=("openalex",)):
    return busca.Tema(id="sono", nome="sono", meta=meta, termos=list(termos), fontes=list(fontes))


def paginador(paginas, chamadas=None):
    """paginas: lista de listas; o cursor é o índice da próxima página."""
    def pagina(termo, tema_id, cursor):
        i = int(cursor or 0)
        if chamadas is not None:
            chamadas.append((termo, i))
        proximo = str(i + 1) if i + 1 < len(paginas) else None
        return paginas[i], proximo
    return pagina


def nota_do_metadado(tema, candidatos):
    return [c.metadados["nota"] for c in candidatos]


def test_consultas_do_repositorio_sao_validas():
    temas = busca.carregar_consultas(CONSULTAS)
    assert len(temas) == 8
    assert sum(t.meta for t in temas) >= 10_000
    assert all(t.descricao for t in temas)


def test_consultas_rejeita_fonte_desconhecida(tmp_path):
    arquivo = tmp_path / "c.yaml"
    arquivo.write_text("temas:\n- {id: x, nome: x, meta: 1, termos: [a], fontes: [google]}\n")
    with pytest.raises(ValueError, match="google"):
        busca.carregar_consultas(arquivo)


def test_para_quando_atinge_a_meta_de_relevantes():
    chamadas = []
    paginas = [[cand(f"https://o/{p}{i}") for i in range(2)] for p in "abcdef"]
    fila = FilaMemoria()
    resumo = busca.coletar([tema(meta=3)], {"openalex": paginador(paginas, chamadas)}, fila,
                           nota_do_metadado, corte=0.5, log=lambda *_: None)
    assert len(chamadas) == 2  # 2 páginas de 2 bastam para 3 relevantes
    assert resumo["por_tema"]["sono"] == {"candidatos": 4, "relevantes": 4, "meta": 3}


def test_continua_buscando_quando_as_notas_sao_baixas():
    paginas = [[cand("https://o/1", nota=0.1)], [cand("https://o/2", nota=0.2)], [cand("https://o/3", nota=0.9)]]
    fila = FilaMemoria()
    busca.coletar([tema(meta=1)], {"openalex": paginador(paginas)}, fila, nota_do_metadado, corte=0.5,
                  log=lambda *_: None)
    assert fila.contar("sono", 0.5) == (3, 1)


def test_para_no_teto_do_fator_mesmo_sem_relevantes():
    paginas = [[cand(f"https://o/{p}", nota=0.1)] for p in range(50)]
    fila = FilaMemoria()
    busca.coletar([tema(meta=2)], {"openalex": paginador(paginas)}, fila, nota_do_metadado, corte=0.5, fator=4,
                  log=lambda *_: None)
    assert fila.contar("sono", 0.5)[0] == 8


def test_retoma_do_cursor_e_respeita_max_paginas():
    chamadas = []
    paginas = [[cand(f"https://o/{p}", nota=0.1)] for p in range(10)]
    fila = FilaMemoria()
    pag = {"openalex": paginador(paginas, chamadas)}
    busca.coletar([tema(meta=5)], pag, fila, nota_do_metadado, corte=0.5, max_paginas=2, log=lambda *_: None)
    busca.coletar([tema(meta=5)], pag, fila, nota_do_metadado, corte=0.5, max_paginas=2, log=lambda *_: None)
    assert [i for _, i in chamadas] == [0, 1, 2, 3]  # a segunda execução continua da página 2


def test_esgota_as_buscas_e_para():
    chamadas = []
    fila = FilaMemoria()
    busca.coletar([tema(meta=100)], {"openalex": paginador([[cand("https://o/1")]], chamadas)}, fila,
                  nota_do_metadado, corte=0.5, log=lambda *_: None)
    busca.coletar([tema(meta=100)], {"openalex": paginador([[cand("https://o/1")]], chamadas)}, fila,
                  nota_do_metadado, corte=0.5, log=lambda *_: None)
    assert len(chamadas) == 1


def test_alterna_termos_e_fontes_uma_pagina_por_rodada():
    chamadas = []

    def fonte(nome):
        def pagina(termo, tema_id, cursor):
            i = int(cursor or 0)
            chamadas.append((nome, termo, i))
            return [cand(f"https://{nome}/{termo}/{i}", nota=0.1)], str(i + 1)
        return pagina

    busca.coletar([tema(meta=1, termos=["a", "b"], fontes=["openalex", "europepmc"])],
                  {"openalex": fonte("o"), "europepmc": fonte("e")}, FilaMemoria(), nota_do_metadado,
                  corte=0.5, fator=4, log=lambda *_: None)
    assert chamadas == [("o", "a", 0), ("e", "a", 0), ("o", "b", 0), ("e", "b", 0)]


def test_duplicados_por_doi_entre_fontes():
    fila = FilaMemoria()
    paginadores = {
        "europepmc": paginador([[cand("https://e/1", "10.1/a")]]),
        "openalex": paginador([[cand("https://o/1", "10.1/a"), cand("https://o/2", "10.1/b")]]),
    }
    busca.coletar([tema(meta=10, fontes=["europepmc", "openalex"])], paginadores, fila, nota_do_metadado,
                  corte=0.5, log=lambda *_: None)
    assert sorted(l["c"].source_url for l in fila.linhas.values()) == ["https://e/1", "https://o/2"]


def test_fonte_com_erro_nao_derruba_a_coleta():
    def quebrada(termo, tema_id, cursor):
        raise ErroFonte("status 401")

    fila = FilaMemoria()
    busca.coletar([tema(meta=1, fontes=["europepmc", "openalex"])],
                  {"europepmc": quebrada, "openalex": paginador([[cand("https://o/1")]])}, fila,
                  nota_do_metadado, corte=0.5, log=lambda *_: None)
    assert fila.contar("sono", 0.5) == (1, 1)


def test_sem_avaliador_coleta_e_deixa_sem_nota():
    fila = FilaMemoria()
    paginas = [[cand(f"https://o/{p}")] for p in range(20)]
    busca.coletar([tema(meta=2)], {"openalex": paginador(paginas)}, fila, None, corte=0.5, fator=2,
                  log=lambda *_: None)
    assert fila.contar("sono", 0.5) == (4, 0)
    assert len(fila.sem_nota("sono")) == 4


def test_max_paginas_e_dividido_entre_os_temas():
    chamadas = []

    def pagina(termo, tema_id, cursor):
        i = int(cursor or 0)
        chamadas.append(tema_id)
        return [cand(f"https://o/{tema_id}/{i}", nota=0.1)], str(i + 1)

    temas = [busca.Tema(id=t, nome=t, meta=100, termos=["a"], fontes=["openalex"]) for t in ("x", "y", "z")]
    busca.coletar(temas, {"openalex": pagina}, FilaMemoria(), nota_do_metadado, corte=0.5, max_paginas=6,
                  log=lambda *_: None)
    assert chamadas == ["x", "x", "y", "y", "z", "z"]


def test_ollama_que_cai_no_meio_nao_aborta_a_coleta():
    from ingestao.relevancia import ErroRelevancia

    chamadas = []

    def avaliador(tema, candidatos):
        chamadas.append(len(candidatos))
        raise ErroRelevancia("Ollama indisponível")

    fila = FilaMemoria()
    resumo = busca.coletar([tema(meta=3)], {"openalex": paginador([[cand("https://a/1"), cand("https://a/2")]])},
                           fila, avaliador, corte=0.6, log=lambda *_: None)
    assert resumo["novos"] == 2 and chamadas == [2]  # tentou uma vez e seguiu sem avaliador
    assert resumo["por_tema"]["sono"]["candidatos"] == 2


def test_rejeitado_no_download_nao_conta_para_a_meta():
    fila = FilaMemoria()
    fila.inserir([cand("https://a/1"), cand("https://a/2")], "sono")
    fila.salvar_notas([(1, 0.9), (2, 0.9)])
    assert fila.contar("sono", 0.6) == (2, 2)
    fila.marcar(1, "rejeitado", "http_erro")
    assert fila.contar("sono", 0.6) == (2, 1)
