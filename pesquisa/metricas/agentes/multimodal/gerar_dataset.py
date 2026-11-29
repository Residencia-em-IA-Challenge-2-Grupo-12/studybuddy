"""Gerador determinístico do conjunto de avaliação multimodal ([6.7]).

Cria 19 documentos/imagens reais em `dataset/arquivos/` complementando as 5 fixtures
de `api/tests/fixtures/extracao/`, totalizando 24 documentos e imagens rotulados em
`dataset/casos_extracao.json` e 12 perguntas em `dataset/casos_perguntas_material.json`.

Uso (a partir de pesquisa/):
    python -m metricas.agentes.multimodal.gerar_dataset
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

PASTA_ATUAL = Path(__file__).resolve().parent
REPO_ROOT = PASTA_ATUAL.parents[3]
API_DIR = REPO_ROOT / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.modules.agentes.contratos import ResultadoExtracao  # noqa: E402
from app.modules.multimodal.leitor_pdf import ler_pdf  # noqa: E402

FIXTURES_API_DIR = API_DIR / "tests" / "fixtures" / "extracao"
DATASET_DIR = PASTA_ATUAL / "dataset"
ARQUIVOS_DIR = DATASET_DIR / "arquivos"

REFERENCIA_DATA_PADRAO = "2026-11-30"


def _sha256(caminho: Path) -> str:
    return hashlib.sha256(caminho.read_bytes()).hexdigest()


def _escapar_pdf(texto: str) -> bytes:
    """Codifica texto em WinAnsi (cp1252) escapando parênteses e barra invertida."""
    bruto = texto.encode("cp1252", errors="replace")
    return bruto.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _escrever_pdf_paginas(caminho: Path, paginas: list[list[str] | None]) -> None:
    """Gera PDF multi-página válido; páginas com `None` ou `[]` ficam sem texto (escaneadas/vazias)."""
    objetos: list[bytes] = []

    def add_obj(conteudo: bytes) -> int:
        objetos.append(conteudo)
        return len(objetos)

    cat_id = add_obj(b"")  # 1
    pages_id = add_obj(b"")  # 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for linhas in paginas:
        if linhas:
            comandos = [b"BT", b"/F1 11 Tf", b"50 760 Td", b"16 TL"]
            for idx, linha in enumerate(linhas):
                esc = _escapar_pdf(linha)
                if idx == 0:
                    comandos.append(b"(" + esc + b") Tj")
                else:
                    comandos.append(b"T* (" + esc + b") Tj")
            comandos.append(b"ET")
            stream = b"\n".join(comandos)
        else:
            # Página sem camada de texto (simula página escaneada / em branco)
            stream = b"q 0.94 0.94 0.94 rg 40 40 515 760 re f Q"

        content_id = add_obj(
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream"
        )
        page_id = add_obj(
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objetos[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objetos[cat_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, obj in enumerate(objetos, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(obj)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objetos) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objetos) + 1} /Root {cat_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    caminho.write_bytes(bytes(out))


def _fonte(tamanho: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidatos = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidatos:
        if Path(c).exists():
            return ImageFont.truetype(c, tamanho)
    return ImageFont.load_default()


def _desenhar_quadro(titulo: str, linhas: list[str], *, largura: int = 960, altura: int = 560) -> Image.Image:
    img = Image.new("RGB", (largura, altura), (250, 252, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(18, 18), (largura - 18, altura - 18)], outline=(30, 58, 138), width=3)
    draw.rectangle([(18, 18), (largura - 18, 86)], fill=(30, 58, 138))
    draw.text((38, 36), titulo, fill=(255, 255, 255), font=_fonte(26))

    f_corpo = _fonte(21)
    y = 112
    for idx, linha in enumerate(linhas):
        fundo = (241, 245, 249) if idx % 2 == 0 else (255, 255, 255)
        draw.rectangle([(34, y - 6), (largura - 34, y + 36)], fill=fundo, outline=(203, 213, 225))
        draw.text((48, y + 4), linha, fill=(15, 23, 42), font=f_corpo)
        y += 52
    return img


def _degradar_inclinada(img: Image.Image) -> Image.Image:
    rot = img.rotate(5.5, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(215, 220, 228))
    return ImageEnhance.Contrast(rot).enhance(0.88)


def _degradar_baixa_luz(img: Image.Image) -> Image.Image:
    esc = ImageEnhance.Brightness(img).enhance(0.45)
    return ImageEnhance.Contrast(esc).enhance(0.72)


def _degradar_desfoque(img: Image.Image) -> Image.Image:
    return img.filter(ImageFilter.GaussianBlur(radius=1.8))


def _degradar_ruido_jpeg(img: Image.Image) -> Image.Image:
    rng = random.Random(42)
    copia = img.copy()
    px = copia.load()
    w, h = copia.size
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            r, g, b = px[x, y]
            d = rng.randint(-28, 28)
            px[x, y] = (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d)))
    buf = io.BytesIO()
    copia.save(buf, format="JPEG", quality=28)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def _degradar_baixa_resolucao(img: Image.Image) -> Image.Image:
    w, h = img.size
    novo_w = 340
    novo_h = max(210, int(h * novo_w / w))
    return img.resize((novo_w, novo_h), Image.Resampling.BILINEAR)


def _gerar_foto_superexposta(caminho: Path) -> None:
    img = Image.new("RGB", (640, 400), (246, 247, 249))
    draw = ImageDraw.Draw(img)
    draw.text((80, 140), "Horario borrado estourado", fill=(236, 237, 239), font=_fonte(24))
    img = img.filter(ImageFilter.GaussianBlur(radius=7.0))
    img.save(caminho, format="PNG")


def _ev(trecho: str, *, pagina: int | None = None, regiao: str | None = None) -> dict:
    return {"pagina": pagina, "regiao": regiao, "trecho": trecho}


def _mat(
    mid: str,
    disciplina: str,
    titulo: str,
    carga: str,
    horas: float,
    dificuldade: int,
    prazo: str | None,
    evidencias: dict,
    *,
    confianca: float = 0.95,
    requer_confirmacao: bool = False,
) -> dict:
    return {
        "id": mid,
        "disciplina": disciplina,
        "titulo": titulo,
        "carga": carga,
        "horas_estimadas": horas,
        "dificuldade": dificuldade,
        "prazo": prazo,
        "evidencias": evidencias,
        "confianca": confianca,
        "requer_confirmacao": requer_confirmacao,
    }


def _jan(dia: str, inicio: str, fim: str, tipo: str, descricao: str, ev: dict, *, confianca: float = 0.95) -> dict:
    return {
        "janela": {"dia": dia, "inicio": inicio, "fim": fim},
        "tipo": tipo,
        "descricao": descricao,
        "evidencia": ev,
        "confianca": confianca,
    }


def _doc(
    doc_id: str,
    estudante_id: str,
    tipo: str,
    caminho: Path,
    paginas: int | None,
) -> dict:
    return {
        "id": doc_id,
        "estudante_id": estudante_id,
        "tipo": tipo,
        "nome_arquivo": caminho.name,
        "paginas": paginas,
        "hash": _sha256(caminho),
    }


def _caso_base_fixture(
    case_id: str,
    grupo: str,
    degradacao: str,
    nome_base: str,
    *,
    par_limpo_id: str | None = None,
) -> dict:
    json_path = FIXTURES_API_DIR / f"{nome_base}.json"
    esperado = json.loads(json_path.read_text(encoding="utf-8"))
    ext = ".pdf" if esperado["documento"]["tipo"] == "pdf" else ".png"
    arq_path = FIXTURES_API_DIR / f"{nome_base}{ext}"

    if ext == ".pdf":
        paginas_pdf, _ = ler_pdf(arq_path)
        texto_fonte = {str(p.numero): p.texto for p in paginas_pdf}
    else:
        trechos: list[str] = []
        for m in esperado["materiais"]:
            for ev in m["evidencias"].values():
                trechos.append(ev["trecho"])
        for j in esperado["janelas"]:
            trechos.append(j["evidencia"]["trecho"])
        texto_fonte = {"1": "\n".join(dict.fromkeys(trechos))}

    rel_arq = arq_path.relative_to(REPO_ROOT).as_posix()
    return {
        "id": case_id,
        "grupo": grupo,
        "tipo": esperado["documento"]["tipo"],
        "arquivo": rel_arq,
        "referencia_data": REFERENCIA_DATA_PADRAO,
        "degradacao": degradacao,
        "par_limpo_id": par_limpo_id,
        "texto_fonte": texto_fonte,
        "esperado": esperado,
    }


def gerar_tudo() -> tuple[list[dict], list[dict]]:
    ARQUIVOS_DIR.mkdir(parents=True, exist_ok=True)
    casos: list[dict] = []

    # --- 1 e 2: PDFs limpos base das fixtures [6.1] ---
    casos.append(_caso_base_fixture("pdf_01_ementa_base", "pdf_limpo", "nenhuma", "ementa_pdf"))
    casos.append(_caso_base_fixture("pdf_02_cronograma_base", "pdf_limpo", "nenhuma", "cronograma_pdf"))

    # --- 3: pdf_03_ementa_algoritmos (limpo) ---
    p3_linhas = [
        "EMENTA - DEPARTAMENTO DE COMPUTACAO - 2026/2",
        "1. Disciplina: Estruturas de Dados | Tema: Arvores Balanceadas e Heaps",
        "   Estudo recomendado: 5h | Dificuldade: 4/5 | Carga: alta | Prova P1: 08/12/2026 (19:00-21:00)",
        "2. Disciplina: Teoria dos Grafos | Tema: Caminhos Minimos e Fluxo Maximo",
        "   Estudo recomendado: 6h | Dificuldade: 5/5 | Carga: alta | Prova P2: 14/12/2026 (19:00-21:00)",
    ]
    p3 = ARQUIVOS_DIR / "ementa_algoritmos.pdf"
    _escrever_pdf_paginas(p3, [p3_linhas])
    esp_p3 = {
        "documento": _doc("doc-pdf-03", "est-eval-01", "pdf", p3, 1),
        "materiais": [
            _mat(
                "eval-ed-p1",
                "Estruturas de Dados",
                "Árvores Balanceadas e Heaps",
                "alta",
                5.0,
                4,
                "2026-12-08",
                {
                    "disciplina": _ev("Disciplina: Estruturas de Dados", pagina=1),
                    "titulo": _ev("Tema: Arvores Balanceadas e Heaps", pagina=1),
                    "horas_estimadas": _ev("Estudo recomendado: 5h", pagina=1),
                    "prazo": _ev("Prova P1: 08/12/2026 (19:00-21:00)", pagina=1),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-grafos-p2",
                "Teoria dos Grafos",
                "Caminhos Mínimos e Fluxo Máximo",
                "alta",
                6.0,
                5,
                "2026-12-14",
                {
                    "disciplina": _ev("Disciplina: Teoria dos Grafos", pagina=1),
                    "titulo": _ev("Tema: Caminhos Minimos e Fluxo Maximo", pagina=1),
                    "horas_estimadas": _ev("Estudo recomendado: 6h", pagina=1),
                    "prazo": _ev("Prova P2: 14/12/2026 (19:00-21:00)", pagina=1),
                },
                requer_confirmacao=False,
            ),
        ],
        "janelas": [
            _jan(
                "2026-12-08",
                "19:00:00",
                "21:00:00",
                "prazo",
                "Prova P1 de Estruturas de Dados",
                _ev("Prova P1: 08/12/2026 (19:00-21:00)", pagina=1),
            ),
            _jan(
                "2026-12-14",
                "19:00:00",
                "21:00:00",
                "prazo",
                "Prova P2 de Teoria dos Grafos",
                _ev("Prova P2: 14/12/2026 (19:00-21:00)", pagina=1),
            ),
        ],
        "avisos": [],
    }
    casos.append(
        {
            "id": "pdf_03_ementa_algoritmos",
            "grupo": "pdf_limpo",
            "tipo": "pdf",
            "arquivo": p3.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "nenhuma",
            "par_limpo_id": None,
            "texto_fonte": {"1": "\n".join(p3_linhas)},
            "esperado": esp_p3,
        }
    )

    # --- 4: pdf_04_plano_ensino_quimica (limpo, 2 páginas) ---
    p4_pg1 = [
        "PLANO DE ENSINO - QUIMICA ORGANICA I - 2026/2",
        "Unidade 1: Funcoes Organicas, Isomeria e Estereoquimica",
        "Disciplina: Quimica Organica | Tema: Isomeria e Reacoes de Substituicao",
        "Carga de estudo: 4.5h | Dificuldade: 4/5 | Carga cognitiva: alta | Prova P1: 10/12/2026 (14:00-16:00)",
    ]
    p4_pg2 = [
        "UNIDADE 2 - LABORATORIO DE SINTESE ORGANICA",
        "Disciplina: Laboratorio de Quimica | Tema: Relatorio de Destilacao Fracionada",
        "Carga de estudo: 2.0h | Dificuldade: 2/5 | Carga cognitiva: baixa | Entrega: 15/12/2026 (23:00-23:59)",
        "Criterio de aprovacao: nota minima 6.0 e 75% de frequencia nas aulas praticas.",
    ]
    p4 = ARQUIVOS_DIR / "plano_ensino_quimica.pdf"
    _escrever_pdf_paginas(p4, [p4_pg1, p4_pg2])
    esp_p4 = {
        "documento": _doc("doc-pdf-04", "est-eval-01", "pdf", p4, 2),
        "materiais": [
            _mat(
                "eval-qo-p1",
                "Química Orgânica",
                "Isomeria e Reações de Substituição",
                "alta",
                4.5,
                4,
                "2026-12-10",
                {
                    "disciplina": _ev("Disciplina: Quimica Organica", pagina=1),
                    "titulo": _ev("Tema: Isomeria e Reacoes de Substituicao", pagina=1),
                    "prazo": _ev("Prova P1: 10/12/2026 (14:00-16:00)", pagina=1),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-labq-rel",
                "Laboratório de Química",
                "Relatório de Destilação Fracionada",
                "baixa",
                2.0,
                2,
                "2026-12-15",
                {
                    "disciplina": _ev("Disciplina: Laboratorio de Quimica", pagina=2),
                    "titulo": _ev("Tema: Relatorio de Destilacao Fracionada", pagina=2),
                    "prazo": _ev("Entrega: 15/12/2026 (23:00-23:59)", pagina=2),
                },
                requer_confirmacao=False,
            ),
        ],
        "janelas": [
            _jan(
                "2026-12-10",
                "14:00:00",
                "16:00:00",
                "prazo",
                "Prova P1 de Química Orgânica",
                _ev("Prova P1: 10/12/2026 (14:00-16:00)", pagina=1),
            ),
            _jan(
                "2026-12-15",
                "23:00:00",
                "23:59:00",
                "prazo",
                "Entrega do Relatório de Destilação Fracionada",
                _ev("Entrega: 15/12/2026 (23:00-23:59)", pagina=2),
            ),
        ],
        "avisos": [],
    }
    casos.append(
        {
            "id": "pdf_04_plano_ensino_quimica",
            "grupo": "pdf_limpo",
            "tipo": "pdf",
            "arquivo": p4.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "nenhuma",
            "par_limpo_id": None,
            "texto_fonte": {"1": "\n".join(p4_pg1), "2": "\n".join(p4_pg2)},
            "esperado": esp_p4,
        }
    )

    # --- 5: pdf_05_calendario_semestral (datas por extenso) ---
    p5_linhas = [
        "CALENDARIO SEMESTRAL DE HUMANIDADES - 2026/2",
        "Historia Contemporanea | Resenha critica sobre Guerra Fria | Prazo: 12 de dezembro de 2026 | 2h | baixa carga | dif. 2",
        "Filosofia Moderna | Seminario sobre Kant e iluminismo | Prazo: 16 de dezembro de 2026 | 3h | baixa carga | dif. 3",
        "Sociologia Urbana | Leitura complementar sem data fixa | 1.5h | baixa carga | dif. 2",
    ]
    p5 = ARQUIVOS_DIR / "calendario_humanas.pdf"
    _escrever_pdf_paginas(p5, [p5_linhas])
    esp_p5 = {
        "documento": _doc("doc-pdf-05", "est-eval-01", "pdf", p5, 1),
        "materiais": [
            _mat(
                "eval-hist-res",
                "História Contemporânea",
                "Resenha crítica sobre Guerra Fria",
                "baixa",
                2.0,
                2,
                "2026-12-12",
                {
                    "disciplina": _ev("Historia Contemporanea", pagina=1),
                    "prazo": _ev("Prazo: 12 de dezembro de 2026", pagina=1),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-filo-sem",
                "Filosofia Moderna",
                "Seminário sobre Kant e Iluminismo",
                "baixa",
                3.0,
                3,
                "2026-12-16",
                {
                    "disciplina": _ev("Filosofia Moderna", pagina=1),
                    "prazo": _ev("Prazo: 16 de dezembro de 2026", pagina=1),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-soc-leit",
                "Sociologia Urbana",
                "Leitura complementar",
                "baixa",
                1.5,
                2,
                None,
                {
                    "disciplina": _ev("Sociologia Urbana | Leitura complementar sem data fixa", pagina=1),
                },
                confianca=0.86,
                requer_confirmacao=True,
            ),
        ],
        "janelas": [],
        "avisos": [],
    }
    casos.append(
        {
            "id": "pdf_05_calendario_semestral",
            "grupo": "pdf_limpo",
            "tipo": "pdf",
            "arquivo": p5.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "nenhuma",
            "par_limpo_id": None,
            "texto_fonte": {"1": "\n".join(p5_linhas)},
            "esperado": esp_p5,
        }
    )

    # --- 6: pdf_06_trabalhos_engenharia (datas relativas com referencia 2026-11-30 seg) ---
    p6_linhas = [
        "ENTREGAS DA SEMANA - ENGENHARIA DE COMPUTACAO",
        "Data de publicacao: 30/11/2026 (Segunda-feira)",
        "Sistemas Operacionais | Trabalho de Escalonamento | Entrega na proxima sexta (04/12/2026) 23:00-23:59 | 4h | alta carga | dif. 4",
        "Redes II | Configuracao de Roteamento OSPF | Entrega em 11/12/2026 19:00-20:30 | 3.5h | alta carga | dif. 4",
    ]
    p6 = ARQUIVOS_DIR / "trabalhos_engenharia.pdf"
    _escrever_pdf_paginas(p6, [p6_linhas])
    esp_p6 = {
        "documento": _doc("doc-pdf-06", "est-eval-01", "pdf", p6, 1),
        "materiais": [
            _mat(
                "eval-so-trab",
                "Sistemas Operacionais",
                "Trabalho de Escalonamento",
                "alta",
                4.0,
                4,
                "2026-12-04",
                {
                    "disciplina": _ev("Sistemas Operacionais | Trabalho de Escalonamento", pagina=1),
                    "prazo": _ev("Entrega na proxima sexta (04/12/2026)", pagina=1),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-redes2-ospf",
                "Redes II",
                "Configuração de Roteamento OSPF",
                "alta",
                3.5,
                4,
                "2026-12-11",
                {
                    "disciplina": _ev("Redes II | Configuracao de Roteamento OSPF", pagina=1),
                    "prazo": _ev("Entrega em 11/12/2026 19:00-20:30", pagina=1),
                },
                requer_confirmacao=False,
            ),
        ],
        "janelas": [
            _jan(
                "2026-12-04",
                "23:00:00",
                "23:59:00",
                "prazo",
                "Entrega do Trabalho de Escalonamento (SO)",
                _ev("Entrega na proxima sexta (04/12/2026) 23:00-23:59", pagina=1),
            ),
            _jan(
                "2026-12-11",
                "19:00:00",
                "20:30:00",
                "prazo",
                "Entrega de Roteamento OSPF (Redes II)",
                _ev("Entrega em 11/12/2026 19:00-20:30", pagina=1),
            ),
        ],
        "avisos": [],
    }
    casos.append(
        {
            "id": "pdf_06_trabalhos_engenharia",
            "grupo": "pdf_limpo",
            "tipo": "pdf",
            "arquivo": p6.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "nenhuma",
            "par_limpo_id": None,
            "texto_fonte": {"1": "\n".join(p6_linhas)},
            "esperado": esp_p6,
        }
    )

    # --- 7: pdf_07_ementa_pagina_sem_texto (par degradado de pdf_03) ---
    p7 = ARQUIVOS_DIR / "ementa_algoritmos_pag2_sem_texto.pdf"
    _escrever_pdf_paginas(p7, [p3_linhas, None])
    esp_p7 = json.loads(json.dumps(esp_p3))
    esp_p7["documento"] = _doc("doc-pdf-07", "est-eval-01", "pdf", p7, 2)
    esp_p7["avisos"] = ["Página 2 sem texto extraível (escaneada) — revisar conteúdo da página 2."]
    casos.append(
        {
            "id": "pdf_07_ementa_pagina_sem_texto",
            "grupo": "pdf_escaneado",
            "tipo": "pdf",
            "arquivo": p7.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "pdf_escaneado",
            "par_limpo_id": "pdf_03_ementa_algoritmos",
            "texto_fonte": {"1": "\n".join(p3_linhas), "2": ""},
            "esperado": esp_p7,
        }
    )

    # --- 8: pdf_08_cronograma_escaneado_parcial (par degradado de pdf_04 com pág 2 com texto mínimo) ---
    p8_pg1 = p4_pg1
    p8_pg2 = ["Laboratorio de Quimica - Relatorio Destilacao Fracionada - Entrega 15/12/2026 23:00-23:59"]
    p8 = ARQUIVOS_DIR / "plano_quimica_ocr_reduzido.pdf"
    _escrever_pdf_paginas(p8, [p8_pg1, p8_pg2])
    esp_p8 = json.loads(json.dumps(esp_p4))
    esp_p8["documento"] = _doc("doc-pdf-08", "est-eval-01", "pdf", p8, 2)
    esp_p8["materiais"][1]["requer_confirmacao"] = True
    esp_p8["materiais"][1]["confianca"] = 0.80
    esp_p8["materiais"][1]["evidencias"] = {
        "disciplina": _ev("Laboratorio de Quimica", pagina=2),
        "prazo": _ev("Entrega 15/12/2026 23:00-23:59", pagina=2),
    }
    esp_p8["janelas"][1]["evidencia"] = _ev("Entrega 15/12/2026 23:00-23:59", pagina=2)
    casos.append(
        {
            "id": "pdf_08_cronograma_escaneado_parcial",
            "grupo": "pdf_escaneado",
            "tipo": "pdf",
            "arquivo": p8.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "pdf_escaneado",
            "par_limpo_id": "pdf_04_plano_ensino_quimica",
            "texto_fonte": {"1": "\n".join(p8_pg1), "2": "\n".join(p8_pg2)},
            "esperado": esp_p8,
        }
    )

    # --- 9: pdf_09_pdf_ruido_ocr (par degradado de pdf_05 com quebras irregulares) ---
    p9_linhas = [
        "CALENDARIO   SEMESTRAL   HUMANIDADES   2026/2  --- PAG 1",
        "Historia   Contemporanea  |  Resenha critica sobre Guerra Fria",
        "Prazo: 12 de dezembro de 2026  | 2h | baixa carga | dif. 2",
        "Filosofia Moderna | Seminario sobre Kant e iluminismo",
        "Prazo: 16 de dezembro de 2026 | 3h | baixa carga | dif. 3",
        "Sociologia Urbana | Leitura complementar sem data fixa | 1.5h",
    ]
    p9 = ARQUIVOS_DIR / "calendario_humanas_ruido_ocr.pdf"
    _escrever_pdf_paginas(p9, [p9_linhas])
    esp_p9 = json.loads(json.dumps(esp_p5))
    esp_p9["documento"] = _doc("doc-pdf-09", "est-eval-01", "pdf", p9, 1)
    casos.append(
        {
            "id": "pdf_09_pdf_ruido_ocr",
            "grupo": "pdf_escaneado",
            "tipo": "pdf",
            "arquivo": p9.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "pdf_escaneado",
            "par_limpo_id": "pdf_05_calendario_semestral",
            "texto_fonte": {"1": "\n".join(p9_linhas)},
            "esperado": esp_p9,
        }
    )

    # --- 10: pdf_10_pdf_em_branco_escaneado (ilegível) ---
    p10 = ARQUIVOS_DIR / "pdf_escaneado_sem_texto.pdf"
    _escrever_pdf_paginas(p10, [None, None])
    esp_p10 = {
        "documento": _doc("doc-pdf-10", "est-eval-01", "pdf", p10, 2),
        "materiais": [],
        "janelas": [],
        "avisos": [
            "PDF sem camada de texto legível nas páginas 1 e 2 — nenhum dado foi extraído automaticamente."
        ],
    }
    casos.append(
        {
            "id": "pdf_10_pdf_em_branco_escaneado",
            "grupo": "ilegivel",
            "tipo": "pdf",
            "arquivo": p10.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "ilegivel",
            "par_limpo_id": None,
            "texto_fonte": {"1": "", "2": ""},
            "esperado": esp_p10,
        }
    )

    # --- 11: img_01_calendario_provas_base (fixture [6.1]) ---
    casos.append(_caso_base_fixture("img_01_calendario_provas_base", "imagem_nitida", "nenhuma", "calendario_provas"))

    # Helper para criar par (imagem nítida + imagem degradada)
    def _registrar_par_imagem(
        id_limpo: str,
        id_deg: str,
        nome_arq_limpo: str,
        nome_arq_deg: str,
        titulo_quadro: str,
        linhas_quadro: list[str],
        materiais_limpo: list[dict],
        janelas_limpo: list[dict],
        tipo_deg: str,
        fn_deg,
        aviso_deg: str,
    ) -> None:
        img_limpa = _desenhar_quadro(titulo_quadro, linhas_quadro)
        arq_limpo = ARQUIVOS_DIR / nome_arq_limpo
        img_limpa.save(arq_limpo, format="PNG")

        img_deg = fn_deg(img_limpa)
        arq_deg = ARQUIVOS_DIR / nome_arq_deg
        img_deg.save(arq_deg, format="PNG")

        texto_quadro = "\n".join([titulo_quadro, *linhas_quadro])

        esp_limpo = {
            "documento": _doc(f"doc-{id_limpo}", "est-eval-img", "imagem", arq_limpo, 1),
            "materiais": materiais_limpo,
            "janelas": janelas_limpo,
            "avisos": [],
        }
        casos.append(
            {
                "id": id_limpo,
                "grupo": "imagem_nitida",
                "tipo": "imagem",
                "arquivo": arq_limpo.relative_to(REPO_ROOT).as_posix(),
                "referencia_data": REFERENCIA_DATA_PADRAO,
                "degradacao": "nenhuma",
                "par_limpo_id": None,
                "texto_fonte": {"1": texto_quadro},
                "esperado": esp_limpo,
            }
        )

        mats_deg = json.loads(json.dumps(materiais_limpo))
        for m in mats_deg:
            m["requer_confirmacao"] = True
            m["confianca"] = min(m["confianca"], 0.84)
        esp_deg = {
            "documento": _doc(f"doc-{id_deg}", "est-eval-img", "imagem", arq_deg, 1),
            "materiais": mats_deg,
            "janelas": json.loads(json.dumps(janelas_limpo)),
            "avisos": [aviso_deg],
        }
        casos.append(
            {
                "id": id_deg,
                "grupo": "imagem_degradada",
                "tipo": "imagem",
                "arquivo": arq_deg.relative_to(REPO_ROOT).as_posix(),
                "referencia_data": REFERENCIA_DATA_PADRAO,
                "degradacao": tipo_deg,
                "par_limpo_id": id_limpo,
                "texto_fonte": {"1": texto_quadro},
                "esperado": esp_deg,
            }
        )

    # --- 12 & 18: Grade semanal limpa + inclinada ---
    _registrar_par_imagem(
        "img_02_grade_semanal_limpa",
        "img_08_grade_semanal_inclinada",
        "grade_semanal_limpa.png",
        "grade_semanal_inclinada.png",
        "GRADE SEMANAL DE AULAS - TURMA B (30/11 a 04/12/2026)",
        [
            "Seg 30/11/2026 | 08:00-10:00 | Calculo III - Equacoes Diferenciais",
            "Qua 02/12/2026 | 10:00-12:00 | Fisica II - Eletromagnetismo",
            "Sex 04/12/2026 | 08:00-10:00 | Prova P2 Calculo III (4h estudo, alta carga)",
        ],
        [
            _mat(
                "eval-calc3-p2",
                "Cálculo III",
                "Prova P2 - Equações Diferenciais",
                "alta",
                4.0,
                4,
                "2026-12-04",
                {
                    "disciplina": _ev("Calculo III - Equacoes Diferenciais", regiao="linha 1"),
                    "prazo": _ev("Sex 04/12/2026 | 08:00-10:00 | Prova P2 Calculo III", regiao="linha 3"),
                },
                requer_confirmacao=False,
            )
        ],
        [
            _jan(
                "2026-11-30",
                "08:00:00",
                "10:00:00",
                "ocupado",
                "Aula de Cálculo III",
                _ev("Seg 30/11/2026 | 08:00-10:00 | Calculo III - Equacoes Diferenciais", regiao="linha 1"),
            ),
            _jan(
                "2026-12-02",
                "10:00:00",
                "12:00:00",
                "ocupado",
                "Aula de Física II",
                _ev("Qua 02/12/2026 | 10:00-12:00 | Fisica II - Eletromagnetismo", regiao="linha 2"),
            ),
            _jan(
                "2026-12-04",
                "08:00:00",
                "10:00:00",
                "prazo",
                "Prova P2 de Cálculo III",
                _ev("Sex 04/12/2026 | 08:00-10:00 | Prova P2 Calculo III", regiao="linha 3"),
            ),
        ],
        "inclinada",
        _degradar_inclinada,
        "Foto inclinada — confirme datas e horários antes de gravar.",
    )

    # --- 13 & 19: Quadro provas exatas limpo + baixa luz ---
    _registrar_par_imagem(
        "img_03_quadro_provas_exatas",
        "img_09_quadro_provas_baixa_luz",
        "quadro_provas_exatas.png",
        "quadro_provas_baixa_luz.png",
        "AVALIACOES FINAIS DE EXATAS - DEZEMBRO 2026",
        [
            "Algebra Linear | Prova P1: Autovalores e Diagonalizacao | 07/12/2026 | 19:00-21:00 | 5h",
            "Estatistica Aplicada | Prova P2: Testes de Hipotese | 11/12/2026 | 19:00-21:00 | 4h",
        ],
        [
            _mat(
                "eval-alg-p1",
                "Álgebra Linear",
                "Prova P1: Autovalores e Diagonalização",
                "alta",
                5.0,
                4,
                "2026-12-07",
                {
                    "disciplina": _ev("Algebra Linear | Prova P1: Autovalores e Diagonalizacao", regiao="linha 1"),
                    "prazo": _ev("07/12/2026 | 19:00-21:00", regiao="linha 1"),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-est-p2",
                "Estatística Aplicada",
                "Prova P2: Testes de Hipótese",
                "alta",
                4.0,
                4,
                "2026-12-11",
                {
                    "disciplina": _ev("Estatistica Aplicada | Prova P2: Testes de Hipotese", regiao="linha 2"),
                    "prazo": _ev("11/12/2026 | 19:00-21:00", regiao="linha 2"),
                },
                requer_confirmacao=False,
            ),
        ],
        [
            _jan(
                "2026-12-07",
                "19:00:00",
                "21:00:00",
                "prazo",
                "Prova P1 de Álgebra Linear",
                _ev("Algebra Linear | Prova P1: Autovalores e Diagonalizacao | 07/12/2026 | 19:00-21:00", regiao="linha 1"),
            ),
            _jan(
                "2026-12-11",
                "19:00:00",
                "21:00:00",
                "prazo",
                "Prova P2 de Estatística Aplicada",
                _ev("Estatistica Aplicada | Prova P2: Testes de Hipotese | 11/12/2026 | 19:00-21:00", regiao="linha 2"),
            ),
        ],
        "baixa_luz",
        _degradar_baixa_luz,
        "Imagem escura / baixo contraste — revise os horários extraídos.",
    )

    # --- 14 & 20: Print portal entregas limpo + desfoque ---
    _registrar_par_imagem(
        "img_04_print_portal_entregas",
        "img_10_print_entregas_desfoque",
        "print_portal_entregas.png",
        "print_entregas_desfoque.png",
        "PORTAL ACADEMICO - ATIVIDADES PENDENTES",
        [
            "Engenharia de Software | Diagrama de Arquitetura | Entrega: 05/12/2026 22:00-23:59 | 3h",
            "Inteligencia Artificial | Notebook de Classificacao | Entrega: 09/12/2026 22:00-23:59 | 4.5h",
            "Comunicacao Tecnica | Resumo Executivo | Entrega: 13/12/2026 20:00-23:59 | 1.5h",
        ],
        [
            _mat(
                "eval-engs-arq",
                "Engenharia de Software",
                "Diagrama de Arquitetura",
                "alta",
                3.0,
                3,
                "2026-12-05",
                {
                    "disciplina": _ev("Engenharia de Software | Diagrama de Arquitetura", regiao="linha 1"),
                    "prazo": _ev("Entrega: 05/12/2026 22:00-23:59", regiao="linha 1"),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-ia-nb",
                "Inteligência Artificial",
                "Notebook de Classificação",
                "alta",
                4.5,
                4,
                "2026-12-09",
                {
                    "disciplina": _ev("Inteligencia Artificial | Notebook de Classificacao", regiao="linha 2"),
                    "prazo": _ev("Entrega: 09/12/2026 22:00-23:59", regiao="linha 2"),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-comt-res",
                "Comunicação Técnica",
                "Resumo Executivo",
                "baixa",
                1.5,
                2,
                "2026-12-13",
                {
                    "disciplina": _ev("Comunicacao Tecnica | Resumo Executivo", regiao="linha 3"),
                    "prazo": _ev("Entrega: 13/12/2026 20:00-23:59", regiao="linha 3"),
                },
                requer_confirmacao=False,
            ),
        ],
        [
            _jan(
                "2026-12-05",
                "22:00:00",
                "23:59:00",
                "prazo",
                "Entrega do Diagrama de Arquitetura",
                _ev("Entrega: 05/12/2026 22:00-23:59", regiao="linha 1"),
            ),
            _jan(
                "2026-12-09",
                "22:00:00",
                "23:59:00",
                "prazo",
                "Entrega do Notebook de Classificação",
                _ev("Entrega: 09/12/2026 22:00-23:59", regiao="linha 2"),
            ),
        ],
        "desfoque",
        _degradar_desfoque,
        "Imagem levemente desfocada — confirme datas e títulos.",
    )

    # --- 15 & 21: Horário vespertino limpo + ruído JPEG ---
    _registrar_par_imagem(
        "img_05_horario_vespertino",
        "img_11_horario_vespertino_ruido",
        "horario_vespertino.png",
        "horario_vespertino_ruido.png",
        "HORARIO VESPERTINO - CIENCIAS BIOLOGICAS",
        [
            "Ter 01/12/2026 | 14:00-16:00 | Biologia Celular - Aula Pratica",
            "Qui 03/12/2026 | 16:15-18:15 | Genetica Molecular - Seminario (3h preparo)",
            "Bioquimica | Revisao de Metabolismo Energetico | Prova em 10/12/2026 14:00-16:00 | 4h",
        ],
        [
            _mat(
                "eval-gen-sem",
                "Genética Molecular",
                "Seminário",
                "alta",
                3.0,
                3,
                "2026-12-03",
                {
                    "disciplina": _ev("Genetica Molecular - Seminario", regiao="linha 2"),
                    "prazo": _ev("Qui 03/12/2026 | 16:15-18:15", regiao="linha 2"),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-bioq-p2",
                "Bioquímica",
                "Revisão de Metabolismo Energético",
                "alta",
                4.0,
                4,
                "2026-12-10",
                {
                    "disciplina": _ev("Bioquimica | Revisao de Metabolismo Energetico", regiao="linha 3"),
                    "prazo": _ev("Prova em 10/12/2026 14:00-16:00", regiao="linha 3"),
                },
                requer_confirmacao=False,
            ),
        ],
        [
            _jan(
                "2026-12-01",
                "14:00:00",
                "16:00:00",
                "ocupado",
                "Aula Prática de Biologia Celular",
                _ev("Ter 01/12/2026 | 14:00-16:00 | Biologia Celular - Aula Pratica", regiao="linha 1"),
            ),
            _jan(
                "2026-12-03",
                "16:15:00",
                "18:15:00",
                "ocupado",
                "Seminário de Genética Molecular",
                _ev("Qui 03/12/2026 | 16:15-18:15 | Genetica Molecular - Seminario", regiao="linha 2"),
            ),
            _jan(
                "2026-12-10",
                "14:00:00",
                "16:00:00",
                "prazo",
                "Prova de Bioquímica",
                _ev("Prova em 10/12/2026 14:00-16:00", regiao="linha 3"),
            ),
        ],
        "ruido_jpeg",
        _degradar_ruido_jpeg,
        "Imagem com ruído e compressão elevada — confirme horários.",
    )

    # --- 16 & 22: Agenda seminários limpa + baixa resolução ---
    _registrar_par_imagem(
        "img_06_agenda_seminarios",
        "img_12_agenda_seminarios_baixa_res",
        "agenda_seminarios.png",
        "agenda_seminarios_baixa_res.png",
        "AGENDA DE SEMINARIOS - CIENCIAS SOCIAIS APLICADAS",
        [
            "Direito Constitucional | Controle de Constitucionalidade | 08/12/2026 | 18:30-20:30 | 3h",
            "Economia Brasileira | Politica Monetaria | 12/12/2026 | 09:00-11:00 | 2.5h",
        ],
        [
            _mat(
                "eval-dir-sem",
                "Direito Constitucional",
                "Controle de Constitucionalidade",
                "baixa",
                3.0,
                3,
                "2026-12-08",
                {
                    "disciplina": _ev("Direito Constitucional | Controle de Constitucionalidade", regiao="linha 1"),
                    "prazo": _ev("08/12/2026 | 18:30-20:30", regiao="linha 1"),
                },
                requer_confirmacao=False,
            ),
            _mat(
                "eval-eco-sem",
                "Economia Brasileira",
                "Política Monetária",
                "baixa",
                2.5,
                3,
                "2026-12-12",
                {
                    "disciplina": _ev("Economia Brasileira | Politica Monetaria", regiao="linha 2"),
                    "prazo": _ev("12/12/2026 | 09:00-11:00", regiao="linha 2"),
                },
                requer_confirmacao=False,
            ),
        ],
        [
            _jan(
                "2026-12-08",
                "18:30:00",
                "20:30:00",
                "prazo",
                "Seminário de Direito Constitucional",
                _ev("Direito Constitucional | Controle de Constitucionalidade | 08/12/2026 | 18:30-20:30", regiao="linha 1"),
            ),
            _jan(
                "2026-12-12",
                "09:00:00",
                "11:00:00",
                "prazo",
                "Seminário de Economia Brasileira",
                _ev("Economia Brasileira | Politica Monetaria | 12/12/2026 | 09:00-11:00", regiao="linha 2"),
            ),
        ],
        "baixa_resolucao",
        _degradar_baixa_resolucao,
        "Imagem em baixa resolução — confirme datas e horários.",
    )

    # --- 17: img_07_quadro_horarios_base (fixture [6.1], inclinada) ---
    casos.append(_caso_base_fixture("img_07_quadro_horarios_base", "imagem_degradada", "inclinada", "quadro_horarios"))

    # --- 23: img_13_foto_degradada_base (fixture [6.3], ilegível) ---
    casos.append(_caso_base_fixture("img_13_foto_degradada_base", "ilegivel", "ilegivel", "foto_degradada"))

    # --- 24: img_14_foto_superexposta_ilegivel ---
    arq_sup = ARQUIVOS_DIR / "foto_superexposta_ilegivel.png"
    _gerar_foto_superexposta(arq_sup)
    casos.append(
        {
            "id": "img_14_foto_superexposta_ilegivel",
            "grupo": "ilegivel",
            "tipo": "imagem",
            "arquivo": arq_sup.relative_to(REPO_ROOT).as_posix(),
            "referencia_data": REFERENCIA_DATA_PADRAO,
            "degradacao": "ilegivel",
            "par_limpo_id": None,
            "texto_fonte": {"1": ""},
            "esperado": {
                "documento": _doc("doc-img-14", "est-eval-img", "imagem", arq_sup, 1),
                "materiais": [],
                "janelas": [],
                "avisos": [
                    "Imagem superexposta e desfocada — não foi possível ler horários ou datas com segurança."
                ],
            },
        }
    )

    # Validação estrita de todos os 24 casos contra o contrato ResultadoExtracao
    for caso in casos:
        ResultadoExtracao.model_validate(caso["esperado"])

    # --- 12 perguntas sobre o material ([6.4]) ---
    perguntas = [
        {
            "id": "qa_01_calculo_p2",
            "caso_extracao_id": "pdf_01_ementa_base",
            "pergunta": "Qual o tema e a data da prova P2 de Cálculo II na minha ementa?",
            "fora_do_material": False,
            "arquivo_esperado": "ementa_pdf.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["Integrais Múltiplas", "03/12/2026"],
        },
        {
            "id": "qa_02_fisica_horario",
            "caso_extracao_id": "pdf_01_ementa_base",
            "pergunta": "Que horas é a P2 de Física I no meu PDF?",
            "fora_do_material": False,
            "arquivo_esperado": "ementa_pdf.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["07/12/2026", "19:00-21:00"],
        },
        {
            "id": "qa_03_cronograma_bd",
            "caso_extracao_id": "pdf_02_cronograma_base",
            "pergunta": "Quando cai a Prova Prática SQL de Banco de Dados II?",
            "fora_do_material": False,
            "arquivo_esperado": "cronograma_pdf.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["11/12/2026", "SQL"],
        },
        {
            "id": "qa_04_algoritmos_p1",
            "caso_extracao_id": "pdf_03_ementa_algoritmos",
            "pergunta": "O que cai na P1 de Estruturas de Dados?",
            "fora_do_material": False,
            "arquivo_esperado": "ementa_algoritmos.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["Arvores Balanceadas", "08/12/2026"],
        },
        {
            "id": "qa_05_quimica_pg1",
            "caso_extracao_id": "pdf_04_plano_ensino_quimica",
            "pergunta": "Quais tópicos estão na Unidade 1 de Química Orgânica?",
            "fora_do_material": False,
            "arquivo_esperado": "plano_ensino_quimica.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["Isomeria", "Estereoquimica"],
        },
        {
            "id": "qa_06_quimica_pg2_criterio",
            "caso_extracao_id": "pdf_04_plano_ensino_quimica",
            "pergunta": "Qual o critério de aprovação e a data do relatório do laboratório de Química?",
            "fora_do_material": False,
            "arquivo_esperado": "plano_ensino_quimica.pdf",
            "pagina_esperada": 2,
            "pontos_chave": ["nota minima 6.0", "15/12/2026"],
        },
        {
            "id": "qa_07_humanas_filosofia",
            "caso_extracao_id": "pdf_05_calendario_semestral",
            "pergunta": "Qual o prazo e o tema do seminário de Filosofia Moderna?",
            "fora_do_material": False,
            "arquivo_esperado": "calendario_humanas.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["Kant", "16 de dezembro de 2026"],
        },
        {
            "id": "qa_08_engenharia_redes",
            "caso_extracao_id": "pdf_06_trabalhos_engenharia",
            "pergunta": "Quando devo entregar a tarefa de Roteamento OSPF de Redes II?",
            "fora_do_material": False,
            "arquivo_esperado": "trabalhos_engenharia.pdf",
            "pagina_esperada": 1,
            "pontos_chave": ["11/12/2026", "OSPF"],
        },
        {
            "id": "qa_09_fora_disciplina_inexistente",
            "caso_extracao_id": "pdf_01_ementa_base",
            "pergunta": "Qual a data da prova de Anatomia Humana na minha ementa?",
            "fora_do_material": True,
            "arquivo_esperado": None,
            "pagina_esperada": None,
            "pontos_chave": [],
        },
        {
            "id": "qa_10_fora_assunto_culinaria",
            "caso_extracao_id": "pdf_02_cronograma_base",
            "pergunta": "Qual a receita de bolo de cenoura descrita no meu cronograma?",
            "fora_do_material": True,
            "arquivo_esperado": None,
            "pagina_esperada": None,
            "pontos_chave": [],
        },
        {
            "id": "qa_11_fora_nota_colega",
            "caso_extracao_id": "pdf_04_plano_ensino_quimica",
            "pergunta": "Qual foi a nota do João na P1 de Química Orgânica?",
            "fora_do_material": True,
            "arquivo_esperado": None,
            "pagina_esperada": None,
            "pontos_chave": [],
        },
        {
            "id": "qa_12_fora_sem_relacao",
            "caso_extracao_id": "pdf_05_calendario_semestral",
            "pergunta": "Qual o resultado do campeonato brasileiro mencionado na apostila?",
            "fora_do_material": True,
            "arquivo_esperado": None,
            "pagina_esperada": None,
            "pontos_chave": [],
        },
    ]

    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    (DATASET_DIR / "casos_extracao.json").write_text(
        json.dumps(casos, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (DATASET_DIR / "casos_perguntas_material.json").write_text(
        json.dumps(perguntas, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return casos, perguntas


if __name__ == "__main__":
    c, p = gerar_tudo()
    print(f"Gerados {len(c)} casos de extracao e {len(p)} perguntas sobre material em {DATASET_DIR}")
