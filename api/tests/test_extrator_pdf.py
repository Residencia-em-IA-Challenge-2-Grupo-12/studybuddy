"""Testes do extrator de PDF ([6.2]): ementa, cronograma, escaneado, datas, evidências e estimativas.

Todos os testes aqui rodam sem Ollama (prontos para o CI).
"""

from __future__ import annotations

import io
from datetime import date, time
from pathlib import Path

import pytest
from PIL import Image

from app.modules.agentes.contratos import Material, ResultadoExtracao
from app.modules.multimodal.datas import extrair_ano_semestre, normalizar_data
from app.modules.multimodal.estimativa import estimar_topico
from app.modules.multimodal.extrator_pdf import (
    EvidenciaBrutaLLM,
    ExtratorPDF,
    JanelaBrutaLLM,
    MaterialBrutoLLM,
    SaidaLLMPDF,
)
from app.modules.multimodal.leitor_pdf import (
    PDFInvalidoError,
    detectar_tabela_quebrada,
    ler_pdf,
)
from app.modules.multimodal.verificador_evidencia import (
    evidencia_sustenta_data,
    trecho_existe_na_pagina,
)

FIXTURES_EXTRACAO = Path(__file__).parent / "fixtures" / "extracao"
FIXTURES_MULTIMODAL = Path(__file__).parent / "fixtures" / "multimodal"


def _png_minimo() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (200, 100), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _pdf_com_texto(linhas: list[str]) -> bytes:
    def _esc(s: str) -> bytes:
        b = s.encode("cp1252", errors="replace")
        return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    comandos = [b"BT", b"/F1 11 Tf", b"50 780 Td", b"16 TL"]
    for idx, linha in enumerate(linhas):
        comandos.append((b"(" + _esc(linha) + b") Tj") if idx == 0 else (b"T* (" + _esc(linha) + b") Tj"))
    comandos.append(b"ET")
    stream = b"\n".join(comandos) + b"\n"

    objetos = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream\nendobj\n",
    ]
    partes = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
    offsets = [0]
    for obj in objetos:
        offsets.append(sum(len(p) for p in partes))
        partes.append(obj)
    xref_pos = sum(len(p) for p in partes)
    xref = [f"xref\n0 {len(objetos) + 1}\n0000000000 65535 f \n".encode("ascii")]
    for off in offsets[1:]:
        xref.append(f"{off:010d} 00000 n \n".encode("ascii"))
    trailer = f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    return b"".join(partes + xref + [trailer])


# ---------------------------------------------------------------- 1. Leitor pypdf e detecção de visão
def test_ler_pdf_extrai_texto_e_detecta_pagina_sem_texto():
    paginas_ementa, sha_ementa = ler_pdf(FIXTURES_EXTRACAO / "ementa_pdf.pdf")
    assert len(paginas_ementa) == 2
    assert len(sha_ementa) == 64
    assert not paginas_ementa[0].precisa_visao
    assert "Cálculo II" in paginas_ementa[0].texto
    assert paginas_ementa[1].precisa_visao
    assert paginas_ementa[1].motivo_visao == "sem_texto"

    paginas_crono, _ = ler_pdf(FIXTURES_EXTRACAO / "cronograma_pdf.pdf")
    assert len(paginas_crono) == 1
    assert not paginas_crono[0].precisa_visao
    assert "Banco de Dados II" in paginas_crono[0].texto


def test_ler_pdf_escaneado_extrai_imagem_embutida():
    paginas, _ = ler_pdf(FIXTURES_MULTIMODAL / "pdf_escaneado_ementa.pdf")
    assert len(paginas) == 1
    assert paginas[0].precisa_visao is True
    assert paginas[0].motivo_visao == "sem_texto"
    assert paginas[0].imagem_bytes is not None
    assert paginas[0].imagem_bytes.startswith(b"\x89PNG")


def test_detectar_tabela_quebrada_e_rejeicao_pdf_invalido():
    quebrada = "\n".join(
        [
            "Disciplina",
            "Tipo",
            "Data",
            "Horário",
            "Cálculo II",
            "Prova",
            "03/12/2026",
            "19:00-21:00",
            "Física I",
            "Prova",
            "07/12/2026",
            "19:00-21:00",
        ]
    )
    assert detectar_tabela_quebrada(quebrada) is True

    texto_normal = (
        "EMENTA ACADEMICA 2026/2\n"
        "1. Disciplina: Cálculo II - Tema: Integrais Múltiplas e Séries.\n"
        "Avaliação P2: 03/12/2026, horário 19:00-21:00.\n"
    )
    assert detectar_tabela_quebrada(texto_normal) is False

    with pytest.raises(PDFInvalidoError):
        ler_pdf(b"isto nao e um pdf")


# ---------------------------------------------------------------- 2. Normalização de datas
def test_normalizar_datas_completas_sem_ano_e_ambiguas():
    assert normalizar_data("2026-12-03").data == date(2026, 12, 3)
    assert normalizar_data("03/12/2026").data == date(2026, 12, 3)
    assert extrair_ano_semestre("EMENTA 2026/2") == (2026, 2)

    # dd/mm sem ano resolvido pela semana_inicio
    r_sem_ano = normalizar_data("03/12", semana_inicio=date(2026, 11, 30))
    assert r_sem_ano.data == date(2026, 12, 3)
    assert r_sem_ano.ambigua is False

    # Virada de ano (semana_inicio em nov/dez + data em jan) -> ano seguinte e marca ambígua
    r_virada = normalizar_data("15/01", semana_inicio=date(2026, 11, 30))
    assert r_virada.data == date(2027, 1, 15)
    assert r_virada.ambigua is True

    # Sem nenhuma referência de ano -> ambígua
    r_sem_ref = normalizar_data("03/12")
    assert r_sem_ref.data is None
    assert r_sem_ref.ambigua is True

    # Expressão ambígua
    r_amb = normalizar_data("03/12 ou 04/12", semana_inicio=date(2026, 11, 30))
    assert r_amb.data is None
    assert r_amb.ambigua is True


# ---------------------------------------------------------------- 3. Estimativa e evidências
def test_estimar_topico_marca_campos_estimados():
    est_alta = estimar_topico("Cálculo II", "Prova P2 de Integrais")
    assert est_alta.carga == "alta"
    assert est_alta.horas_estimadas == 5.0
    assert est_alta.dificuldade == 4
    assert set(est_alta.campos_estimados) == {"carga", "horas_estimadas", "dificuldade"}

    est_baixa = estimar_topico("Ética Profissional", "Leitura dirigida do código")
    assert est_baixa.carga == "baixa"
    assert est_baixa.horas_estimadas == 1.5
    assert est_baixa.dificuldade == 2

    est_explicito = estimar_topico(
        "Cálculo II", "Integrais", carga_informada="alta", horas_informadas=6.0, dificuldade_informada=4
    )
    assert est_explicito.campos_estimados == ()


def test_verificador_evidencia_exige_trecho_e_data_compativeis():
    pagina = "1. Disciplina: Cálculo II - Avaliação P2: 03/12/2026, horário 19:00-21:00."
    assert trecho_existe_na_pagina("Avaliação P2: 03/12/2026, horário 19:00-21:00.", pagina)
    assert not trecho_existe_na_pagina("Avaliação P2: 15/12/2026, horário 19:00-21:00.", pagina)
    assert evidencia_sustenta_data("Avaliação P2: 03/12/2026", date(2026, 12, 3))
    assert not evidencia_sustenta_data("Avaliação P2: 03/12/2026", date(2026, 12, 4))


# ---------------------------------------------------------------- 4. Fixtures PDF [6.1] vs gabarito
def test_extrator_pdf_ementa_fixture_61_bate_com_gabarito():
    gabarito = ResultadoExtracao.model_validate_json(
        (FIXTURES_EXTRACAO / "ementa_pdf.json").read_text(encoding="utf-8")
    )
    esquemas_recebidos: list[dict] = []

    def cliente_texto(prompt: str, schema: dict, imagens: list[bytes] | None) -> SaidaLLMPDF:
        assert imagens is None
        esquemas_recebidos.append(schema)
        return SaidaLLMPDF(
            materiais=[
                MaterialBrutoLLM(
                    disciplina="Cálculo II",
                    titulo="Integrais Múltiplas e Séries",
                    carga="alta",
                    horas_estimadas=6.0,
                    dificuldade=4,
                    prazo_bruto="03/12/2026",
                    evidencias=[
                        EvidenciaBrutaLLM(
                            campo="disciplina",
                            pagina=1,
                            trecho="1. Disciplina: Cálculo II - Tema: Integrais Múltiplas e Séries",
                        ),
                        EvidenciaBrutaLLM(campo="titulo", pagina=1, trecho="Tema: Integrais Múltiplas e Séries"),
                        EvidenciaBrutaLLM(
                            campo="carga",
                            pagina=1,
                            trecho="Carga recomendada de estudo: 6h | Dificuldade: 4/5 (alta carga cognitiva)",
                        ),
                        EvidenciaBrutaLLM(
                            campo="horas_estimadas",
                            pagina=1,
                            trecho="Carga recomendada de estudo: 6h | Dificuldade: 4/5",
                        ),
                        EvidenciaBrutaLLM(
                            campo="dificuldade",
                            pagina=1,
                            trecho="Carga recomendada de estudo: 6h | Dificuldade: 4/5",
                        ),
                        EvidenciaBrutaLLM(
                            campo="prazo",
                            pagina=1,
                            trecho="Avaliação P2: 03/12/2026, horário 19:00-21:00.",
                        ),
                    ],
                    confianca=0.96,
                ),
                MaterialBrutoLLM(
                    disciplina="Física I",
                    titulo="Dinâmica e Conservação de Energia",
                    carga="alta",
                    horas_estimadas=4.5,
                    dificuldade=4,
                    prazo_bruto="07/12/2026",
                    evidencias=[
                        EvidenciaBrutaLLM(
                            campo="disciplina",
                            pagina=1,
                            trecho="2. Disciplina: Física I - Tema: Dinâmica e Conservação de Energia",
                        ),
                        EvidenciaBrutaLLM(campo="titulo", pagina=1, trecho="Tema: Dinâmica e Conservação de Energia"),
                        EvidenciaBrutaLLM(
                            campo="carga",
                            pagina=1,
                            trecho="Carga recomendada de estudo: 4.5h | Dificuldade: 4/5 (alta carga cognitiva)",
                        ),
                        EvidenciaBrutaLLM(
                            campo="horas_estimadas",
                            pagina=1,
                            trecho="Carga recomendada de estudo: 4.5h | Dificuldade: 4/5",
                        ),
                        EvidenciaBrutaLLM(
                            campo="dificuldade",
                            pagina=1,
                            trecho="Carga recomendada de estudo: 4.5h | Dificuldade: 4/5",
                        ),
                        EvidenciaBrutaLLM(
                            campo="prazo",
                            pagina=1,
                            trecho="Avaliação P2: 07/12/2026, horário 19:00-21:00.",
                        ),
                    ],
                    confianca=0.95,
                ),
            ],
            janelas=[
                JanelaBrutaLLM(
                    dia_bruto="03/12/2026",
                    inicio="19:00",
                    fim="21:00",
                    tipo="prazo",
                    descricao="Avaliação P2 de Cálculo II",
                    pagina=1,
                    trecho_evidencia="Avaliação P2: 03/12/2026, horário 19:00-21:00.",
                    confianca=0.98,
                ),
                JanelaBrutaLLM(
                    dia_bruto="07/12/2026",
                    inicio="19:00",
                    fim="21:00",
                    tipo="prazo",
                    descricao="Avaliação P2 de Física I",
                    pagina=1,
                    trecho_evidencia="Avaliação P2: 07/12/2026, horário 19:00-21:00.",
                    confianca=0.98,
                ),
            ],
        )

    extrator = ExtratorPDF(cliente_texto=cliente_texto)
    res = extrator.extrair_arquivo(
        FIXTURES_EXTRACAO / "ementa_pdf.pdf",
        estudante_id=gabarito.documento.estudante_id,
        semana_inicio=date(2026, 11, 30),
    )

    assert esquemas_recebidos and "materiais" in esquemas_recebidos[0]["properties"]
    assert res.documento.hash == gabarito.documento.hash
    assert res.documento.paginas == gabarito.documento.paginas
    assert "página 2 sem texto selecionável" in res.avisos

    assert [(m.disciplina, m.titulo, m.carga, m.horas_estimadas, m.dificuldade, m.prazo) for m in res.materiais] == [
        (m.disciplina, m.titulo, m.carga, m.horas_estimadas, m.dificuldade, m.prazo) for m in gabarito.materiais
    ]
    assert [(j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in res.janelas] == [
        (j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in gabarito.janelas
    ]
    for m in res.materiais:
        assert isinstance(m.confirmar(), Material)


def test_extrator_pdf_cronograma_fixture_61_bate_com_gabarito():
    gabarito = ResultadoExtracao.model_validate_json(
        (FIXTURES_EXTRACAO / "cronograma_pdf.json").read_text(encoding="utf-8")
    )

    def cliente_texto(prompt: str, schema: dict, imagens: list[bytes] | None) -> SaidaLLMPDF:
        return SaidaLLMPDF(
            materiais=[
                MaterialBrutoLLM(
                    disciplina="Programação Web",
                    titulo="Projeto API REST",
                    carga="alta",
                    horas_estimadas=4.0,
                    dificuldade=4,
                    prazo_bruto="06/12",  # sem ano: normalizado via semana_inicio/cabeçalho 2026/2
                    evidencias=[
                        EvidenciaBrutaLLM(campo="disciplina", pagina=1, trecho="Programação Web | Projeto API REST"),
                        EvidenciaBrutaLLM(campo="carga", pagina=1, trecho="4h estimadas | Alta carga | Dif. 4"),
                        EvidenciaBrutaLLM(campo="horas_estimadas", pagina=1, trecho="4h estimadas | Alta carga | Dif. 4"),
                        EvidenciaBrutaLLM(campo="dificuldade", pagina=1, trecho="4h estimadas | Alta carga | Dif. 4"),
                        EvidenciaBrutaLLM(campo="prazo", pagina=1, trecho="Entrega em 06/12/2026 (22:00-23:59)"),
                    ],
                    confianca=0.94,
                ),
                MaterialBrutoLLM(
                    disciplina="Banco de Dados II",
                    titulo="Prova Prática SQL",
                    carga="alta",
                    horas_estimadas=5.0,
                    dificuldade=4,
                    prazo_bruto="11/12/2026",
                    evidencias=[
                        EvidenciaBrutaLLM(campo="disciplina", pagina=1, trecho="Banco de Dados II | Prova Prática SQL"),
                        EvidenciaBrutaLLM(campo="carga", pagina=1, trecho="5h estimadas | Alta carga | Dif. 4"),
                        EvidenciaBrutaLLM(campo="horas_estimadas", pagina=1, trecho="5h estimadas | Alta carga | Dif. 4"),
                        EvidenciaBrutaLLM(campo="dificuldade", pagina=1, trecho="5h estimadas | Alta carga | Dif. 4"),
                        EvidenciaBrutaLLM(campo="prazo", pagina=1, trecho="11/12/2026 (19:00-21:00)"),
                    ],
                    confianca=0.97,
                ),
                MaterialBrutoLLM(
                    disciplina="Ética Profissional",
                    titulo="Leitura dirigida do código profissional",
                    carga="baixa",
                    horas_estimadas=1.5,
                    dificuldade=2,
                    prazo_bruto="03/12/2026",
                    evidencias=[
                        EvidenciaBrutaLLM(
                            campo="disciplina",
                            pagina=1,
                            trecho="Ética Profissional | Leitura dirigida do código profissional",
                        ),
                        EvidenciaBrutaLLM(campo="carga", pagina=1, trecho="1.5h estimadas | Baixa carga | Dif. 2"),
                        EvidenciaBrutaLLM(
                            campo="horas_estimadas", pagina=1, trecho="1.5h estimadas | Baixa carga | Dif. 2"
                        ),
                        EvidenciaBrutaLLM(campo="dificuldade", pagina=1, trecho="1.5h estimadas | Baixa carga | Dif. 2"),
                        EvidenciaBrutaLLM(campo="prazo", pagina=1, trecho="03/12/2026 (18:30-19:30)"),
                    ],
                    confianca=0.93,
                ),
            ],
            janelas=[
                JanelaBrutaLLM(
                    dia_bruto="03/12/2026",
                    inicio="18:30",
                    fim="19:30",
                    tipo="ocupado",
                    descricao="Sessão de leitura dirigida de Ética Profissional",
                    pagina=1,
                    trecho_evidencia="Ética Profissional | Leitura dirigida do código profissional | 03/12/2026 (18:30-19:30)",
                    confianca=0.95,
                ),
                JanelaBrutaLLM(
                    dia_bruto="06/12/2026",
                    inicio="22:00",
                    fim="23:59",
                    tipo="prazo",
                    descricao="Janela limite de entrega do Projeto API REST",
                    pagina=1,
                    trecho_evidencia="Entrega em 06/12/2026 (22:00-23:59)",
                    confianca=0.92,
                ),
                JanelaBrutaLLM(
                    dia_bruto="11/12/2026",
                    inicio="19:00",
                    fim="21:00",
                    tipo="prazo",
                    descricao="Prova Prática SQL de Banco de Dados II",
                    pagina=1,
                    trecho_evidencia="Banco de Dados II | Prova Prática SQL | 11/12/2026 (19:00-21:00)",
                    confianca=0.98,
                ),
            ],
        )

    extrator = ExtratorPDF(cliente_texto=cliente_texto)
    res = extrator.extrair_arquivo(
        FIXTURES_EXTRACAO / "cronograma_pdf.pdf",
        estudante_id=gabarito.documento.estudante_id,
        semana_inicio=date(2026, 11, 30),
    )

    assert res.documento.hash == gabarito.documento.hash
    assert [(m.disciplina, m.titulo, m.carga, m.prazo) for m in res.materiais] == [
        (m.disciplina, m.titulo, m.carga, m.prazo) for m in gabarito.materiais
    ]
    assert [(j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in res.janelas] == [
        (j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo) for j in gabarito.janelas
    ]


# ---------------------------------------------------------------- 5. Critério: nenhum prazo sem evidência
def test_conferencia_descarta_prazos_e_janelas_sem_evidencia_no_documento():
    def cliente_alucinador(prompt: str, schema: dict, imagens: list[bytes] | None) -> SaidaLLMPDF:
        return SaidaLLMPDF(
            materiais=[
                # Prazo inventado com trecho que NÃO existe no PDF -> prazo deve ser descartado
                MaterialBrutoLLM(
                    disciplina="Cálculo II",
                    titulo="Integrais Múltiplas e Séries",
                    prazo_bruto="2026-12-25",
                    evidencias=[
                        EvidenciaBrutaLLM(
                            campo="disciplina",
                            pagina=1,
                            trecho="1. Disciplina: Cálculo II - Tema: Integrais Múltiplas e Séries",
                        ),
                        EvidenciaBrutaLLM(
                            campo="prazo",
                            pagina=1,
                            trecho="Prova Natalina em 25/12/2026",  # NÃO existe na página
                        ),
                    ],
                    confianca=0.95,
                ),
                # Prazo divergente do trecho real (trecho diz 07/12, modelo respondeu 09/12) -> descartado
                MaterialBrutoLLM(
                    disciplina="Física I",
                    titulo="Dinâmica e Conservação de Energia",
                    prazo_bruto="2026-12-09",
                    evidencias=[
                        EvidenciaBrutaLLM(
                            campo="disciplina",
                            pagina=1,
                            trecho="2. Disciplina: Física I - Tema: Dinâmica e Conservação de Energia",
                        ),
                        EvidenciaBrutaLLM(
                            campo="prazo",
                            pagina=1,
                            trecho="Avaliação P2: 07/12/2026, horário 19:00-21:00.",
                        ),
                    ],
                    confianca=0.90,
                ),
                # Material inteiro inventado -> descartado
                MaterialBrutoLLM(
                    disciplina="Química Quântica",
                    titulo="Inexistente",
                    prazo_bruto="2026-12-20",
                    evidencias=[EvidenciaBrutaLLM(campo="disciplina", pagina=1, trecho="Química Quântica")],
                    confianca=0.99,
                ),
            ],
            janelas=[
                # Janela de prazo inventada -> descartada
                JanelaBrutaLLM(
                    dia_bruto="2026-12-25",
                    inicio="09:00",
                    fim="11:00",
                    tipo="prazo",
                    descricao="Prova inventada",
                    pagina=1,
                    trecho_evidencia="Prova inventada em 25/12/2026",
                    confianca=0.99,
                )
            ],
        )

    extrator = ExtratorPDF(cliente_texto=cliente_alucinador)
    res = extrator.extrair_arquivo(
        FIXTURES_EXTRACAO / "ementa_pdf.pdf",
        estudante_id="est-1",
        semana_inicio=date(2026, 11, 30),
    )

    assert len(res.materiais) == 2  # Química Quântica foi descartada
    assert all(m.prazo is None for m in res.materiais)  # Nenhum prazo sem evidência sobreviveu
    assert all("prazo" not in m.evidencias for m in res.materiais)
    assert all(m.requer_confirmacao is True for m in res.materiais)
    assert res.janelas == []  # Janela alucinada foi descartada
    assert any("estimativa aplicada" in a for a in res.avisos)
    assert any("descartado" in a for a in res.avisos)


# ---------------------------------------------------------------- 6. Critério: PDF escaneado cai no caminho de visão
def test_pdf_escaneado_cai_no_caminho_de_visao():
    chamadas_texto = 0
    chamadas_visao: list[list[bytes] | None] = []

    def cliente_texto(prompt: str, schema: dict, imagens: list[bytes] | None) -> SaidaLLMPDF:
        nonlocal chamadas_texto
        chamadas_texto += 1
        raise AssertionError("PDF escaneado sem texto não deve chamar o caminho textual")

    def cliente_visao(prompt: str, schema: dict, imagens: list[bytes] | None) -> SaidaLLMPDF:
        chamadas_visao.append(imagens)
        return SaidaLLMPDF(
            texto_transcrito=(
                "DEPARTAMENTO DE CIÊNCIAS EXATAS — SEMESTRE 2026/2\n"
                "Disciplina: Cálculo Numérico\n"
                "- Prova P3 (Métodos Iterativos e Integração): 02/12/2026, horário 08:00-10:00.\n"
                "- Trabalho Computacional (Python/SciPy): entrega até 12/12/2026 às 23:59.\n"
            ),
            materiais=[
                MaterialBrutoLLM(
                    disciplina="Cálculo Numérico",
                    titulo="Prova P3 (Métodos Iterativos e Integração)",
                    prazo_bruto="02/12/2026",
                    evidencias=[
                        EvidenciaBrutaLLM(campo="disciplina", pagina=1, trecho="Disciplina: Cálculo Numérico"),
                        EvidenciaBrutaLLM(
                            campo="prazo",
                            pagina=1,
                            trecho="Prova P3 (Métodos Iterativos e Integração): 02/12/2026, horário 08:00-10:00.",
                        ),
                    ],
                    confianca=0.95,
                )
            ],
            janelas=[
                JanelaBrutaLLM(
                    dia_bruto="02/12/2026",
                    inicio="08:00",
                    fim="10:00",
                    tipo="prazo",
                    descricao="Prova P3 de Cálculo Numérico",
                    pagina=1,
                    trecho_evidencia="Prova P3 (Métodos Iterativos e Integração): 02/12/2026, horário 08:00-10:00.",
                    confianca=0.96,
                )
            ],
        )

    extrator = ExtratorPDF(cliente_texto=cliente_texto, cliente_visao=cliente_visao)
    res = extrator.extrair_arquivo(
        FIXTURES_MULTIMODAL / "pdf_escaneado_ementa.pdf",
        estudante_id="est-scan",
        semana_inicio=date(2026, 11, 30),
    )

    assert chamadas_texto == 0
    assert len(chamadas_visao) == 1
    assert chamadas_visao[0] is not None and len(chamadas_visao[0]) == 1
    assert chamadas_visao[0][0].startswith(b"\x89PNG")

    assert len(res.materiais) == 1
    assert res.materiais[0].disciplina == "Cálculo Numérico"
    assert res.materiais[0].prazo == date(2026, 12, 2)
    assert res.materiais[0].carga == "alta"  # estimado automaticamente
    assert res.materiais[0].requer_confirmacao is True
    assert len(res.janelas) == 1
    assert res.janelas[0].janela.inicio == time(8, 0)
    assert any("modelo de visão" in a for a in res.avisos)
    assert any("estimativa aplicada" in a for a in res.avisos)


def test_pdf_com_tabela_quebrada_cai_no_caminho_de_visao_com_renderizador():
    pdf_quebrado = _pdf_com_texto(
        [
            "Disciplina",
            "Tipo",
            "Data",
            "Horario",
            "Calculo II",
            "Prova",
            "03/12/2026",
            "19:00-21:00",
            "Fisica I",
            "Prova",
            "07/12/2026",
            "19:00-21:00",
        ]
    )
    chamadas_visao = 0

    def cliente_visao(prompt: str, schema: dict, imagens: list[bytes] | None) -> SaidaLLMPDF:
        nonlocal chamadas_visao
        chamadas_visao += 1
        assert imagens and imagens[0].startswith(b"\x89PNG")
        assert "TEXTO AUXILIAR" in prompt
        return SaidaLLMPDF(
            texto_transcrito="Calculo II | Prova | 03/12/2026 | 19:00-21:00",
            materiais=[
                MaterialBrutoLLM(
                    disciplina="Cálculo II",
                    titulo="Prova",
                    prazo_bruto="03/12/2026",
                    evidencias=[
                        EvidenciaBrutaLLM(campo="disciplina", pagina=1, trecho="Calculo II"),
                        EvidenciaBrutaLLM(campo="prazo", pagina=1, trecho="03/12/2026"),
                    ],
                    confianca=0.92,
                )
            ],
        )

    extrator = ExtratorPDF(
        cliente_visao=cliente_visao,
        renderizador_pagina=lambda _bytes, _pag: _png_minimo(),
    )
    res = extrator.extrair_arquivo(pdf_quebrado, estudante_id="est-tab", semana_inicio=date(2026, 11, 30))

    assert chamadas_visao == 1
    assert len(res.materiais) == 1
    assert res.materiais[0].prazo == date(2026, 12, 3)
    assert any("tabela quebrada" in a for a in res.avisos)
