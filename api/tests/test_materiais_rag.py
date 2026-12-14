"""Testes de perguntas sobre o material enviado ([6.4]) usando repositório pgvector em memória.

Cobre:
- Isolamento por estudante em `app.material_trechos` (RLS + filtro `estudante_id`), separado da base de artigos;
- Metadados de arquivo e página em cada trecho;
- Citação `[Fonte: arquivo.pdf, p. N]` conferida pelo verificador de citações (inclusive página errada);
- Porteiro recusando perguntas fora do material (0 chamadas ao LLM);
- Isolamento total entre estudantes (um estudante não enxerga o material de outro);
- Remoção dos trechos da coleção ao apagar o documento;
- Roteamento pela Triagem/Maestro (material enviado vs. base de artigos científicos).
"""

from __future__ import annotations

import math
import re
import unicodedata
from pathlib import Path

from fakes_pg import ConexaoMateriaisPgFake
from langchain_core.documents import Document

from app.modules.agentes import orquestrador, planejador, triagem
from app.modules.agentes.triagem import BASE_ARTIGOS, BASE_MATERIAIS, decidir_base
from app.modules.multimodal.consulta_material import responder_sobre_material
from app.modules.multimodal.leitor_pdf import PaginaPDFExtraida
from app.modules.multimodal.repositorio_materiais import (
    RepositorioMateriaisPgvector,
)
from app.modules.rag.prompts import FRASE_RECUSA
from app.modules.rag.verificador import NOTA_SEM_CITACAO, verificar

FIXTURES_EXTRACAO = Path(__file__).parent / "fixtures" / "extracao"

_TOK = re.compile(r"[a-z0-9]{2,}")
_STOPWORDS = {"de", "da", "do", "das", "dos", "em", "na", "no", "para", "por", "com", "que", "qual", "quais", "como"}


class EmbeddingDeterministico:
    """Embedding lexical L2-normalizado (sem Ollama) para testar distância L2 no repositório pgvector."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def _vetor(self, texto: str) -> list[float]:
        sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
        tokens = [t for t in _TOK.findall(sem_acento) if t not in _STOPWORDS]
        vec = [0.0] * self.dim
        for tok in tokens:
            idx = sum(ord(ch) * (i + 1) for i, ch in enumerate(tok)) % self.dim
            vec[idx] += 1.0
        norma = math.sqrt(sum(v * v for v in vec))
        if norma > 0:
            vec = [v / norma for v in vec]
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vetor(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vetor(text)


def _repo_temporario(_tmp_path: Path | None = None) -> RepositorioMateriaisPgvector:
    return RepositorioMateriaisPgvector(
        conexao=ConexaoMateriaisPgFake(),
        embedding_function=EmbeddingDeterministico(),
    )


# ---------------------------------------------------------------- 1. Coleção e verificador de citações PDF
def test_indice_por_estudante_separado_da_base_de_artigos():
    repo = _repo_temporario()
    paginas = [PaginaPDFExtraida(numero=1, texto="Material particular de estudo")]
    registro = repo.indexar_paginas("est-alice", paginas, documento_id="doc", nome_arquivo="a.pdf")
    assert registro.colecao == "app.material_trechos"
    assert registro.colecao != "rag.chunks"
    assert repo.listar_documentos("est-alice") == ["doc"]
    assert repo.listar_documentos("est-bob") == []


def test_verificador_remove_marcadores_incompletos():
    documento = Document(page_content="Teste", metadata={"arquivo": "a.pdf", "pagina": 3, "chunk_id": 0})
    for marcador in ("[Fonte: a.pdf", "[Fragmento #1", "[Fragmento #]", "[Fonte: ]"):
        texto, relato = verificar(f"Experimente de outro jeito. {marcador}", [documento])
        assert relato.malformada and not relato.citadas
        assert marcador not in texto


def test_verificador_confere_citacao_pdf_com_pagina_certa_e_remove_pagina_errada():
    trechos = [
        Document(
            page_content="Unidade 2: Integrais Triplas e Coordenadas Esféricas.",
            metadata={"arquivo": "ementa_calculo.pdf", "source": "ementa_calculo.pdf", "pagina": 3, "chunk_id": 0},
        )
    ]

    # Citação exata com arquivo e página recebidos -> fica intacta
    ok = "- A Unidade 2 aborda Integrais Triplas [Fonte: ementa_calculo.pdf, p. 3]."
    texto_ok, v_ok = verificar(ok, trechos)
    assert texto_ok == ok
    assert v_ok.citadas == ["ementa_calculo.pdf, p. 3"]
    assert v_ok.fora_do_contexto == []
    assert not v_ok.alterou

    # Página errada (p. 5) ou outro PDF -> removida pelo verificador
    errada = (
        "- Unidade 2 [Fonte: ementa_calculo.pdf, p. 3].\n"
        "- Extra inventado [Fonte: ementa_calculo.pdf, p. 5].\n"
        "- Outro arquivo [Fonte: apostila_fisica.pdf, p. 1]."
    )
    texto_corr, v_corr = verificar(errada, trechos)
    assert "[Fonte: ementa_calculo.pdf, p. 3]" in texto_corr
    assert "p. 5" not in texto_corr
    assert "apostila_fisica.pdf" not in texto_corr
    assert set(v_corr.fora_do_contexto) == {"ementa_calculo.pdf, p. 5", "apostila_fisica.pdf, p. 1"}
    assert v_corr.alterou

    # Sem citação -> acrescenta nota com arquivo e página consultados
    texto_sem, v_sem = verificar("Unidade 2 trata de Integrais Triplas.", trechos)
    assert v_sem.sem_citacao is True
    assert texto_sem.endswith(NOTA_SEM_CITACAO.format(fontes="ementa_calculo.pdf, p. 3"))


# ---------------------------------------------------------------- 2. Critério 1: citação da página certa no PDF
def test_perguntas_sobre_pdf_de_fixture_e_multipagina_citam_pagina_certa(tmp_path):
    repo = _repo_temporario(tmp_path)

    # Indexa a fixture real da [6.1]: ementa_pdf.pdf (pág. 1 com texto, pág. 2 vazia)
    reg_ementa = repo.indexar_pdf("est-alice", FIXTURES_EXTRACAO / "ementa_pdf.pdf", documento_id="doc-ementa")
    assert reg_ementa.colecao == "app.material_trechos"
    assert reg_ementa.paginas_indexadas == 1
    assert reg_ementa.trechos_indexados >= 1

    # Indexa também um PDF de 3 páginas para testar recuperação precisa da página 3 (Unidade 2)
    repo.indexar_paginas(
        "est-alice",
        [
            PaginaPDFExtraida(numero=1, texto="Unidade 1: Limites e Continuidade de Funções."),
            PaginaPDFExtraida(numero=2, texto="Critérios de avaliação e bibliografia básica."),
            PaginaPDFExtraida(numero=3, texto="Unidade 2: Integrais Múltiplas, Jacobiano e Teorema de Green."),
        ],
        documento_id="doc-calculo-3p",
        nome_arquivo="ementa_calculo.pdf",
    )

    # Pergunta 1: sobre a fixture ementa_pdf.pdf (pág. 1)
    def gerador_p1(contexto: str, pergunta: str) -> str:
        assert "ementa_pdf.pdf, p. 1" in contexto
        return "Na avaliação P2 de Física I cai Dinâmica e Conservação de Energia [Fonte: ementa_pdf.pdf, p. 1]."

    res_fix = responder_sobre_material(
        "est-alice",
        "O que cai na avaliação P2 de Física I?",
        repositorio=repo,
        gerador=gerador_p1,
        corte_tau=1.8,
    )
    assert not res_fix.barrada_pelo_porteiro
    assert "[Fonte: ementa_pdf.pdf, p. 1]" in res_fix.resposta
    assert res_fix.verificacao["citadas"] == ["ementa_pdf.pdf, p. 1"]
    assert res_fix.verificacao["fora_do_contexto"] == []

    # Pergunta 2: sobre a Unidade 2 na página 3
    def gerador_u2(contexto: str, pergunta: str) -> str:
        assert "ementa_calculo.pdf, p. 3" in contexto
        return "Os tópicos da Unidade 2 são Integrais Múltiplas, Jacobiano e Teorema de Green [Fonte: ementa_calculo.pdf, p. 3]."

    res_u2 = responder_sobre_material(
        "est-alice",
        "Quais tópicos da unidade 2 de Jacobiano e Teorema de Green?",
        repositorio=repo,
        gerador=gerador_u2,
        corte_tau=1.8,
        k=2,
    )
    assert not res_u2.barrada_pelo_porteiro
    assert res_u2.trechos[0].metadata["pagina"] == 3
    assert res_u2.trechos[0].metadata["arquivo"] == "ementa_calculo.pdf"
    assert "[Fonte: ementa_calculo.pdf, p. 3]" in res_u2.resposta
    assert res_u2.verificacao["citadas"] == ["ementa_calculo.pdf, p. 3"]


# ---------------------------------------------------------------- 3. Critério 2: pergunta fora do material recusada pelo porteiro
def test_pergunta_fora_do_material_e_recusada_pelo_porteiro_sem_chamar_llm(tmp_path):
    repo = _repo_temporario(tmp_path)
    repo.indexar_pdf("est-alice", FIXTURES_EXTRACAO / "ementa_pdf.pdf", documento_id="doc-ementa")

    chamadas_llm = 0

    def gerador_nao_deve_rodar(contexto: str, pergunta: str) -> str:
        nonlocal chamadas_llm
        chamadas_llm += 1
        return "não deveria gerar"

    # Consulta sem qualquer sobreposição com o PDF -> distância L2 = 2.0 (> tau 1.5)
    res = responder_sobre_material(
        "est-alice",
        "Qual a receita tradicional de bolo de cenoura com chocolate?",
        repositorio=repo,
        gerador=gerador_nao_deve_rodar,
        corte_tau=1.5,
    )
    assert res.barrada_pelo_porteiro is True
    assert res.resposta == FRASE_RECUSA
    assert res.chamadas_llm == 0
    assert chamadas_llm == 0
    assert res.d1 is not None and res.d1 > 1.5


# ---------------------------------------------------------------- 4. Critério 3: isolamento entre estudantes + deleção
def test_estudante_nao_enxerga_material_de_outro_e_apagar_remove_trechos(tmp_path):
    repo = _repo_temporario(tmp_path)
    repo.indexar_pdf("est-alice", FIXTURES_EXTRACAO / "ementa_pdf.pdf", documento_id="doc-alice-ementa")
    repo.indexar_pdf("est-bob", FIXTURES_EXTRACAO / "cronograma_pdf.pdf", documento_id="doc-bob-crono")

    # Alice só vê ementa_pdf.pdf; Bob só vê cronograma_pdf.pdf; Charlie não vê nada
    assert repo.listar_documentos("est-alice") == ["doc-alice-ementa"]
    assert repo.listar_documentos("est-bob") == ["doc-bob-crono"]
    assert repo.listar_documentos("est-charlie") == []

    # Bob pergunta sobre Física I (que só existe na coleção de Alice) -> não retorna nada de Alice
    pares_bob = repo.buscar("est-bob", "Dinâmica e Conservação de Energia Física I")
    assert all(d.metadata["estudante_id"] == "est-bob" for d, _ in pares_bob)
    assert all(d.metadata["arquivo"] != "ementa_pdf.pdf" for d, _ in pares_bob)

    res_bob = responder_sobre_material(
        "est-bob",
        "Dinâmica e Conservação de Energia Física I",
        repositorio=repo,
        gerador=lambda _c, _q: "não deveria gerar",
        corte_tau=1.5,
    )
    assert res_bob.barrada_pelo_porteiro is True
    assert res_bob.chamadas_llm == 0

    # Charlie (sem materiais) também é recusado sem chamar LLM
    res_charlie = responder_sobre_material(
        "est-charlie",
        "O que cai na prova de Cálculo II?",
        repositorio=repo,
        gerador=lambda _c, _q: "não deveria gerar",
    )
    assert res_charlie.barrada_pelo_porteiro is True
    assert res_charlie.resposta == FRASE_RECUSA

    # Apagar o documento de Alice remove todos os trechos da coleção de Alice, sem afetar Bob
    removidos = repo.apagar_documento("est-alice", "doc-alice-ementa")
    assert removidos >= 1
    assert repo.contar_trechos("est-alice") == 0
    assert repo.listar_documentos("est-alice") == []
    assert repo.contar_trechos("est-bob") >= 1

    res_pos_delete = responder_sobre_material(
        "est-alice",
        "O que cai na P2 de Cálculo II?",
        repositorio=repo,
        gerador=lambda _c, _q: "não deveria gerar",
    )
    assert res_pos_delete.barrada_pelo_porteiro is True
    assert res_pos_delete.chamadas_llm == 0


# ---------------------------------------------------------------- 5. Roteamento Triagem / Maestro
def test_triagem_e_orquestrador_roteiam_entre_materiais_e_artigos(tmp_path, monkeypatch):
    assert decidir_base("O que cai na P1 de Cálculo?", possui_materiais=True) == BASE_MATERIAIS
    assert decidir_base("Quais tópicos da unidade 2 do meu PDF?", possui_materiais=True) == BASE_MATERIAIS
    assert decidir_base("Como usar Pomodoro e active recall para melhorar o foco?", possui_materiais=True) == BASE_ARTIGOS
    assert decidir_base("O que cai na P1?", possui_materiais=False) == BASE_ARTIGOS

    repo = _repo_temporario(tmp_path)
    repo.indexar_pdf("est-alice", FIXTURES_EXTRACAO / "cronograma_pdf.pdf", documento_id="doc-crono")

    # 1) Pergunta sobre o material -> orquestrador vai para coleção de est-alice (não toca base de artigos)
    res_mat = orquestrador.responder(
        "Quando é a entrega do Projeto API REST no cronograma?",
        estudante_id="est-alice",
        repositorio_materiais=repo,
        gerador_material=lambda ctx, q: "A entrega do Projeto API REST é em 06/12/2026 [Fonte: cronograma_pdf.pdf, p. 1].",
        corte_tau_material=1.8,
        responder_material=responder_sobre_material,
    )
    assert res_mat.pipeline == "materiais"
    assert res_mat.rastro[0].agente == "Triagem"
    assert "materiais" in res_mat.rastro[0].acao
    assert "[Fonte: cronograma_pdf.pdf, p. 1]" in res_mat.resposta

    # 2) Pergunta sobre técnica de estudo -> orquestrador segue para a base de artigos científicos
    doc_artigo = Document(
        page_content="A técnica Pomodoro usa blocos de 25 minutos com pausas de 5 minutos.",
        metadata={"source": "../api/data/artigo_10_pomodoro.txt", "chunk_id": 0},
    )
    monkeypatch.setattr(
        planejador.AgentePlanejador,
        "verificar_escopo",
        lambda self, q: planejador.Escopo(trechos=[doc_artigo], d1=0.45, barrada=False),
    )
    monkeypatch.setattr(
        triagem.AgenteTriagem,
        "diagnosticar",
        lambda self, q: triagem.Diagnostico(
            problema_principal="foco_e_distracao",
            objetivo="usar Pomodoro",
            tipo_resposta="explicacao",
            consultas=[],
        ),
    )
    monkeypatch.setattr(
        planejador.AgentePlanejador,
        "reunir_evidencias",
        lambda self, trechos, diag: trechos,
    )
    monkeypatch.setattr(
        planejador.AgentePlanejador,
        "responder",
        lambda self, q, trechos, diag: "Use blocos de 25 min [Fonte: artigo_10_pomodoro.txt].",
    )

    res_art = orquestrador.responder(
        "Como funciona a técnica Pomodoro para melhorar o foco?",
        estudante_id="est-alice",
        repositorio_materiais=repo,
        responder_material=responder_sobre_material,
    )
    assert res_art.pipeline == "agentes"
    assert "[Fonte: artigo_10_pomodoro.txt]" in res_art.resposta


def test_indice_preserva_integralmente_identificadores_de_estudantes():
    repo = _repo_temporario()
    ids = ["ana.silva", "ana_silva", "ana silva", "a" * 70 + "1", "a" * 70 + "2"]
    for estudante in ids:
        paginas = [PaginaPDFExtraida(numero=1, texto=f"Material de {estudante}")]
        repo.indexar_paginas(estudante, paginas, documento_id="doc", nome_arquivo="a.pdf")
    for estudante in ids:
        assert repo.listar_documentos(estudante) == ["doc"]
        trechos = repo.buscar(estudante, "material")
        assert [doc.page_content for doc, _ in trechos] == [f"Material de {estudante}"]


def test_estudantes_com_ids_que_colidiam_nao_veem_nem_apagam_material_um_do_outro(tmp_path):
    repo = _repo_temporario(tmp_path)
    paginas = [PaginaPDFExtraida(numero=1, texto="Conteudo secreto sobre integrais triplas.")]
    ids = ["ana.silva", "ana_silva", "x" * 70 + "A", "x" * 70 + "B"]
    for i in ids:
        assert repo.contar_trechos(i) == 0
    repo.indexar_paginas("ana.silva", paginas, documento_id="doc-1", nome_arquivo="a.pdf")
    for outro in ids[1:]:
        assert repo.contar_trechos(outro) == 0
        assert repo.listar_documentos(outro) == []
        assert repo.buscar(outro, "integrais") == []
        assert repo.apagar_documento(outro, "doc-1") == 0
    assert repo.listar_documentos("ana.silva") == ["doc-1"]
    # mesmo documento_id em outro estudante não apaga o do primeiro
    repo.indexar_paginas("ana_silva", paginas, documento_id="doc-1", nome_arquivo="a.pdf")
    assert repo.apagar_documento("ana_silva", "doc-1") >= 1
    assert repo.contar_trechos("ana.silva") >= 1


def test_contexto_do_gerador_padrao_e_envolvido_uma_unica_vez(monkeypatch):
    from app.modules.multimodal import consulta_material as cm

    capturado = {}

    class Modelo:
        def invoke(self, mensagens):
            capturado["texto"] = mensagens[1].content
            return type("R", (), {"content": "ok"})()

    monkeypatch.setattr(cm.llm, "gerador", lambda: Modelo())
    cm.gerar_resposta_material(cm.envolver_user_input("trecho"), "pergunta?")
    contexto = capturado["texto"].split("PERGUNTA DO ESTUDANTE")[0]
    assert contexto.count("<user_input>") == 1
