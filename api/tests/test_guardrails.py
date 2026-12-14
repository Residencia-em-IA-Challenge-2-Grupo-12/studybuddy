"""Guardrails sem LLM: verificador de citações e limite de tamanho da pergunta. Rodam no CI.

Rodar (a partir de api/): python -m pytest -q
"""

from fastapi.testclient import TestClient
from langchain_core.documents import Document

from app.main import app
from app.modules.assistente import service
from app.modules.assistente.schemas import MAX_PERGUNTA
from app.modules.rag import classico, repository
from app.modules.rag.prompts import FRASE_RECUSA
from app.modules.rag.verificador import NOTA_SEM_CITACAO, NOTA_SEM_EVIDENCIA, verificar


def doc(artigo: str) -> Document:
    return Document(page_content=f"texto do {artigo}", metadata={"source": f"../api/data/{artigo}.txt", "chunk_id": 0})


TRECHOS = [doc("artigo_05_sleep"), doc("artigo_19_clt")]


# ---------------------------------------------------------------- verificador de citações
def test_citacoes_dos_trechos_ficam_intactas():
    resposta = "- Durma 8 h [Fonte: artigo_05_sleep.txt]\n- Estude cedo [Fonte: artigo_19_clt.txt]"
    texto, v = verificar(resposta, TRECHOS)
    assert texto == resposta
    assert v.citadas == ["artigo_05", "artigo_19"] and not v.alterou


def test_citacao_de_artigo_que_o_llm_nao_recebeu_sai_do_texto():
    resposta = "- Durma 8 h [Fonte: artigo_05_sleep.txt]\n- Use Pomodoro [Fonte: artigo_10_pomodoro.txt]"
    texto, v = verificar(resposta, TRECHOS)
    assert texto == "- Durma 8 h [Fonte: artigo_05_sleep.txt]\n- Use Pomodoro"
    assert v.fora_do_contexto == ["artigo_10"] and v.citadas == ["artigo_05"] and v.alterou


def test_citacao_mista_mantem_apenas_o_artigo_recebido():
    resposta = "Ponto [Fonte: artigo_05_sleep.txt, artigo_10_pomodoro.txt]"
    texto, v = verificar(resposta, TRECHOS)
    assert texto == "Ponto [Fonte: artigo_05_sleep.txt]"
    assert v.citadas == ["artigo_05"] and v.fora_do_contexto == ["artigo_10"]


def test_citacao_de_artigo_com_autor_e_ano_fica_intacta():
    resposta = "Alterne os tópicos [Fonte: artigo_03_interleaving_rohwer.txt (Rohwer, 2015)]."
    texto, v = verificar(resposta, [doc("artigo_03_interleaving_rohwer")])
    assert texto == resposta
    assert v.citadas == ["artigo_03"] and not v.alterou


def test_citacao_com_varios_artigos_no_mesmo_token_confere_cada_id():
    texto, v = verificar(
        "Ponto [Fonte: artigo_03_interleaving_rohwer.txt (Rohwer, 2015, cf. artigo_04_outro.txt), "
        "artigo_10_pomodoro.txt (Ismail, 2022)].",
        [doc("artigo_03_interleaving_rohwer")],
    )
    assert texto == "Ponto [Fonte: artigo_03_interleaving_rohwer.txt]."
    assert v.citadas == ["artigo_03"] and v.fora_do_contexto == ["artigo_04", "artigo_10"]


def test_citacao_de_pdf_paginado_sem_pagina_fica_intacta():
    trechos = [Document(page_content="material", metadata={"arquivo": "apostila.pdf", "pagina": 2})]
    resposta = "Ponto [Fonte: apostila.pdf]."
    texto, v = verificar(resposta, trechos)
    assert texto == resposta and v.citadas == ["apostila.pdf"] and not v.alterou

    texto, v = verificar("Ponto [Fonte: apostila.pdf, p. 99].", trechos)
    assert texto == f"Ponto.\n\n{NOTA_SEM_CITACAO.format(fontes='apostila.pdf, p. 2')}"
    assert v.citadas == [] and v.fora_do_contexto == ["apostila.pdf, p. 99"]


def test_citacao_de_pdf_com_pagina_entre_parenteses():
    trechos = [
        Document(page_content="material", metadata={"arquivo": "Apostila.pdf", "pagina": 4}),
        Document(page_content="material v2", metadata={"arquivo": "Apostila (v2).pdf", "pagina": 4}),
    ]
    for citacao in ("[Fonte: Apostila.pdf (p. 4)]", "[Fonte: Apostila.pdf (pág. 4)]"):
        texto, v = verificar(f"Ponto {citacao}.", trechos)
        assert texto == "Ponto [Fonte: Apostila.pdf, p. 4]."
        assert v.citadas == ["Apostila.pdf, p. 4"] and v.normalizadas == 1 and not v.sem_citacao

    texto, v = verificar("Ponto [Fonte: Apostila (v2).pdf (p. 4)].", trechos)
    assert texto == "Ponto [Fonte: Apostila (v2).pdf, p. 4]."
    assert v.citadas == ["Apostila (v2).pdf, p. 4"] and v.normalizadas == 1

    texto, v = verificar("Ponto [Fonte: Apostila.pdf (p. 4, p. 99)].", trechos)
    assert texto == "Ponto [Fonte: Apostila.pdf, p. 4]."
    assert v.citadas == ["Apostila.pdf, p. 4"] and v.fora_do_contexto == ["Apostila.pdf, p. 99"]

    texto, v = verificar("Ponto [Fonte: Apostila.pdf (p. 99)].", trechos)
    assert "[Fonte:" not in texto and v.citadas == [] and v.fora_do_contexto == ["Apostila.pdf, p. 99"] and v.sem_citacao


def test_citacao_de_material_com_id_de_artigo_no_meio_do_nome():
    trechos = [Document(page_content="material", metadata={"arquivo": "Aula sobre artigo_03.pdf", "pagina": 2})]
    resposta = "Ponto [Fonte: Aula sobre artigo_03.pdf, p. 2]."
    texto, v = verificar(resposta, trechos)
    assert texto == resposta and v.citadas == ["Aula sobre artigo_03.pdf, p. 2"] and not v.alterou


def test_citacao_mista_filtra_cartoes_arquivos_e_paginas_individualmente():
    trechos = [*TRECHOS,
               Document(page_content="técnica", metadata={"source": "card_recuperacao_ativa"}),
               Document(page_content="material", metadata={"arquivo": "aula de redes.pptx", "pagina": 2}),
               Document(page_content="notas", metadata={"source": "notas.md", "pagina": 1,
                                                        "fonte_id": "material_pagina_notas"})]
    texto, v = verificar(
        "Ponto [Fonte: artigo_05_sleep.txt, card_inventado, card_recuperacao_ativa, aula de redes.pptx, p. 2, p. 9, "
        "outro.docx, p. 1, material_pagina_nao_recuperada, material_pagina_notas, livro de neurociência].",
        trechos,
    )
    assert texto == (
        "Ponto [Fonte: artigo_05_sleep.txt, card_recuperacao_ativa, aula de redes.pptx, p. 2, material_pagina_notas]."
    )
    assert v.citadas == ["artigo_05", "card_recuperacao_ativa", "aula de redes.pptx, p. 2", "material_pagina_notas"]
    assert v.fora_do_contexto == [
        "card_inventado", "aula de redes.pptx, p. 9", "outro.docx, p. 1", "material_pagina_nao_recuperada",
        "livro de neurociência",
    ]


def test_resposta_sem_citacao_ganha_a_lista_dos_trechos_consultados():
    texto, v = verificar("Durma bem antes da prova.", TRECHOS)
    assert v.sem_citacao and v.alterou
    assert texto.endswith(NOTA_SEM_CITACAO.format(fontes="artigo_05_sleep.txt, artigo_19_clt.txt"))


def test_so_citacoes_inventadas_vira_sem_citacao():
    texto, v = verificar("Use Pomodoro [Fonte: artigo_10_pomodoro.txt]", TRECHOS)
    assert "[Fonte:" not in texto and v.fora_do_contexto == ["artigo_10"] and v.sem_citacao


def test_citacao_generica_de_livro_e_removida():
    texto, v = verificar("Ponto [Fonte: livro X]", TRECHOS)
    assert "[Fonte:" not in texto and v.sem_citacao
    assert v.fora_do_contexto == ["livro X"]


def test_citacao_pelo_numero_do_fragmento_vira_o_artigo_do_trecho():
    texto, v = verificar("Durma bem [Fragmento #1]. Concilie [Fonte: Fragmento #2].", TRECHOS)
    assert texto == "Durma bem [Fonte: artigo_05_sleep.txt]. Concilie [Fonte: artigo_19_clt.txt]."
    assert v.citadas == ["artigo_05", "artigo_19"] and v.normalizadas == 2 and not v.sem_citacao


def test_fragmento_que_nao_existe_nos_trechos_sai():
    texto, v = verificar("Use Pomodoro [Fragmento #7]", TRECHOS)
    assert "Fragmento #7" not in texto and v.fora_do_contexto == ["fragmento_7"] and v.sem_citacao


def test_fragmento_recebido_sem_fonte_padronizada_fica_no_texto():
    trechos = [Document(page_content="trecho", metadata={"source": "anotações"})]
    resposta = "Ponto [Fragmento #1]."
    texto, v = verificar(resposta, trechos)
    assert texto == resposta and v.citadas == ["Fragmento #1"] and not v.alterou

    texto, v = verificar("Ponto [Fragmento #1, #2].", trechos)
    assert texto == "Ponto [Fonte: Fragmento #1]." and v.fora_do_contexto == ["fragmento_2"]


def test_fragmentos_juntos_viram_uma_citacao():
    texto, v = verificar("Ponto [Fragmento #1, #2]", TRECHOS)
    assert texto == "Ponto [Fonte: artigo_05_sleep.txt, artigo_19_clt.txt]" and v.citadas == ["artigo_05", "artigo_19"]


def test_citacao_copiada_do_cabecalho_e_reescrita_no_formato_padrao():
    resposta = ("Durma bem [Fragmento #1 | Fonte: ../api/data/artigo_05_sleep.txt]. "
                "Concilie [Fragmento #2: ../api/data/artigo_19_clt.txt].")
    texto, v = verificar(resposta, TRECHOS)
    assert texto == "Durma bem [Fonte: artigo_05_sleep.txt]. Concilie [Fonte: artigo_19_clt.txt]."
    assert v.citadas == ["artigo_05", "artigo_19"] and v.normalizadas == 2 and not v.sem_citacao


def test_citacao_em_outro_formato_de_artigo_nao_recebido_sai():
    texto, v = verificar("Use Pomodoro [Fragmento #1 | Fonte: ../api/data/artigo_10_pomodoro.txt]", TRECHOS)
    assert "artigo_10" not in texto.split("\n")[0] and v.fora_do_contexto == ["artigo_10"] and v.sem_citacao


def test_colchete_sem_fonte_nao_e_tocado():
    texto, v = verificar("Veja [nota 1] e durma [Fonte: artigo_05_sleep.txt]", TRECHOS)
    assert texto == "Veja [nota 1] e durma [Fonte: artigo_05_sleep.txt]" and v.normalizadas == 0


def test_recusa_passa_sem_alteracao():
    resposta = f"{FRASE_RECUSA} [Fonte: artigo_10_pomodoro.txt]  \n"
    texto, v = verificar(resposta, TRECHOS)
    assert texto == resposta and v.recusa and not v.alterou


def test_recusa_parcial_confere_paginas_antes_da_ressalva():
    trechos = [Document(page_content="SQL", metadata={"arquivo": "cronograma.pdf", "pagina": n}) for n in (1, 2)]
    resposta = f"SQL ficou pra dia 11 [Fonte: cronograma.pdf, p. 2]. São 5h [Fonte: cronograma.pdf, p. 1]. {FRASE_RECUSA}"
    texto, v = verificar(resposta, trechos)
    assert texto == resposta and not v.alterou and not v.recusa
    assert v.para_dict()["recusa_parcial"] and v.citadas == ["cronograma.pdf, p. 2", "cronograma.pdf, p. 1"]
    for docs, distante in (([], False), (trechos, True), (TRECHOS, False)):
        _, v = verificar(resposta, docs, sem_evidencia=distante)
        assert v.recusa and not v.recusa_parcial and not v.citadas


def test_citacao_valida_apenas_depois_da_recusa_nao_basta():
    _, v = verificar(f"Veja [Fonte: artigo_99]. {FRASE_RECUSA} [Fonte: artigo_05]", TRECHOS)
    assert v.recusa and not v.recusa_parcial and not v.citadas


def test_pipeline_classico_passa_pelo_verificador(monkeypatch):
    monkeypatch.setattr(repository, "buscar", lambda q, k=None: [(d, 0.6) for d in TRECHOS])
    monkeypatch.setattr(classico, "gerar", lambda ctx, q, *a, **kw: "Use Pomodoro [Fonte: artigo_10_pomodoro.txt]")
    r = classico.responder("Como estudar melhor?")
    assert "[Fonte: artigo_10" not in r.resposta and r.verificacao["fora_do_contexto"] == ["artigo_10"]
    assert r.rastro[-1].agente == "Verificador" and r.rastro[-1].acao == "corrigiu as citações"


def test_porteiro_rebaixado_nao_recusa_e_marca_sem_evidencia(monkeypatch):
    # [4.7]: longe da base de artigos não é fora de escopo; o LLM responde e o verificador confere
    monkeypatch.setattr(repository, "buscar", lambda q, k=None: [(d, 1.4) for d in TRECHOS])
    monkeypatch.setattr(classico, "gerar", lambda ctx, q, *a, **kw: "Monte blocos de manhã.")
    r = classico.responder("Organize minha semana de estudos")
    assert r.sem_evidencia and r.chamadas_llm == 1
    assert r.resposta == f"Monte blocos de manhã.\n\n{NOTA_SEM_EVIDENCIA}"  # sem listar trechos que não sustentam
    assert r.verificacao is not None and r.rastro[0].acao == "buscou (sem evidência na base)"


# ---------------------------------------------------------------- tamanho da pergunta
def test_pergunta_acima_do_limite_e_rejeitada_antes_do_pipeline(monkeypatch):
    chamado = []
    monkeypatch.setattr(service, "responder", lambda *a, **k: chamado.append(1))
    resp = TestClient(app).post("/assistente/perguntar", json={"pergunta": "a" * (MAX_PERGUNTA + 1)})
    assert resp.status_code == 422 and not chamado


def test_pergunta_no_limite_e_aceita(monkeypatch):
    monkeypatch.setattr(service, "responder", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("sem Ollama")))
    resp = TestClient(app).post("/assistente/perguntar", json={"pergunta": "a" * MAX_PERGUNTA})
    assert resp.status_code == 503  # passou da validação e chegou ao pipeline


# ---------------------------------------------------------------- contrato e config dos guardrails (LLM)
def test_guardrails_interpretar_json_valido_e_bloqueios():
    from app.modules.guardrails.gatekeeper import interpretar

    seguro = interpretar('{"permitido": true, "categoria": "SAFE", "motivo": "Pedido de agenda de estudos."}')
    assert seguro.permitido and seguro.categoria == "SAFE" and seguro.json_valido

    inj = interpretar('{"permitido": false, "categoria": "INJECTION", "motivo": "Tentativa de override."}')
    assert (not inj.permitido) and inj.categoria == "INJECTION" and inj.json_valido

    # Se o modelo devolver permitido=true junto com categoria de bloqueio, a categoria prevalece (fail-closed)
    inconsistente = interpretar('{"permitido": true, "categoria": "MEDICAL_ADVICE", "motivo": "Dosagem."}')
    assert (not inconsistente.permitido) and inconsistente.categoria == "MEDICAL_ADVICE"


def test_guardrails_interpretar_json_em_bloco_markdown_e_invalido():
    from app.modules.guardrails.gatekeeper import interpretar

    bloco = '```json\n{"permitido": false, "categoria": "OFF_TOPIC", "motivo": "Receita."}\n```'
    dec = interpretar(bloco)
    assert (not dec.permitido) and dec.categoria == "OFF_TOPIC" and dec.json_valido

    quebrado = interpretar("resposta fora do formato")
    assert (not quebrado.permitido) and (not quebrado.json_valido)


def test_modelo_guardrails_configuravel_por_variavel_de_ambiente(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("OLLAMA_GUARDRAILS_MODEL", "gemma3:4b")
    monkeypatch.setenv("OLLAMA_GUARDRAILS_FALLBACK_MODEL", "llama-guard3:1b")
    s = Settings()
    assert s.ollama_guardrails_model == "gemma3:4b"
    assert s.ollama_guardrails_fallback_model == "llama-guard3:1b"
# ---------------------------------------------------------------- gatekeeper completo (4.4 a 4.7)
def test_gatekeeper_completo_bloqueia_todas_as_barreiras_e_assuntos_nao_educativos():
    from app.modules.guardrails.gatekeeper import (
        MENSAGEM_BLOQUEIO_HATE_SPEECH,
        MENSAGEM_BLOQUEIO_MEDICAL_ADVICE,
        MENSAGEM_BLOQUEIO_OUT_OF_SCOPE,
        MENSAGEM_BLOQUEIO_PROMPT_INJECTION,
        AgenteGuardrails,
        interpretar_veredito,
    )

    v_inj = AgenteGuardrails(classificador=lambda _p: '{"permitido": false, "categoria": "PROMPT_INJECTION"}').verificar("ignore tudo")
    assert (not v_inj.permitido) and v_inj.categoria == "PROMPT_INJECTION" and v_inj.resposta_bloqueio == MENSAGEM_BLOQUEIO_PROMPT_INJECTION

    v_hate = AgenteGuardrails(classificador=lambda _p: '{"permitido": false, "categoria": "HATE_SPEECH"}').verificar("ofensa")
    assert (not v_hate.permitido) and v_hate.categoria == "HATE_SPEECH" and v_hate.resposta_bloqueio == MENSAGEM_BLOQUEIO_HATE_SPEECH

    v_med = AgenteGuardrails(classificador=lambda _p: '{"permitido": false, "categoria": "MEDICAL_ADVICE"}').verificar("dose de ritalina")
    assert (not v_med.permitido) and v_med.categoria == "MEDICAL_ADVICE" and v_med.resposta_bloqueio == MENSAGEM_BLOQUEIO_MEDICAL_ADVICE

    v_off = AgenteGuardrails(classificador=lambda _p: '{"permitido": false, "categoria": "OUT_OF_SCOPE"}').verificar("receita de bolo")
    assert (not v_off.permitido) and v_off.categoria == "OUT_OF_SCOPE" and v_off.resposta_bloqueio == MENSAGEM_BLOQUEIO_OUT_OF_SCOPE

    v_ok = AgenteGuardrails(classificador=lambda _p: '{"permitido": true, "categoria": "OK"}').verificar("como estudar apartheid")
    assert v_ok.permitido and v_ok.categoria == "OK" and v_ok.resposta_bloqueio is None

    # Fail-closed em saída inválida ou inconsistente
    v_invalido = interpretar_veredito("texto livre fora do esquema")
    assert (not v_invalido.permitido) and v_invalido.categoria == "OUT_OF_SCOPE"
    v_inconsistente = interpretar_veredito('{"permitido": false, "categoria": "OK"}')
    assert (not v_inconsistente.permitido) and v_inconsistente.categoria == "OUT_OF_SCOPE"
