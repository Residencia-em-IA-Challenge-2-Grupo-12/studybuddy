"""Gera as fixtures visuais e de PDF da [6.1] em api/tests/fixtures/multimodal/.

Cria 8 cenários realistas de documentos acadêmicos cobrindo:
1. Tabela estruturada de calendário de provas (`tabela_calendario_provas.png`)
2. Foto torta de quadro branco com rotação e ruído (`foto_torta_quadro.png`)
3. Recorte em texto pequeno tipo edital (`texto_pequeno_edital.png`)
4. PDF escaneado sem camada de texto + página renderizada (`pdf_escaneado_ementa.pdf` / `.png`)
5. Grade horária semanal em matriz (`grade_horaria_semanal.png`)
6. Print de comunicado com remarcação de prova (`aviso_coordenacao_print.png`)
7. PDF híbrido (texto selecionável + imagem da página) de cronograma (`pdf_hibrido_cronograma.pdf` / `.png`)
8. PDF híbrido (texto selecionável + imagem da página) de protocolo TCC (`pdf_hibrido_protocolo_tcc.pdf` / `.png`)

Uso (a partir de pesquisa/ ou da raiz do repositório):
    python pesquisa/experimentos/modelos/gerar_fixtures_multimodal.py
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pypdf import PdfReader

RAIZ = Path(__file__).resolve().parents[3]
DESTINO = RAIZ / "api" / "tests" / "fixtures" / "multimodal"
GABARITO_SAIDA = Path(__file__).resolve().parent / "fixtures_multimodal.json"

_FONTES_REGULAR = [
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/calibri.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]
_FONTES_BOLD = [
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/calibrib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]


def _fonte(tamanho: int, negrito: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidatos = _FONTES_BOLD if negrito else _FONTES_REGULAR
    for caminho in candidatos:
        if Path(caminho).exists():
            return ImageFont.truetype(caminho, tamanho)
    return ImageFont.load_default()


def _adicionar_ruido(img: Image.Image, intensidade: int = 8, seed: int = 42) -> Image.Image:
    rng = random.Random(seed)
    pixels = img.load()
    w, h = img.size
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = pixels[x, y]
            d = rng.randint(-intensidade, intensidade)
            pixels[x, y] = (
                max(0, min(255, r + d)),
                max(0, min(255, g + d)),
                max(0, min(255, b + d)),
            )
    return img


def _escrever_pdf_texto(caminho: Path, linhas: list[str]) -> None:
    """Grava um PDF 1.4 válido com camada de texto selecionável (WinAnsiEncoding)."""
    def _esc(s: str) -> bytes:
        b = s.encode("cp1252", errors="replace")
        return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")

    comandos = [b"BT", b"/F1 11 Tf", b"50 780 Td", b"16 TL"]
    for idx, linha in enumerate(linhas):
        if idx == 0:
            comandos.append(b"(" + _esc(linha) + b") Tj")
        else:
            comandos.append(b"T* (" + _esc(linha) + b") Tj")
    comandos.append(b"ET")
    stream = b"\n".join(comandos) + b"\n"

    objetos = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        (
            b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
            b"/Encoding /WinAnsiEncoding >>\nendobj\n"
        ),
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        ),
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
    trailer = (
        f"trailer\n<< /Size {len(objetos) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode("ascii")
    caminho.write_bytes(b"".join(partes + xref + [trailer]))


def _desenhar_tabela_calendario(destino: Path) -> dict:
    img = Image.new("RGB", (1200, 760), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    f_titulo = _fonte(30, negrito=True)
    f_sub = _fonte(20)
    f_head = _fonte(20, negrito=True)
    f_cell = _fonte(19)

    draw.rectangle([40, 35, 1160, 120], fill=(24, 58, 108))
    draw.text((65, 50), "CALENDÁRIO OFICIAL DE AVALIAÇÕES — 2026/2", fill=(255, 255, 255), font=f_titulo)
    draw.text((65, 90), "Curso de Engenharia e Computação | Unidade Centro", fill=(215, 230, 250), font=f_sub)

    col_x = [40, 440, 660, 890, 1160]
    headers = ["Disciplina", "Tipo", "Data / Prazo", "Horário"]
    linhas = [
        ["Cálculo II", "Prova P2", "03/12/2026", "19:00-21:00"],
        ["Física I", "Prova P2", "07/12/2026", "19:00-21:00"],
        ["Algoritmos e Estruturas de Dados", "Seminário Final", "10/12/2026", "20:30-22:00"],
        ["Banco de Dados", "Trabalho Prático", "14/12/2026", "23:59"],
    ]

    y = 160
    h_row = 72
    draw.rectangle([col_x[0], y, col_x[-1], y + h_row], fill=(230, 238, 248), outline=(90, 110, 140), width=2)
    for i, titulo in enumerate(headers):
        draw.line([(col_x[i], y), (col_x[i], y + h_row)], fill=(90, 110, 140), width=2)
        draw.text((col_x[i] + 16, y + 22), titulo, fill=(20, 35, 60), font=f_head)
    y += h_row

    for r_idx, row in enumerate(linhas):
        cor = (255, 255, 255) if r_idx % 2 == 0 else (247, 249, 252)
        draw.rectangle([col_x[0], y, col_x[-1], y + h_row], fill=cor, outline=(140, 155, 175), width=2)
        for i, val in enumerate(row):
            draw.line([(col_x[i], y), (col_x[i], y + h_row)], fill=(140, 155, 175), width=2)
            draw.text((col_x[i] + 16, y + 23), val, fill=(25, 25, 30), font=f_cell)
        y += h_row

    draw.text((45, y + 35), "Observação: Chegar com 15 minutos de antecedência. Entregas digitais encerram no horário indicado.", fill=(80, 85, 95), font=_fonte(17))
    arquivo = destino / "tabela_calendario_provas.png"
    img.save(arquivo, "PNG")

    texto_doc = (
        "CALENDÁRIO OFICIAL DE AVALIAÇÕES — 2026/2\n"
        "Curso de Engenharia e Computação | Unidade Centro\n"
        "Disciplina | Tipo | Data / Prazo | Horário\n"
        "Cálculo II | Prova P2 | 03/12/2026 | 19:00-21:00\n"
        "Física I | Prova P2 | 07/12/2026 | 19:00-21:00\n"
        "Algoritmos e Estruturas de Dados | Seminário Final | 10/12/2026 | 20:30-22:00\n"
        "Banco de Dados | Trabalho Prático | 14/12/2026 | 23:59\n"
        "Observação: Chegar com 15 minutos de antecedência. Entregas digitais encerram no horário indicado."
    )
    return {
        "id": "tabela_calendario_provas",
        "categoria": "tabela",
        "descricao": "Tabela estruturada de calendário oficial de provas e entregas",
        "imagem": arquivo.name,
        "pdf": None,
        "tem_texto_pdf": False,
        "texto_documento": texto_doc,
        "itens": [
            {"disciplina": "Cálculo II", "tipo": "prova", "prazo": "2026-12-03", "horario": "19:00-21:00"},
            {"disciplina": "Física I", "tipo": "prova", "prazo": "2026-12-07", "horario": "19:00-21:00"},
            {"disciplina": "Algoritmos e Estruturas de Dados", "tipo": "seminario", "prazo": "2026-12-10", "horario": "20:30-22:00"},
            {"disciplina": "Banco de Dados", "tipo": "trabalho", "prazo": "2026-12-14", "horario": "23:59"},
        ],
    }


def _desenhar_foto_torta_quadro(destino: Path) -> dict:
    # Fundo levemente acinzentado simulando foto de quadro branco com inclinação e ruído
    base = Image.new("RGB", (1120, 740), (236, 239, 242))
    draw = ImageDraw.Draw(base)
    draw.rectangle([24, 24, 1096, 716], fill=(244, 246, 247), outline=(120, 125, 132), width=8)

    f_tit = _fonte(32, negrito=True)
    f_txt = _fonte(26)
    f_det = _fonte(22)

    draw.text((70, 65), "AVISOS NO QUADRO — TURMA NOTURNA (2026)", fill=(22, 48, 120), font=f_tit)
    draw.line([(70, 115), (960, 115)], fill=(22, 48, 120), width=3)

    linhas = [
        ("1) Engenharia de Software — Entrega da Sprint 3", "Prazo: 04/12/2026 até 18:00 (repositório Git)"),
        ("2) Redes de Computadores — Prova Final", "Data: 09/12/2026 | Horário: 14:00-16:00 (Sala B12)"),
        ("3) Inteligência Artificial — Trabalho de Classificação", "Envio até 16/12/2026 às 23:59 pelo AVA"),
    ]
    y = 170
    for titulo, detalhe in linhas:
        draw.text((80, y), titulo, fill=(25, 28, 35), font=f_txt)
        draw.text((115, y + 42), detalhe, fill=(140, 35, 35), font=f_det)
        y += 145

    rot = base.rotate(6.2, expand=True, fillcolor=(170, 174, 178))
    rot = _adicionar_ruido(rot, intensidade=11, seed=101)
    rot = rot.filter(ImageFilter.GaussianBlur(radius=0.55))
    arquivo = destino / "foto_torta_quadro.png"
    rot.save(arquivo, "PNG")

    texto_doc = (
        "AVISOS NO QUADRO — TURMA NOTURNA (2026)\n"
        "1) Engenharia de Software — Entrega da Sprint 3\n"
        "Prazo: 04/12/2026 até 18:00 (repositório Git)\n"
        "2) Redes de Computadores — Prova Final\n"
        "Data: 09/12/2026 | Horário: 14:00-16:00 (Sala B12)\n"
        "3) Inteligência Artificial — Trabalho de Classificação\n"
        "Envio até 16/12/2026 às 23:59 pelo AVA"
    )
    return {
        "id": "foto_torta_quadro",
        "categoria": "foto_torta",
        "descricao": "Foto inclinada (6,2 graus) com ruído e desfoque leve de avisos em quadro branco",
        "imagem": arquivo.name,
        "pdf": None,
        "tem_texto_pdf": False,
        "texto_documento": texto_doc,
        "itens": [
            {"disciplina": "Engenharia de Software", "tipo": "entrega", "prazo": "2026-12-04", "horario": "18:00"},
            {"disciplina": "Redes de Computadores", "tipo": "prova", "prazo": "2026-12-09", "horario": "14:00-16:00"},
            {"disciplina": "Inteligência Artificial", "tipo": "trabalho", "prazo": "2026-12-16", "horario": "23:59"},
        ],
    }


def _desenhar_texto_pequeno_edital(destino: Path) -> dict:
    img = Image.new("RGB", (1180, 640), (252, 252, 250))
    draw = ImageDraw.Draw(img)
    f_tit = _fonte(18, negrito=True)
    f_peq = _fonte(13)
    f_peq_b = _fonte(13, negrito=True)

    draw.rectangle([30, 25, 1150, 610], outline=(180, 180, 180), width=1)
    draw.text((50, 42), "EDITAL Nº 14/2026 — CRONOGRAMA COMPLEMENTAR DE AVALIAÇÕES, MONITORIAS E ENTREGAS", fill=(15, 15, 15), font=f_tit)

    blocos = [
        "Art. 1º O presente edital estabelece as datas oficiais de encerramento do período letivo de 2026 para as turmas de graduação.",
        "Art. 2º As atividades listadas abaixo possuem comparecimento ou submissão obrigatória nos horários especificados em horário de Brasília:",
        "   2.1. Probabilidade e Estatística — Prova Substitutiva presencial em 05/12/2026, das 09:00 às 11:30, no Auditório Central.",
        "   2.2. Álgebra Linear — Sessão de Monitoria intensiva de revisão em 08/12/2026, das 17:30 às 19:00, na Sala 204.",
        "   2.3. Arquitetura de Computadores — Entrega do relatório final de laboratório em 11/12/2026 até 21:00 via sistema acadêmico.",
        "Art. 3º Não serão aceitos envios após o horário limite. Dúvidas administrativas devem ser encaminhadas à secretaria acadêmica.",
        "Parágrafo único. O estudante deve portar documento oficial com foto nas avaliações presenciais e manter comprovante de protocolo.",
    ]
    y = 95
    for idx, linha in enumerate(blocos):
        fonte = f_peq_b if linha.strip().startswith("2.") else f_peq
        draw.text((55, y), linha, fill=(35, 35, 35), font=fonte)
        y += 58 if idx in (1, 4) else 44

    arquivo = destino / "texto_pequeno_edital.png"
    img.save(arquivo, "PNG")

    texto_doc = (
        "EDITAL Nº 14/2026 — CRONOGRAMA COMPLEMENTAR DE AVALIAÇÕES, MONITORIAS E ENTREGAS\n"
        + "\n".join(b.strip() for b in blocos)
    )
    return {
        "id": "texto_pequeno_edital",
        "categoria": "texto_pequeno",
        "descricao": "Documento denso em fonte pequena (13px) no formato de edital acadêmico",
        "imagem": arquivo.name,
        "pdf": None,
        "tem_texto_pdf": False,
        "texto_documento": texto_doc,
        "itens": [
            {"disciplina": "Probabilidade e Estatística", "tipo": "prova", "prazo": "2026-12-05", "horario": "09:00-11:30"},
            {"disciplina": "Álgebra Linear", "tipo": "monitoria", "prazo": "2026-12-08", "horario": "17:30-19:00"},
            {"disciplina": "Arquitetura de Computadores", "tipo": "entrega", "prazo": "2026-12-11", "horario": "21:00"},
        ],
    }


def _desenhar_pdf_escaneado_ementa(destino: Path) -> dict:
    # Página A4 simulando scan de documento impresso (sem camada de texto no PDF)
    img = Image.new("RGB", (1180, 1520), (246, 244, 238))
    draw = ImageDraw.Draw(img)
    f_h1 = _fonte(30, negrito=True)
    f_h2 = _fonte(23, negrito=True)
    f_p = _fonte(21)

    draw.text((85, 80), "DEPARTAMENTO DE CIÊNCIAS EXATAS — SEMESTRE 2026/2", fill=(30, 30, 30), font=f_h1)
    draw.line([(85, 130), (1095, 130)], fill=(60, 60, 60), width=2)
    draw.text((85, 165), "EMENTA E CRONOGRAMA IMPRESSO (CÓPIA DIGITALIZADA)", fill=(50, 50, 50), font=f_h2)

    secoes = [
        ("Disciplina: Cálculo Numérico", [
            "- Prova P3 (Métodos Iterativos e Integração): 02/12/2026, horário 08:00-10:00.",
            "- Trabalho Computacional (Python/SciPy): entrega até 12/12/2026 às 23:59.",
        ]),
        ("Disciplina: Física Experimental", [
            "- Aula Prática de Óptica em Laboratório: 04/12/2026, das 10:00 às 12:00.",
        ]),
    ]
    y = 260
    for titulo, bullets in secoes:
        draw.text((85, y), titulo, fill=(20, 20, 25), font=f_h2)
        y += 55
        for b in bullets:
            draw.text((110, y), b, fill=(35, 35, 35), font=f_p)
            y += 52
        y += 65

    draw.rectangle([85, y + 30, 1095, y + 140], outline=(110, 110, 110), width=2)
    draw.text((110, y + 60), "Carimbo da Secretaria: Documento validado para o calendário acadêmico de 2026.", fill=(75, 75, 75), font=_fonte(19))

    scan = img.rotate(-2.1, expand=False, fillcolor=(232, 230, 224))
    scan = _adicionar_ruido(scan, intensidade=10, seed=202)

    png_path = destino / "pdf_escaneado_ementa.png"
    pdf_path = destino / "pdf_escaneado_ementa.pdf"
    scan.save(png_path, "PNG")
    scan.save(pdf_path, "PDF", resolution=150.0)

    # Confirma que o PDF escaneado não tem camada de texto selecionável
    texto_extraido = (PdfReader(pdf_path).pages[0].extract_text() or "").strip()
    assert texto_extraido == "", f"Esperava PDF escaneado sem texto, obtive: {texto_extraido!r}"

    texto_doc = (
        "DEPARTAMENTO DE CIÊNCIAS EXATAS — SEMESTRE 2026/2\n"
        "EMENTA E CRONOGRAMA IMPRESSO (CÓPIA DIGITALIZADA)\n"
        "Disciplina: Cálculo Numérico\n"
        "- Prova P3 (Métodos Iterativos e Integração): 02/12/2026, horário 08:00-10:00.\n"
        "- Trabalho Computacional (Python/SciPy): entrega até 12/12/2026 às 23:59.\n"
        "Disciplina: Física Experimental\n"
        "- Aula Prática de Óptica em Laboratório: 04/12/2026, das 10:00 às 12:00."
    )
    return {
        "id": "pdf_escaneado_ementa",
        "categoria": "pdf_escaneado",
        "descricao": "PDF escaneado sem camada de texto selecionável com leve inclinação de scanner",
        "imagem": png_path.name,
        "pdf": pdf_path.name,
        "tem_texto_pdf": False,
        "texto_documento": texto_doc,
        "itens": [
            {"disciplina": "Cálculo Numérico", "tipo": "prova", "prazo": "2026-12-02", "horario": "08:00-10:00"},
            {"disciplina": "Cálculo Numérico", "tipo": "trabalho", "prazo": "2026-12-12", "horario": "23:59"},
            {"disciplina": "Física Experimental", "tipo": "aula", "prazo": "2026-12-04", "horario": "10:00-12:00"},
        ],
    }


def _desenhar_grade_horaria_semanal(destino: Path) -> dict:
    img = Image.new("RGB", (1260, 740), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    f_tit = _fonte(28, negrito=True)
    f_h = _fonte(18, negrito=True)
    f_c = _fonte(17)

    draw.text((40, 35), "GRADE HORÁRIA — SEMANA DE 30/11/2026 A 05/12/2026", fill=(20, 45, 85), font=f_tit)

    cols = ["Horário", "Seg (30/11/2026)", "Qua (02/12/2026)", "Sex (04/12/2026)"]
    col_x = [40, 240, 580, 920, 1220]
    y = 110
    draw.rectangle([col_x[0], y, col_x[-1], y + 60], fill=(224, 234, 248), outline=(100, 120, 150), width=2)
    for i, c in enumerate(cols):
        draw.line([(col_x[i], y), (col_x[i], y + 60)], fill=(100, 120, 150), width=2)
        draw.text((col_x[i] + 14, y + 18), c, fill=(15, 30, 60), font=f_h)
    y += 60

    linhas = [
        ("19:00-20:40", "Sistemas Operacionais\n(Aula expositiva)", "—", "Sistemas Operacionais\n(Prova P2: 19:00-21:00)"),
        ("20:50-22:30", "—", "Compiladores\n(Aula prática)", "—"),
    ]
    for row in linhas:
        h_row = 160
        draw.rectangle([col_x[0], y, col_x[-1], y + h_row], fill=(252, 253, 255), outline=(150, 165, 185), width=2)
        for i, cell in enumerate(row):
            draw.line([(col_x[i], y), (col_x[i], y + h_row)], fill=(150, 165, 185), width=2)
            draw.multiline_text((col_x[i] + 14, y + 48), cell, fill=(25, 25, 30), font=f_c, spacing=8)
        y += h_row

    draw.text((45, y + 35), "Nota: Na sexta-feira (04/12/2026), a Prova P2 de Sistemas Operacionais estende-se das 19:00 às 21:00.", fill=(90, 40, 40), font=_fonte(18))
    arquivo = destino / "grade_horaria_semanal.png"
    img.save(arquivo, "PNG")

    texto_doc = (
        "GRADE HORÁRIA — SEMANA DE 30/11/2026 A 05/12/2026\n"
        "Seg (30/11/2026) | 19:00-20:40 | Sistemas Operacionais (Aula expositiva)\n"
        "Qua (02/12/2026) | 20:50-22:30 | Compiladores (Aula prática)\n"
        "Sex (04/12/2026) | 19:00-21:00 | Sistemas Operacionais (Prova P2: 19:00-21:00)\n"
        "Nota: Na sexta-feira (04/12/2026), a Prova P2 de Sistemas Operacionais estende-se das 19:00 às 21:00."
    )
    return {
        "id": "grade_horaria_semanal",
        "categoria": "grade_horaria",
        "descricao": "Matriz de grade horária semanal com datas nos cabeçalhos de coluna",
        "imagem": arquivo.name,
        "pdf": None,
        "tem_texto_pdf": False,
        "texto_documento": texto_doc,
        "itens": [
            {"disciplina": "Sistemas Operacionais", "tipo": "aula", "prazo": "2026-11-30", "horario": "19:00-20:40"},
            {"disciplina": "Compiladores", "tipo": "aula", "prazo": "2026-12-02", "horario": "20:50-22:30"},
            {"disciplina": "Sistemas Operacionais", "tipo": "prova", "prazo": "2026-12-04", "horario": "19:00-21:00"},
        ],
    }


def _desenhar_aviso_coordenacao(destino: Path) -> dict:
    img = Image.new("RGB", (1020, 700), (235, 240, 245))
    draw = ImageDraw.Draw(img)
    f_head = _fonte(24, negrito=True)
    f_body = _fonte(21)
    f_small = _fonte(17)

    draw.rounded_rectangle([40, 35, 980, 660], radius=18, fill=(255, 255, 255), outline=(190, 200, 212), width=2)
    draw.rounded_rectangle([40, 35, 980, 115], radius=18, fill=(28, 92, 76))
    draw.text((70, 62), "Comunicado Oficial — Coordenação Acadêmica (Dezembro/2026)", fill=(255, 255, 255), font=f_head)

    draw.rounded_rectangle([75, 155, 945, 365], radius=12, fill=(255, 248, 232), outline=(224, 175, 80), width=2)
    draw.multiline_text(
        (100, 180),
        "ATENÇÃO — REMARCAÇÃO DE PROVA:\n"
        "A prova de Direito Constitucional foi remarcada de 06/12/2026\n"
        "para 13/12/2026, das 10:00 às 12:00, na Sala 301.\n"
        "Desconsidere a data anterior publicada no portal.",
        fill=(45, 35, 20),
        font=f_body,
        spacing=12,
    )

    draw.rounded_rectangle([75, 405, 945, 575], radius=12, fill=(238, 247, 244), outline=(120, 178, 160), width=2)
    draw.multiline_text(
        (100, 435),
        "CONFIRMAÇÃO DE SEMINÁRIO:\n"
        "O seminário de Metodologia Científica mantém-se confirmado\n"
        "para o dia 15/12/2026 às 19:30 no Auditório B.",
        fill=(25, 45, 40),
        font=f_body,
        spacing=12,
    )

    draw.text((75, 610), "Enviado em 28/11/2026 — Secretaria de Graduação", fill=(110, 115, 125), font=f_small)
    arquivo = destino / "aviso_coordenacao_print.png"
    img.save(arquivo, "PNG")

    texto_doc = (
        "Comunicado Oficial — Coordenação Acadêmica (Dezembro/2026)\n"
        "ATENÇÃO — REMARCAÇÃO DE PROVA:\n"
        "A prova de Direito Constitucional foi remarcada de 06/12/2026 para 13/12/2026, das 10:00 às 12:00, na Sala 301.\n"
        "Desconsidere a data anterior publicada no portal.\n"
        "CONFIRMAÇÃO DE SEMINÁRIO:\n"
        "O seminário de Metodologia Científica mantém-se confirmado para o dia 15/12/2026 às 19:30 no Auditório B."
    )
    return {
        "id": "aviso_coordenacao_print",
        "categoria": "comunicado_print",
        "descricao": "Captura de tela de comunicado textual com remarcação de data de prova",
        "imagem": arquivo.name,
        "pdf": None,
        "tem_texto_pdf": False,
        "texto_documento": texto_doc,
        "itens": [
            {"disciplina": "Direito Constitucional", "tipo": "prova", "prazo": "2026-12-13", "horario": "10:00-12:00"},
            {"disciplina": "Metodologia Científica", "tipo": "seminario", "prazo": "2026-12-15", "horario": "19:30"},
        ],
    }


def _desenhar_pdf_hibrido_cronograma(destino: Path) -> dict:
    # PDF híbrido: camada de texto selecionável + página visual com fonte compacta
    img = Image.new("RGB", (1180, 1480), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    f_h1 = _fonte(26, negrito=True)
    f_sub = _fonte(17)
    f_cell = _fonte(15)
    f_head = _fonte(16, negrito=True)

    draw.text((70, 70), "CRONOGRAMA INTEGRADO DE ENTREGAS E AVALIAÇÕES — 2026/2", fill=(18, 42, 82), font=f_h1)
    draw.text((70, 115), "Faculdade de Tecnologia | Documento PDF digital com tabela compacta", fill=(85, 95, 110), font=f_sub)

    col_x = [70, 420, 640, 860, 1110]
    headers = ["Disciplina", "Atividade", "Data Limite", "Horário"]
    rows = [
        ["Programação Web", "Entrega Projeto API", "06/12/2026", "23:59"],
        ["Banco de Dados II", "Prova Prática SQL", "11/12/2026", "19:00-21:00"],
        ["Segurança da Informação", "Seminário OWASP", "17/12/2026", "20:00-21:30"],
    ]

    y = 185
    draw.rectangle([col_x[0], y, col_x[-1], y + 54], fill=(232, 238, 246), outline=(100, 115, 135), width=2)
    for i, h in enumerate(headers):
        draw.line([(col_x[i], y), (col_x[i], y + 54)], fill=(100, 115, 135), width=2)
        draw.text((col_x[i] + 12, y + 17), h, fill=(20, 30, 50), font=f_head)
    y += 54

    for row in rows:
        draw.rectangle([col_x[0], y, col_x[-1], y + 56], fill=(255, 255, 255), outline=(160, 170, 185), width=1)
        for i, val in enumerate(row):
            draw.line([(col_x[i], y), (col_x[i], y + 56)], fill=(160, 170, 185), width=1)
            draw.text((col_x[i] + 12, y + 18), val, fill=(30, 30, 35), font=f_cell)
        y += 56

    draw.text((70, y + 40), "Instrução: Utilize o texto digital e a tabela acima para conferir os prazos oficiais da turma.", fill=(75, 80, 90), font=_fonte(15))

    png_path = destino / "pdf_hibrido_cronograma.png"
    pdf_path = destino / "pdf_hibrido_cronograma.pdf"
    img.save(png_path, "PNG")

    linhas_pdf = [
        "CRONOGRAMA INTEGRADO DE ENTREGAS E AVALIACOES - 2026/2",
        "Faculdade de Tecnologia | Documento PDF digital com tabela compacta",
        "Disciplina | Atividade | Data Limite | Horario",
        "Programação Web | Entrega Projeto API | 06/12/2026 | 23:59",
        "Banco de Dados II | Prova Prática SQL | 11/12/2026 | 19:00-21:00",
        "Segurança da Informação | Seminário OWASP | 17/12/2026 | 20:00-21:30",
        "Instrução: Utilize o texto digital e a tabela acima para conferir os prazos oficiais da turma.",
    ]
    _escrever_pdf_texto(pdf_path, linhas_pdf)
    texto_extraido = (PdfReader(pdf_path).pages[0].extract_text() or "").strip()
    assert "Banco de Dados II" in texto_extraido, f"Texto inesperado no PDF híbrido: {texto_extraido!r}"

    return {
        "id": "pdf_hibrido_cronograma",
        "categoria": "pdf_hibrido",
        "descricao": "PDF híbrido (texto selecionável + imagem da página) com tabela compacta",
        "imagem": png_path.name,
        "pdf": pdf_path.name,
        "tem_texto_pdf": True,
        "texto_documento": "\n".join(linhas_pdf),
        "itens": [
            {"disciplina": "Programação Web", "tipo": "entrega", "prazo": "2026-12-06", "horario": "23:59"},
            {"disciplina": "Banco de Dados II", "tipo": "prova", "prazo": "2026-12-11", "horario": "19:00-21:00"},
            {"disciplina": "Segurança da Informação", "tipo": "seminario", "prazo": "2026-12-17", "horario": "20:00-21:30"},
        ],
    }


def _desenhar_pdf_hibrido_protocolo_tcc(destino: Path) -> dict:
    img = Image.new("RGB", (1180, 1480), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    f_h1 = _fonte(25, negrito=True)
    f_h2 = _fonte(19, negrito=True)
    f_p = _fonte(16)

    draw.rectangle([60, 60, 1120, 145], fill=(35, 48, 72))
    draw.text((85, 86), "PROTOCOLO OFICIAL DE BANCA E LEITURAS — SEMESTRE 2026/2", fill=(255, 255, 255), font=f_h1)

    linhas = [
        "1. Trabalho de Conclusão de Curso — Entrega da versão final em PDF na secretaria até 09/12/2026 às 17:00.",
        "2. Trabalho de Conclusão de Curso — Seminário de defesa perante banca avaliadora em 18/12/2026, das 14:00 às 15:30.",
        "3. Ética Profissional — Sessão de leitura dirigida e debate do código profissional em 03/12/2026, das 18:30 às 19:30.",
    ]
    draw.text((75, 190), "Calendário de Cumprimento Obrigatório:", fill=(20, 30, 50), font=f_h2)
    y = 245
    for linha in linhas:
        draw.text((85, y), linha, fill=(30, 30, 35), font=f_p)
        y += 70

    draw.text((75, y + 40), "Protocolo nº 2026-TCC-089 | Coordenação de Graduação.", fill=(95, 100, 110), font=_fonte(15))

    png_path = destino / "pdf_hibrido_protocolo_tcc.png"
    pdf_path = destino / "pdf_hibrido_protocolo_tcc.pdf"
    img.save(png_path, "PNG")

    linhas_pdf = [
        "PROTOCOLO OFICIAL DE BANCA E LEITURAS - SEMESTRE 2026/2",
        "Calendário de Cumprimento Obrigatório:",
        *linhas,
        "Protocolo nº 2026-TCC-089 | Coordenação de Graduação.",
    ]
    _escrever_pdf_texto(pdf_path, linhas_pdf)
    texto_extraido = (PdfReader(pdf_path).pages[0].extract_text() or "").strip()
    assert "Ética Profissional" in texto_extraido, f"Texto inesperado no PDF protocolo: {texto_extraido!r}"

    return {
        "id": "pdf_hibrido_protocolo_tcc",
        "categoria": "pdf_hibrido",
        "descricao": "PDF híbrido (texto selecionável + imagem da página) simulando protocolo de TCC e leitura",
        "imagem": png_path.name,
        "pdf": pdf_path.name,
        "tem_texto_pdf": True,
        "texto_documento": "\n".join(linhas_pdf),
        "itens": [
            {"disciplina": "Trabalho de Conclusão de Curso", "tipo": "entrega", "prazo": "2026-12-09", "horario": "17:00"},
            {"disciplina": "Trabalho de Conclusão de Curso", "tipo": "seminario", "prazo": "2026-12-18", "horario": "14:00-15:30"},
            {"disciplina": "Ética Profissional", "tipo": "leitura", "prazo": "2026-12-03", "horario": "18:30-19:30"},
        ],
    }


def gerar() -> Path:
    DESTINO.mkdir(parents=True, exist_ok=True)
    casos = [
        _desenhar_tabela_calendario(DESTINO),
        _desenhar_foto_torta_quadro(DESTINO),
        _desenhar_texto_pequeno_edital(DESTINO),
        _desenhar_pdf_escaneado_ementa(DESTINO),
        _desenhar_grade_horaria_semanal(DESTINO),
        _desenhar_aviso_coordenacao(DESTINO),
        _desenhar_pdf_hibrido_cronograma(DESTINO),
        _desenhar_pdf_hibrido_protocolo_tcc(DESTINO),
    ]
    gabarito = {
        "versao": "6.1",
        "descricao": "Fixtures visuais e PDFs (escaneados e híbridos) para avaliação de extração multimodal.",
        "total_casos": len(casos),
        "total_itens": sum(len(c["itens"]) for c in casos),
        "casos": casos,
    }
    saida = GABARITO_SAIDA
    saida.write_text(json.dumps(gabarito, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return saida


if __name__ == "__main__":
    caminho = gerar()
    dados = json.loads(caminho.read_text(encoding="utf-8"))
    print(f"Fixtures geradas em {DESTINO}: {dados['total_casos']} casos, {dados['total_itens']} itens.")
