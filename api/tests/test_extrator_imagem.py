"""Testes do extrator de imagens ([6.3]): EXIF, resolução, dia da semana, fixtures e foto degradada.

Todos os testes aqui rodam sem Ollama (prontos para o CI).
"""

from __future__ import annotations

import hashlib
import io
from datetime import date, time
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.modules.agentes.contratos import Material, ResultadoExtracao
from app.modules.multimodal.datas import resolver_dia_semana
from app.modules.multimodal.extrator_imagem import (
    EvidenciaImagemBrutaLLM,
    ExtratorImagem,
    JanelaImagemBrutaLLM,
    MaterialImagemBrutoLLM,
    SaidaLLMImagem,
)
from app.modules.multimodal.imagem import ImagemInvalidaError, preprocessar_imagem

FIXTURES_EXTRACAO = Path(__file__).parent / "fixtures" / "extracao"


def _jpeg_com_exif_rotacao(largura: int = 600, altura: int = 300, orientation: int = 6) -> bytes:
    """Cria uma imagem JPEG legível com tag EXIF Orientation (6 = rotacionar 90° CW)."""
    img = Image.new("RGB", (largura, altura), (245, 245, 245))
    draw = ImageDraw.Draw(img)
    for x in range(20, largura - 20, 40):
        draw.line([(x, 20), (x, altura - 20)], fill=(30, 30, 30), width=4)
    exif = img.getexif()
    exif[274] = orientation  # Orientation tag
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


# ---------------------------------------------------------------- 1. Pré-processamento
def test_preprocessar_imagem_gira_exif_reduz_resolucao_e_recusa_minuscula():
    # Rotação EXIF 6 transforma 600x300 em 300x600
    jpg_rot = _jpeg_com_exif_rotacao(600, 300, orientation=6)
    proc = preprocessar_imagem(jpg_rot, resolucao_max=1200)
    assert proc.rotacionada_exif is True
    assert (proc.largura, proc.altura) == (300, 600)
    assert proc.bytes_png.startswith(b"\x89PNG")
    assert proc.qualidade_ruim is False

    # Redução proporcional para resolução escolhida na [6.0]
    grande = Image.new("RGB", (2400, 1200), (240, 240, 240))
    draw = ImageDraw.Draw(grande)
    for y in range(40, 1160, 80):
        draw.line([(40, y), (2360, y)], fill=(20, 20, 20), width=6)
    buf = io.BytesIO()
    grande.save(buf, format="PNG")
    proc_red = preprocessar_imagem(buf.getvalue(), resolucao_max=1200)
    assert (proc_red.largura, proc_red.altura) == (1200, 600)

    # Recusa imagem minúscula
    mini = Image.new("RGB", (120, 120), (255, 255, 255))
    buf_mini = io.BytesIO()
    mini.save(buf_mini, format="PNG")
    with pytest.raises(ImagemInvalidaError, match="minúscula"):
        preprocessar_imagem(buf_mini.getvalue())

    # Recusa bytes inválidos
    with pytest.raises(ImagemInvalidaError):
        preprocessar_imagem(b"nao e uma imagem")


# ---------------------------------------------------------------- 2. Dia da semana -> data da semana do plano
def test_resolver_dia_semana_para_semana_do_plano():
    segunda = date(2026, 11, 30)
    assert resolver_dia_semana("Seg", segunda) == date(2026, 11, 30)
    assert resolver_dia_semana("terça-feira", segunda) == date(2026, 12, 1)
    assert resolver_dia_semana("Qua", segunda) == date(2026, 12, 2)
    assert resolver_dia_semana("Quinta", segunda) == date(2026, 12, 3)
    assert resolver_dia_semana("Sexta-feira", segunda) == date(2026, 12, 4)
    assert resolver_dia_semana("Sábado", segunda) == date(2026, 12, 5)
    assert resolver_dia_semana("domingo", segunda) == date(2026, 12, 6)

    # Semana iniciando na quarta: próxima segunda cai dentro dos 7 dias [02/12 .. 08/12]
    quarta = date(2026, 12, 2)
    assert resolver_dia_semana("Quarta", quarta) == date(2026, 12, 2)
    assert resolver_dia_semana("Segunda", quarta) == date(2026, 12, 7)
    assert resolver_dia_semana("Segunda", None) is None
    assert resolver_dia_semana("dia_invalido", segunda) is None


# ---------------------------------------------------------------- 3. Fixtures de imagem da [6.1]
def test_extrator_imagem_quadro_horarios_fixture_61_bate_com_gabarito():
    gabarito = ResultadoExtracao.model_validate_json(
        (FIXTURES_EXTRACAO / "quadro_horarios.json").read_text(encoding="utf-8")
    )
    esquemas_recebidos: list[dict] = []

    def cliente_visao(prompt: str, schema: dict, imagem_png: bytes) -> SaidaLLMImagem:
        assert imagem_png.startswith(b"\x89PNG")
        esquemas_recebidos.append(schema)
        return SaidaLLMImagem(
            legivel=True,
            motivo_baixa_qualidade=None,
            texto_transcrito=(
                "QUADRO DE HORÁRIOS — SEMANA 30/11 A 05/12/2026\n"
                "Seg 30/11/2026 | 19:00-20:40 Sistemas Operacionais — Aula de Gerência de Memória\n"
                "Qua 02/12/2026 | 20:50-22:30 Compiladores — Aula Prática de Análise Sintática\n"
                "Sex 04/12/2026 | 19:00-21:00 Sistemas Operacionais — Prova P2 (Sala B12)\n"
                "Compiladores — Revisão de Autômatos e Gramáticas (3h)"
            ),
            materiais=[
                MaterialImagemBrutoLLM(
                    disciplina="Sistemas Operacionais",
                    titulo="Gerência de Memória e Revisão para Prova P2",
                    prazo_bruto=None,
                    dia_semana="Sex",  # testa conversão de dia da semana -> 2026-12-04
                    evidencias=[
                        EvidenciaImagemBrutaLLM(
                            campo="disciplina",
                            regiao="terceiro bloco do quadro",
                            trecho="Sistemas Operacionais — Prova P2 (Sala B12)",
                        ),
                        EvidenciaImagemBrutaLLM(
                            campo="prazo",
                            regiao="terceiro bloco do quadro",
                            trecho="Sex 04/12/2026 | 19:00-21:00",
                        ),
                    ],
                    confianca=0.91,
                ),
                MaterialImagemBrutoLLM(
                    disciplina="Compiladores",
                    titulo="Revisão de Autômatos e Gramáticas",
                    horas_estimadas=3.0,
                    prazo_bruto=None,
                    dia_semana=None,
                    evidencias=[
                        EvidenciaImagemBrutaLLM(
                            campo="disciplina",
                            regiao="quarto bloco do quadro",
                            trecho="Compiladores — Revisão de Autômatos e Gramáticas (3h)",
                        ),
                        EvidenciaImagemBrutaLLM(
                            campo="horas_estimadas",
                            regiao="quarto bloco do quadro",
                            trecho="Revisão de Autômatos e Gramáticas (3h)",
                        ),
                    ],
                    confianca=0.88,
                ),
            ],
            janelas=[
                JanelaImagemBrutaLLM(
                    dia_bruto=None,
                    dia_semana="Seg",  # aula fixa -> ocupado convertido pela semana_inicio
                    inicio="19:00",
                    fim="20:40",
                    tipo="ocupado",
                    disciplina="Sistemas Operacionais",
                    descricao="Aula de Sistemas Operacionais",
                    regiao="primeiro bloco do quadro",
                    trecho_evidencia="Seg 30/11/2026 | 19:00-20:40 Sistemas Operacionais — Aula de Gerência de Memória",
                    confianca=0.93,
                ),
                JanelaImagemBrutaLLM(
                    dia_bruto=None,
                    dia_semana="Qua",
                    inicio="20:50",
                    fim="22:30",
                    tipo="ocupado",
                    disciplina="Compiladores",
                    descricao="Aula Prática de Compiladores",
                    regiao="segundo bloco do quadro",
                    trecho_evidencia="Qua 02/12/2026 | 20:50-22:30 Compiladores — Aula Prática de Análise Sintática",
                    confianca=0.92,
                ),
                JanelaImagemBrutaLLM(
                    dia_bruto="04/12/2026",
                    dia_semana="Sex",
                    inicio="19:00",
                    fim="21:00",
                    tipo="prazo",
                    disciplina="Sistemas Operacionais",
                    descricao="Prova P2 de Sistemas Operacionais",
                    regiao="terceiro bloco do quadro",
                    trecho_evidencia="Sex 04/12/2026 | 19:00-21:00 Sistemas Operacionais — Prova P2 (Sala B12)",
                    confianca=0.94,
                ),
            ],
            avisos=["foto inclinada — confirme horários antes de gravar na agenda"],
        )

    extrator = ExtratorImagem(cliente_visao=cliente_visao)
    res = extrator.extrair_arquivo(
        FIXTURES_EXTRACAO / "quadro_horarios.png",
        estudante_id=gabarito.documento.estudante_id,
        semana_inicio=date(2026, 11, 30),
    )

    assert esquemas_recebidos and "janelas" in esquemas_recebidos[0]["properties"]
    assert res.documento.hash == gabarito.documento.hash
    assert [(m.disciplina, m.titulo, m.carga, m.prazo) for m in res.materiais] == [
        (m.disciplina, m.titulo, m.carga, m.prazo) for m in gabarito.materiais
    ]
    assert [(j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in res.janelas] == [
        (j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in gabarito.janelas
    ]
    for m in res.materiais:
        assert isinstance(m.confirmar(), Material)


def test_extrator_imagem_calendario_provas_fixture_61_bate_com_gabarito():
    gabarito = ResultadoExtracao.model_validate_json(
        (FIXTURES_EXTRACAO / "calendario_provas.json").read_text(encoding="utf-8")
    )

    def cliente_visao(prompt: str, schema: dict, imagem_png: bytes) -> SaidaLLMImagem:
        return SaidaLLMImagem(
            legivel=True,
            texto_transcrito=(
                "PORTAL DO ALUNO — CALENDÁRIO DE PROVAS FINAIS (2026/2)\n"
                "Algoritmos e Estruturas de Dados | Prova Final (Grafos) | 10/12/2026 | 20:00-22:00\n"
                "Redes de Computadores | Prova P2 (TCP/IP) | 09/12/2026 | 14:00-16:00\n"
                "Probabilidade e Estatística | Prova Substitutiva | 05/12/2026 | 09:00-11:30"
            ),
            materiais=[
                MaterialImagemBrutoLLM(
                    disciplina="Algoritmos e Estruturas de Dados",
                    titulo="Prova Final (Grafos)",
                    prazo_bruto="10/12/2026",
                    evidencias=[
                        EvidenciaImagemBrutaLLM(
                            campo="disciplina",
                            regiao="linha 1 da tabela",
                            trecho="Algoritmos e Estruturas de Dados | Prova Final (Grafos)",
                        ),
                        EvidenciaImagemBrutaLLM(campo="prazo", regiao="linha 1, coluna Data", trecho="10/12/2026"),
                    ],
                    confianca=0.98,
                ),
                MaterialImagemBrutoLLM(
                    disciplina="Redes de Computadores",
                    titulo="Prova P2 (TCP/IP)",
                    prazo_bruto="09/12/2026",
                    evidencias=[
                        EvidenciaImagemBrutaLLM(
                            campo="disciplina",
                            regiao="linha 2 da tabela",
                            trecho="Redes de Computadores | Prova P2 (TCP/IP)",
                        ),
                        EvidenciaImagemBrutaLLM(campo="prazo", regiao="linha 2, coluna Data", trecho="09/12/2026"),
                    ],
                    confianca=0.97,
                ),
                MaterialImagemBrutoLLM(
                    disciplina="Probabilidade e Estatística",
                    titulo="Prova Substitutiva",
                    prazo_bruto="05/12/2026",
                    evidencias=[
                        EvidenciaImagemBrutaLLM(
                            campo="disciplina",
                            regiao="linha 3 da tabela",
                            trecho="Probabilidade e Estatística | Prova Substitutiva",
                        ),
                        EvidenciaImagemBrutaLLM(campo="prazo", regiao="linha 3, coluna Data", trecho="05/12/2026"),
                    ],
                    confianca=0.98,
                ),
            ],
            janelas=[
                JanelaImagemBrutaLLM(
                    dia_bruto="10/12/2026",
                    inicio="20:00",
                    fim="22:00",
                    tipo="prazo",
                    disciplina="Algoritmos e Estruturas de Dados",
                    descricao="Prova Final de Algoritmos e Estruturas de Dados",
                    regiao="linha 1 da tabela",
                    trecho_evidencia="Algoritmos e Estruturas de Dados | 10/12/2026 | 20:00-22:00",
                    confianca=0.99,
                ),
                JanelaImagemBrutaLLM(
                    dia_bruto="09/12/2026",
                    inicio="14:00",
                    fim="16:00",
                    tipo="prazo",
                    disciplina="Redes de Computadores",
                    descricao="Prova P2 de Redes de Computadores",
                    regiao="linha 2 da tabela",
                    trecho_evidencia="Redes de Computadores | 09/12/2026 | 14:00-16:00",
                    confianca=0.99,
                ),
                JanelaImagemBrutaLLM(
                    dia_bruto="05/12/2026",
                    inicio="09:00",
                    fim="11:30",
                    tipo="prazo",
                    disciplina="Probabilidade e Estatística",
                    descricao="Prova Substitutiva de Probabilidade e Estatística",
                    regiao="linha 3 da tabela",
                    trecho_evidencia="Probabilidade e Estatística | 05/12/2026 | 09:00-11:30",
                    confianca=0.99,
                ),
            ],
        )

    extrator = ExtratorImagem(cliente_visao=cliente_visao)
    res = extrator.extrair_arquivo(
        FIXTURES_EXTRACAO / "calendario_provas.png",
        estudante_id=gabarito.documento.estudante_id,
        semana_inicio=date(2026, 11, 30),
    )

    assert res.documento.hash == gabarito.documento.hash
    assert [(m.disciplina, m.titulo, m.prazo) for m in res.materiais] == [
        (m.disciplina, m.titulo, m.prazo) for m in gabarito.materiais
    ]
    assert [(j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in res.janelas] == [
        (j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in gabarito.janelas
    ]


# ---------------------------------------------------------------- 4. Critério: foto ruim gera aviso, sem chutar
def test_foto_degradada_gera_aviso_em_vez_de_horario_inventado():
    gabarito = ResultadoExtracao.model_validate_json(
        (FIXTURES_EXTRACAO / "foto_degradada.json").read_text(encoding="utf-8")
    )
    arquivo_deg = FIXTURES_EXTRACAO / "foto_degradada.png"
    assert hashlib.sha256(arquivo_deg.read_bytes()).hexdigest() == gabarito.documento.hash

    def cliente_nao_deve_rodar(prompt: str, schema: dict, imagem_png: bytes) -> SaidaLLMImagem:
        raise AssertionError("Foto severamente degradada não deve chamar o modelo para chutar horários")

    extrator = ExtratorImagem(cliente_visao=cliente_nao_deve_rodar)
    res = extrator.extrair_arquivo(arquivo_deg, estudante_id="est-noturno", semana_inicio=date(2026, 11, 30))

    assert res.materiais == []
    assert res.janelas == []
    assert res.avisos
    assert any("outra foto" in a.lower() for a in res.avisos)


def test_baixa_confianca_e_foto_ilegivel_pelo_modelo_nao_chutam_horarios():
    # Caso A: modelo indica foto ilegível/cortada -> zera horários e pede outra foto
    extrator_ilegivel = ExtratorImagem(
        cliente_visao=lambda _p, _s, _i: SaidaLLMImagem(
            legivel=False,
            motivo_baixa_qualidade="horários cortados na margem direita",
            janelas=[
                JanelaImagemBrutaLLM(
                    dia_semana="Seg",
                    inicio="19:00",
                    fim="20:00",
                    tipo="ocupado",
                    disciplina="Chute",
                    regiao="borda cortada",
                    trecho_evidencia="ilegivel",
                    confianca=0.2,
                )
            ],
        )
    )
    res_il = extrator_ilegivel.extrair_arquivo(
        FIXTURES_EXTRACAO / "quadro_horarios.png", estudante_id="est-1", semana_inicio=date(2026, 11, 30)
    )
    assert res_il.janelas == []
    assert res_il.materiais == []
    assert any("outra foto" in a.lower() for a in res_il.avisos)

    # Caso B: janela com confiança < 0.65 é descartada; janela com confiança 0.75 gera aviso de revisão
    extrator_parcial = ExtratorImagem(
        cliente_visao=lambda _p, _s, _i: SaidaLLMImagem(
            legivel=True,
            texto_transcrito="Seg 19:00-20:40 Sistemas Operacionais\nQua 20:50-22:30 Compiladores",
            janelas=[
                JanelaImagemBrutaLLM(
                    dia_semana="Seg",
                    inicio="19:00",
                    fim="20:40",
                    tipo="ocupado",
                    disciplina="Sistemas Operacionais",
                    regiao="topo",
                    trecho_evidencia="Seg 19:00-20:40 Sistemas Operacionais",
                    confianca=0.40,  # baixa demais -> descartada!
                ),
                JanelaImagemBrutaLLM(
                    dia_semana="Qua",
                    inicio="20:50",
                    fim="22:30",
                    tipo="ocupado",
                    disciplina="Compiladores",
                    regiao="meio",
                    trecho_evidencia="Qua 20:50-22:30 Compiladores",
                    confianca=0.75,  # moderada -> mantida com aviso
                ),
            ],
        )
    )
    res_p = extrator_parcial.extrair_arquivo(
        FIXTURES_EXTRACAO / "quadro_horarios.png", estudante_id="est-1", semana_inicio=date(2026, 11, 30)
    )
    assert len(res_p.janelas) == 1
    assert res_p.janelas[0].janela.dia == date(2026, 12, 2)
    assert res_p.janelas[0].janela.inicio == time(20, 50)
    assert any("baixa confiança" in a.lower() and "outra foto" in a.lower() for a in res_p.avisos)
    assert any("confiança moderada" in a.lower() for a in res_p.avisos)
