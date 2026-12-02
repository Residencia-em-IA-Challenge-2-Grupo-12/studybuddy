"""Testes dos contratos de extração ([6.1]), fixtures e ExtratorFake. Sem LLM: rodam no CI."""

from __future__ import annotations

import hashlib
import json
from datetime import date, time
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.modules.agentes.contratos import (
    DocumentoEnviado,
    Evidencia,
    Janela,
    JanelaExtraida,
    Material,
    MaterialExtraido,
    ResultadoExtracao,
    esquema,
)
from app.modules.multimodal.fake import ExtratorFake

FIXTURES_EXTRACAO = Path(__file__).parent / "fixtures" / "extracao"
FIXTURES_OBRIGATORIAS = ("ementa_pdf", "cronograma_pdf", "quadro_horarios", "calendario_provas")


def test_documento_enviado_valida_tipos_e_paginas():
    pdf = DocumentoEnviado(
        id="d1",
        estudante_id="est-1",
        tipo="pdf",
        nome_arquivo="ementa.pdf",
        paginas=3,
        hash="a1b2c3d4e5f6",
    )
    assert pdf.paginas == 3

    audio = DocumentoEnviado(
        id="d2",
        estudante_id="est-1",
        tipo="audio",
        nome_arquivo="aviso.mp3",
        hash="a1b2c3d4e5f6",
    )
    assert audio.paginas is None

    with pytest.raises(ValidationError):
        DocumentoEnviado(
            id="d3", estudante_id="est-1", tipo="pdf", nome_arquivo="sem_paginas.pdf", hash="a1b2c3d4e5f6"
        )

    with pytest.raises(ValidationError):
        DocumentoEnviado(
            id="d4", estudante_id="est-1", tipo="audio", nome_arquivo="a.mp3", paginas=1, hash="a1b2c3d4e5f6"
        )

    with pytest.raises(ValidationError):
        DocumentoEnviado.model_validate(
            {
                "id": "d5",
                "estudante_id": "est-1",
                "tipo": "imagem",
                "nome_arquivo": "x.png",
                "hash": "a1b2c3d4e5f6",
                "campo_extra": 123,
            }
        )


def test_evidencia_exige_pagina_ou_regiao():
    assert Evidencia(pagina=1, trecho="Prova P2 em 03/12/2026").pagina == 1
    assert Evidencia(regiao="linha 2 da tabela", trecho="10/12/2026").regiao == "linha 2 da tabela"

    with pytest.raises(ValidationError):
        Evidencia(trecho="trecho sem localizacao")

    with pytest.raises(ValidationError):
        Evidencia(pagina=0, trecho="pagina invalida")


def test_material_extraido_preserva_todos_os_campos_ao_confirmar():
    # Garante que nenhum campo de Material foi esquecido em MaterialExtraido
    assert set(Material.model_fields) <= set(MaterialExtraido.model_fields)

    extraido = MaterialExtraido(
        id="mat-1",
        disciplina="Cálculo II",
        titulo="Integrais Múltiplas",
        carga="alta",
        horas_estimadas=6.0,
        dificuldade=4,
        prazo=date(2026, 12, 3),
        evidencias={
            "disciplina": Evidencia(pagina=1, trecho="Disciplina: Cálculo II"),
            "prazo": Evidencia(pagina=1, trecho="Prova P2: 03/12/2026"),
        },
        confianca=0.95,
        requer_confirmacao=True,
    )

    with pytest.raises(ValueError, match="requer confirmação"):
        extraido.para_material()

    material = extraido.confirmar()
    assert isinstance(material, Material)
    for campo in Material.model_fields:
        assert getattr(material, campo) == getattr(extraido, campo)

    # Quando requer_confirmacao=False, para_material() funciona diretamente
    sem_confirmacao = extraido.model_copy(update={"requer_confirmacao": False, "prazo": None})
    mat_sem_prazo = sem_confirmacao.para_material()
    assert mat_sem_prazo.prazo is None
    assert mat_sem_prazo.id == extraido.id


def test_material_extraido_rejeita_confianca_e_campo_evidencia_invalidos():
    with pytest.raises(ValidationError):
        MaterialExtraido(
            id="m1",
            disciplina="Física I",
            titulo="Dinâmica",
            carga="alta",
            horas_estimadas=3.0,
            dificuldade=3,
            evidencias={"disciplina": Evidencia(pagina=1, trecho="Física I")},
            confianca=1.2,
        )

    with pytest.raises(ValidationError):
        MaterialExtraido.model_validate(
            {
                "id": "m2",
                "disciplina": "Física I",
                "titulo": "Dinâmica",
                "carga": "alta",
                "horas_estimadas": 3.0,
                "dificuldade": 3,
                "evidencias": {"campo_inexistente": {"pagina": 1, "trecho": "x"}},
                "confianca": 0.9,
            }
        )


def test_resultado_extracao_rejeita_pagina_acima_do_documento():
    doc = DocumentoEnviado(
        id="doc-1",
        estudante_id="est-1",
        tipo="pdf",
        nome_arquivo="curto.pdf",
        paginas=2,
        hash="deadbeef01",
    )
    janela_fora = JanelaExtraida(
        janela=Janela(dia=date(2026, 12, 3), inicio=time(19, 0), fim=time(21, 0)),
        tipo="prazo",
        descricao="Prova",
        evidencia=Evidencia(pagina=3, trecho="Prova em 03/12/2026"),
        confianca=0.9,
    )
    with pytest.raises(ValidationError, match="página 3"):
        ResultadoExtracao(documento=doc, janelas=[janela_fora])


def test_esquema_resultado_extracao_para_ollama():
    s = esquema(ResultadoExtracao)
    assert s["type"] == "object"
    assert {"documento", "materiais", "janelas", "avisos"} <= set(s["properties"])


@pytest.mark.parametrize("nome", FIXTURES_OBRIGATORIAS)
def test_fixtures_extracao_tem_documento_real_hash_e_materiais_confirmaveis(nome: str):
    caminho_json = FIXTURES_EXTRACAO / f"{nome}.json"
    assert caminho_json.is_file()

    resultado = ResultadoExtracao.model_validate_json(caminho_json.read_text(encoding="utf-8"))
    arquivo_doc = FIXTURES_EXTRACAO / resultado.documento.nome_arquivo
    assert arquivo_doc.is_file(), f"Documento físico ausente: {arquivo_doc.name}"

    hash_real = hashlib.sha256(arquivo_doc.read_bytes()).hexdigest()
    assert resultado.documento.hash == hash_real
    if resultado.documento.tipo == "pdf":
        assert arquivo_doc.read_bytes().startswith(b"%PDF-")

    assert resultado.materiais, f"Fixture {nome} deve ter ao menos um MaterialExtraido"
    assert resultado.janelas, f"Fixture {nome} deve ter ao menos uma JanelaExtraida"

    for mat_ext in resultado.materiais:
        material = mat_ext.confirmar()
        assert isinstance(material, Material)
        for campo in Material.model_fields:
            assert getattr(material, campo) == getattr(mat_ext, campo)
        assert Material.model_validate(json.loads(material.model_dump_json())) == material


def test_extrator_fake_resolve_por_hash_id_nome_e_isola_copias():
    fake = ExtratorFake()
    assert set(FIXTURES_OBRIGATORIAS) <= set(fake.listar_fixtures())

    ementa = fake.por_nome("ementa_pdf")
    assert ementa.documento.tipo == "pdf"
    assert ementa.avisos == ["página 2 sem texto selecionável"]

    # Busca por hash com outro estudante_id preserva quem chamou
    doc_outro_estudante = ementa.documento.model_copy(update={"estudante_id": "est-custom"})
    res_hash = fake.extrair(doc_outro_estudante)
    assert res_hash.documento.estudante_id == "est-custom"
    assert len(res_hash.materiais) == len(ementa.materiais)

    # Busca por nome do arquivo com id/hash novos (cenário de desenvolvimento no web/Research)
    doc_por_nome = DocumentoEnviado(
        id="upload-temp-1",
        estudante_id="est-web",
        tipo="imagem",
        nome_arquivo="calendario_provas.png",
        paginas=1,
        hash="0000111122223333",
    )
    res_nome = fake.extrair(doc_por_nome)
    assert res_nome.documento.id == "upload-temp-1"
    assert len(res_nome.materiais) == 3

    # Isolamento de cópia: mutar o retorno não altera o cache interno do fake
    res_nome.avisos.append("mutacao_teste")
    assert "mutacao_teste" not in fake.por_nome("calendario_provas").avisos

    # Documento desconhecido falha quando fallback_por_tipo=False e resolve quando True
    desconhecido = DocumentoEnviado(
        id="doc-inexistente",
        estudante_id="est-web",
        tipo="pdf",
        nome_arquivo="arquivo_desconhecido.pdf",
        paginas=2,
        hash="ffffffff00000000",
    )
    with pytest.raises(KeyError):
        fake.extrair(desconhecido)

    fake_fallback = ExtratorFake(fallback_por_tipo=True)
    res_fb = fake_fallback.extrair(desconhecido)
    assert res_fb.documento.id == "doc-inexistente"
    assert res_fb.materiais
