"""Testes de formatos adicionais de materiais (DOCX/PPTX sem macros, TXT/MD e áudio) + segurança."""

from __future__ import annotations

import io
import wave
import zipfile

import pytest
from fakes_pg import ConexaoMateriaisPgFake
from langchain_core.documents import Document

from app.modules.agentes.contratos import DocumentoEnviado
from app.modules.multimodal.consulta_material import responder_sobre_material
from app.modules.multimodal.guardrails_arquivo import ArquivoBloqueadoError, validar_arquivo
from app.modules.multimodal.leitor_documentos import ler_documento_material
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector
from app.modules.rag.verificador import verificar


def _criar_docx(paragrafos: list[str], *, com_macro: bool = False) -> bytes:
    buf = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    corpo = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragrafos)
    doc_xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{ns}"><w:body>{corpo}</w:body></w:document>'
    ct = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Override PartName="/word/document.xml" '
        f'ContentType="application/vnd.{"ms-word.document.macroEnabled.main+xml" if com_macro else "openxmlformats-officedocument.wordprocessingml.document.main+xml"}"/>'
        "</Types>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct)
        zf.writestr("word/document.xml", doc_xml)
        if com_macro:
            zf.writestr("word/vbaProject.bin", b"VBA_MACRO_PAYLOAD")
    return buf.getvalue()


def _criar_pptx(slides: list[list[str]], *, com_macro: bool = False) -> bytes:
    buf = io.BytesIO()
    ns_a = "http://schemas.openxmlformats.org/drawingml/2006/main"
    ns_p = "http://schemas.openxmlformats.org/presentationml/2006/main"
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{ns_p}"/>')
        for idx, linhas in enumerate(slides, start=1):
            ps = "".join(f"<a:p><a:r><a:t>{l}</a:t></a:r></a:p>" for l in linhas)
            slide_xml = f'<p:sld xmlns:p="{ns_p}" xmlns:a="{ns_a}"><p:cSld><p:spTree>{ps}</p:spTree></p:cSld></p:sld>'
            zf.writestr(f"ppt/slides/slide{idx}.xml", slide_xml)
        if com_macro:
            zf.writestr("ppt/vbaProject.bin", b"VBA_MACRO_PAYLOAD")
    return buf.getvalue()


def _criar_wav(duracao_s: float = 1.0, taxa: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taxa)
        w.writeframes(b"\x00\x00" * int(duracao_s * taxa))
    return buf.getvalue()


def test_docx_e_pptx_limpos_sao_lidos_mas_versoes_com_macro_sao_bloqueadas():
    docx_limpo = _criar_docx(["Ementa de Cálculo II", "Prova P2 em 03/12/2026"])
    lido_docx = ler_documento_material(docx_limpo, nome_arquivo="ementa.docx")
    assert lido_docx.tipo == "docx"
    assert len(lido_docx.paginas) == 1
    assert "Prova P2 em 03/12/2026" in lido_docx.paginas[0].texto

    pptx_limpo = _criar_pptx([["Aula 1: Redes TCP/IP"], ["Aula 2: Roteamento OSPF e BGP"]])
    lido_pptx = ler_documento_material(pptx_limpo, nome_arquivo="aula_redes.pptx")
    assert lido_pptx.tipo == "pptx"
    assert len(lido_pptx.paginas) == 2
    assert lido_pptx.paginas[1].numero == 2
    assert "OSPF e BGP" in lido_pptx.paginas[1].texto

    # DOCX/PPTX com vbaProject.bin (macro) -> bloqueado!
    with pytest.raises(ArquivoBloqueadoError, match="macros"):
        ler_documento_material(_criar_docx(["Texto"], com_macro=True), nome_arquivo="malicioso.docm")

    with pytest.raises(ArquivoBloqueadoError, match="macros"):
        ler_documento_material(_criar_pptx([["Slide"]], com_macro=True), nome_arquivo="malicioso.pptm")

    # ZIP com path traversal -> bloqueado!
    buf_trav = io.BytesIO()
    with zipfile.ZipFile(buf_trav, "w") as zf:
        zf.writestr("../fora.txt", "ataque")
    with pytest.raises(ArquivoBloqueadoError, match="path traversal"):
        validar_arquivo(buf_trav.getvalue())


def test_texto_utf8_e_audio_wav_validados_com_limites():
    md = b"# Resumo de Sistemas Operacionais\nEscalonamento Round-Robin e paginacao."
    lido_md = ler_documento_material(md, nome_arquivo="resumo.md")
    assert lido_md.tipo == "texto"
    assert "Round-Robin" in lido_md.paginas[0].texto

    # Texto puro disfarçado quando se exige PDF continua sendo barrado
    with pytest.raises(ArquivoBloqueadoError):
        validar_arquivo(md, tipo_esperado="pdf")

    # WAV curto aceito; WAV acima do limite de duração barrado
    wav_ok = _criar_wav(duracao_s=1.0)
    rel = validar_arquivo(wav_ok, tipo_esperado="audio", max_audio_segundos=60)
    assert rel.tipo == "audio" and rel.formato == "wav" and rel.duracao_s == 1.0

    wav_longo = _criar_wav(duracao_s=5.0)
    with pytest.raises(ArquivoBloqueadoError, match="duração máxima"):
        validar_arquivo(wav_longo, tipo_esperado="audio", max_audio_segundos=2)

    # Contrato DocumentoEnviado aceita os novos tipos
    assert DocumentoEnviado(
        id="d-docx", estudante_id="est-1", tipo="docx", nome_arquivo="ementa.docx", hash="12345678"
    ).tipo == "docx"
    assert DocumentoEnviado(
        id="d-pptx", estudante_id="est-1", tipo="pptx", nome_arquivo="slides.pptx", paginas=2, hash="12345678"
    ).paginas == 2


def test_repositorio_vetorial_e_verificador_funcionam_com_pptx_docx_e_markdown():
    class EmbFixo:
        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    repo = RepositorioMateriaisPgvector(
        conexao=ConexaoMateriaisPgFake(),
        embedding_function=EmbFixo(),
    )
    pptx = _criar_pptx([["Capa da Disciplina de Redes"], ["Roteamento OSPF e BGP caem na P2."]])
    reg = repo.indexar_arquivo("est-multi", pptx, documento_id="doc-slides", nome_arquivo="aula_redes.pptx")
    assert reg.paginas_indexadas == 2

    res = responder_sobre_material(
        "est-multi",
        "O que cai na P2 de Redes nos slides?",
        repositorio=repo,
        gerador=lambda ctx, q: "Roteamento OSPF e BGP caem na P2 [Fonte: aula_redes.pptx, p. 2].",
        corte_tau=1.5,
    )
    assert "[Fonte: aula_redes.pptx, p. 2]" in res.resposta
    assert res.verificacao["citadas"] == ["aula_redes.pptx, p. 2"]

    # Página inexistente em PPTX é removida pelo verificador
    trecho = [Document(page_content="texto", metadata={"arquivo": "aula_redes.pptx", "pagina": 2})]
    txt, v = verificar("Ponto [Fonte: aula_redes.pptx, p. 9]", trecho)
    assert "p. 9" not in txt and v.fora_do_contexto == ["aula_redes.pptx, p. 9"]
