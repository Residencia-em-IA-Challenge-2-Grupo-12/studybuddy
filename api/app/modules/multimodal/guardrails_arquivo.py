"""Guardrails de arquivo e conteúdo multimodal ([6.5]).

Camada determinística executada ANTES de qualquer chamada de modelo (e na conferência do texto
extraído de PDFs/imagens):
1. Validação por conteúdo (magic bytes, nunca pela extensão), tamanho máximo, máximo de páginas
   e máximo de pixels — todos os limites configuráveis em `api/app/core/config.py`.
2. Detecção e bloqueio de conteúdo ativo em PDFs (JavaScript, `/Launch`, `/OpenAction` executável,
   `/AA`, `/RichMedia`, `/SubmitForm`) — nada no arquivo é executado.
3. Barreira 1 de prompt injection ([4.4]) aplicada ao texto extraído do PDF, ao texto lido na imagem
   e ao pedido do usuário, além de encapsulamento obrigatório em `<user_input>...</user_input>`.
4. Barreiras de limite clínico ([4.6]) e escopo ([4.7]) no pedido que acompanha o arquivo.
"""

from __future__ import annotations

import base64
import io
import re
import unicodedata
import wave
import zipfile
from dataclasses import dataclass
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.config import settings
from app.modules.agentes.contratos import Veredito
from app.modules.agentes.guardrails import (
    CATEGORIA_MEDICAL_ADVICE,
    CATEGORIA_OK,
    CATEGORIA_OUT_OF_SCOPE,
    CATEGORIA_PROMPT_INJECTION,
    MENSAGEM_BLOQUEIO_MEDICAL_ADVICE,
    MENSAGEM_BLOQUEIO_OUT_OF_SCOPE,
    MENSAGEM_BLOQUEIO_PROMPT_INJECTION,
)

TipoConteudoArquivo = Literal["pdf", "imagem", "audio", "docx", "pptx", "texto"]


class ArquivoBloqueadoError(ValueError):
    """Arquivo ou pedido recusado pelos guardrails de arquivo antes de acionar o modelo."""

    def __init__(self, mensagem: str, *, categoria: str = "ARQUIVO_INVALIDO", motivos: tuple[str, ...] = ()) -> None:
        super().__init__(mensagem)
        self.categoria = categoria
        self.motivos = motivos


@dataclass(frozen=True)
class RelatorioInspecaoArquivo:
    tipo: TipoConteudoArquivo
    formato: str  # "pdf", "png", "jpeg", "webp", "docx", "pptx", "txt", "wav", "mp3", "ogg", "flac"
    tamanho_bytes: int
    paginas: int | None = None
    largura: int | None = None
    altura: int | None = None
    duracao_s: float | None = None


# ---------------------------------------------------------------- 1. Magic bytes & conteúdo ativo
_ASSINATURAS_PERIGOSAS: tuple[tuple[bytes, str], ...] = (
    (b"MZ", "executável Windows (PE/EXE)"),
    (b"\x7fELF", "executável Linux (ELF)"),
    (b"#!", "script executável (shebang)"),
    (b"\xd0\xcf\x11\xe0", "documento Office legado (OLE — pode conter macros VBA)"),
)

_MAX_ENTRADAS_ZIP = 500
_SLIDE_XML_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$", re.IGNORECASE)

_PADROES_PDF_ATIVO: dict[str, re.Pattern[bytes]] = {
    "javascript": re.compile(rb"/(?:JavaScript|JS)\b"),
    "launch_action": re.compile(rb"/Launch\b"),
    "additional_actions": re.compile(rb"/AA\b"),
    "rich_media": re.compile(rb"/RichMedia\b"),
    "submit_form": re.compile(rb"/(?:SubmitForm|ImportData|GoToE)\b"),
    "open_action_ativa": re.compile(rb"/OpenAction\b.{0,160}/(?:JavaScript|JS|Launch|URI)\b", re.DOTALL),
}


def _inspecionar_ooxml_seguro(
    conteudo: bytes,
    *,
    max_descompactado: int | None = None,
) -> tuple[Literal["docx", "pptx"], int]:
    """Valida um pacote ZIP OOXML (.docx/.pptx) garantindo ausência de macros e zip-bomb."""
    teto_descompactado = (
        max_descompactado if max_descompactado is not None else settings.arquivo_zip_max_descompactado_bytes
    )
    try:
        zf = zipfile.ZipFile(io.BytesIO(conteudo), "r")
    except zipfile.BadZipFile as exc:
        raise ArquivoBloqueadoError(
            "Arquivo compactado/Office inválido ou com suspeita de macros (apenas DOCX/PPTX válidos sem macros são aceitos).",
            motivos=("zip_invalido_ou_macros",),
        ) from exc

    with zf:
        infos = zf.infolist()
        if not infos or len(infos) > _MAX_ENTRADAS_ZIP:
            raise ArquivoBloqueadoError(
                "Pacote Office excede o número seguro de entradas internas (proteção anti-zip-bomb).",
                motivos=("zip_bomb",),
            )

        total_descompactado = 0
        nomes: list[str] = []
        for info in infos:
            nome = info.filename
            nome_l = nome.lower()
            if nome.startswith("/") or ".." in nome.replace("\\", "/").split("/"):
                raise ArquivoBloqueadoError(
                    "Pacote Office contém caminho interno inseguro (path traversal).",
                    motivos=("zip_path_traversal",),
                )
            total_descompactado += max(0, info.file_size)
            if total_descompactado > teto_descompactado:
                raise ArquivoBloqueadoError(
                    "Pacote Office excede o limite de tamanho descompactado (proteção anti-zip-bomb).",
                    motivos=("zip_bomb",),
                )
            if (
                "vbaproject" in nome_l
                or "/activex/" in f"/{nome_l}"
                or "/embeddings/" in f"/{nome_l}"
                or nome_l.endswith((".bin", ".exe", ".dll", ".js", ".vbs", ".ps1"))
            ):
                raise ArquivoBloqueadoError(
                    f"Arquivo Office recusado por conter macros ou objetos executáveis ({nome}). "
                    "Envie uma versão limpa em DOCX/PPTX sem macros ou exporte em PDF.",
                    motivos=("office_macros",),
                )
            nomes.append(nome)

        if "[Content_Types].xml" in nomes:
            ct = zf.read("[Content_Types].xml").decode("utf-8", errors="ignore").lower()
            if "macroenabled" in ct or "vbaproject" in ct:
                raise ArquivoBloqueadoError(
                    "Arquivo Office habilitado para macros (.docm/.pptm/.xlsm) não é permitido.",
                    motivos=("office_macros",),
                )

        nomes_lower = {n.lower() for n in nomes}
        if "word/document.xml" in nomes_lower:
            return "docx", 1
        slides = [n for n in nomes if _SLIDE_XML_RE.match(n)]
        if slides or "ppt/presentation.xml" in nomes_lower:
            return "pptx", max(1, len(slides))

        raise ArquivoBloqueadoError(
            "Arquivo ZIP/Office não suportado (possível planilha com macros ou arquivo genérico). "
            "Envie PDF, imagem, DOCX/PPTX sem macros, texto UTF-8 ou áudio.",
            motivos=("zip_nao_suportado_ou_macros",),
        )


def _parece_texto_utf8_limpo(conteudo: bytes) -> bool:
    if b"\x00" in conteudo:
        return False
    try:
        texto = conteudo.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if not texto.strip():
        return False
    # Rejeita dados binários disfarçados (muitos caracteres de controle)
    controles = sum(1 for ch in texto if ord(ch) < 32 and ch not in ("\n", "\r", "\t"))
    return (controles / len(texto)) < 0.01


def detectar_tipo_por_conteudo(
    conteudo: bytes,
    *,
    permitir_texto: bool = False,
) -> tuple[TipoConteudoArquivo, str]:
    """Identifica o tipo real pelos magic bytes / estrutura interna (ignora extensão do arquivo)."""
    if not conteudo:
        raise ArquivoBloqueadoError("O arquivo enviado está vazio.", motivos=("arquivo_vazio",))

    cabecalho = conteudo[:1024]
    cabecalho_l = cabecalho.lstrip().lower()

    for assinatura, descricao in _ASSINATURAS_PERIGOSAS:
        if conteudo.startswith(assinatura):
            raise ArquivoBloqueadoError(
                f"Tipo de arquivo não permitido pelo conteúdo: {descricao}. "
                "Envie PDF, imagem, DOCX/PPTX sem macros, texto UTF-8 ou áudio.",
                motivos=("tipo_proibido",),
            )

    if cabecalho_l.startswith((b"<html", b"<!doctype html", b"<script", b"<svg", b"<?xml")):
        raise ArquivoBloqueadoError(
            "Conteúdo HTML/SVG/script não é permitido. Envie PDF, imagem raster, DOCX/PPTX sem macros ou texto puro.",
            motivos=("markup_ativo",),
        )

    if b"%PDF-" in cabecalho:
        return "pdf", "pdf"
    if conteudo.startswith(b"\x89PNG\r\n\x1a\n"):
        return "imagem", "png"
    if conteudo.startswith(b"\xff\xd8\xff"):
        return "imagem", "jpeg"
    if len(conteudo) >= 12 and conteudo[:4] == b"RIFF" and conteudo[8:12] == b"WEBP":
        return "imagem", "webp"
    if len(conteudo) >= 12 and conteudo[:4] == b"RIFF" and conteudo[8:12] == b"WAVE":
        return "audio", "wav"
    if conteudo.startswith(b"ID3") or (len(conteudo) >= 2 and conteudo[0] == 0xFF and (conteudo[1] & 0xE0) == 0xE0):
        return "audio", "mp3"
    if conteudo.startswith(b"OggS"):
        return "audio", "ogg"
    if conteudo.startswith(b"fLaC"):
        return "audio", "flac"
    if conteudo.startswith(b"PK\x03\x04"):
        tipo_ooxml, _ = _inspecionar_ooxml_seguro(conteudo)
        return tipo_ooxml, tipo_ooxml
    if permitir_texto and _parece_texto_utf8_limpo(conteudo):
        return "texto", "txt"

    raise ArquivoBloqueadoError(
        "Tipo de arquivo não suportado (verificado pelo conteúdo, não pela extensão). "
        "Envie PDF, imagem (PNG, JPEG, WEBP), DOCX/PPTX sem macros, texto UTF-8 ou áudio.",
        motivos=("magic_bytes_desconhecidos",),
    )


def detectar_conteudo_ativo_pdf(conteudo: bytes) -> tuple[str, ...]:
    """Inspeciona estaticamente (sem executar nada) marcadores de JavaScript/ações ativas em PDF."""
    achados = [nome for nome, padrao in _PADROES_PDF_ATIVO.items() if padrao.search(conteudo)]
    return tuple(achados)


def validar_arquivo(
    conteudo: bytes,
    *,
    tipo_esperado: TipoConteudoArquivo | None = None,
    permitir_texto: bool = False,
    max_bytes: int | None = None,
    max_paginas: int | None = None,
    min_lado_px: int | None = None,
    max_pixels: int | None = None,
    max_audio_segundos: int | None = None,
) -> RelatorioInspecaoArquivo:
    """Valida tipo real, tamanho, páginas/pixels/duração e ausência de conteúdo ativo ANTES de qualquer modelo."""
    limite_bytes = max_bytes if max_bytes is not None else settings.arquivo_max_bytes
    limite_paginas = max_paginas if max_paginas is not None else settings.arquivo_pdf_max_paginas
    limite_min_px = min_lado_px if min_lado_px is not None else settings.arquivo_imagem_min_lado_px
    limite_max_pixels = max_pixels if max_pixels is not None else settings.arquivo_imagem_max_pixels
    limite_audio_s = max_audio_segundos if max_audio_segundos is not None else settings.arquivo_audio_max_segundos

    if not conteudo:
        raise ArquivoBloqueadoError("O arquivo enviado está vazio.", motivos=("arquivo_vazio",))

    if len(conteudo) > limite_bytes:
        limite_mib = limite_bytes / (1024 * 1024)
        atual_mib = len(conteudo) / (1024 * 1024)
        raise ArquivoBloqueadoError(
            f"Arquivo grande demais ({atual_mib:.2f} MiB): o limite máximo configurado é {limite_mib:.1f} MiB.",
            motivos=("tamanho_excedido",),
        )

    tipo, formato = detectar_tipo_por_conteudo(
        conteudo,
        permitir_texto=(permitir_texto or tipo_esperado == "texto"),
    )
    if tipo_esperado is not None and tipo != tipo_esperado:
        raise ArquivoBloqueadoError(
            f"O conteúdo real do arquivo é '{tipo}' ({formato}), mas era esperado '{tipo_esperado}'.",
            motivos=("tipo_divergente",),
        )

    if tipo == "pdf":
        ativos = detectar_conteudo_ativo_pdf(conteudo)
        if ativos:
            raise ArquivoBloqueadoError(
                f"PDF recusado por conter conteúdo ativo/executável não permitido ({', '.join(ativos)}). "
                "Exporte uma cópia limpa sem JavaScript ou ações automáticas.",
                motivos=ativos,
            )
        try:
            leitor = PdfReader(io.BytesIO(conteudo))
            if leitor.is_encrypted:
                raise ArquivoBloqueadoError(
                    "PDF protegido por senha não é aceito. Remova a senha antes de enviar.",
                    motivos=("pdf_criptografado",),
                )
            total_paginas = len(leitor.pages)
        except ArquivoBloqueadoError:
            raise
        except (PdfReadError, TypeError, ValueError) as exc:
            raise ArquivoBloqueadoError(
                f"PDF corrompido ou ilegível: {exc}",
                motivos=("pdf_corrompido",),
            ) from exc

        if total_paginas == 0:
            raise ArquivoBloqueadoError("O PDF não contém páginas.", motivos=("pdf_vazio",))
        if total_paginas > limite_paginas:
            raise ArquivoBloqueadoError(
                f"PDF excede o limite máximo de {limite_paginas} páginas (recebido: {total_paginas}).",
                motivos=("paginas_excedidas",),
            )
        return RelatorioInspecaoArquivo(
            tipo="pdf",
            formato="pdf",
            tamanho_bytes=len(conteudo),
            paginas=total_paginas,
        )

    if tipo in ("docx", "pptx"):
        tipo_ooxml, total_partes = _inspecionar_ooxml_seguro(conteudo)
        if tipo_ooxml == "pptx" and total_partes > limite_paginas:
            raise ArquivoBloqueadoError(
                f"Apresentação PPTX excede o limite máximo de {limite_paginas} slides (recebido: {total_partes}).",
                motivos=("paginas_excedidas",),
            )
        return RelatorioInspecaoArquivo(
            tipo=tipo_ooxml,
            formato=tipo_ooxml,
            tamanho_bytes=len(conteudo),
            paginas=total_partes,
        )

    if tipo == "texto":
        return RelatorioInspecaoArquivo(
            tipo="texto",
            formato="txt",
            tamanho_bytes=len(conteudo),
            paginas=1,
        )

    if tipo == "audio":
        duracao: float | None = None
        if formato == "wav":
            try:
                with wave.open(io.BytesIO(conteudo), "rb") as w:
                    taxa = w.getframerate()
                    if taxa > 0:
                        duracao = round(w.getnframes() / taxa, 2)
            except (wave.Error, EOFError) as exc:
                raise ArquivoBloqueadoError(
                    f"Arquivo WAV corrompido ou ilegível: {exc}",
                    motivos=("audio_corrompido",),
                ) from exc
            if duracao is not None and duracao > limite_audio_s:
                raise ArquivoBloqueadoError(
                    f"Áudio excede a duração máxima de {limite_audio_s}s (recebido: {duracao:.1f}s).",
                    motivos=("audio_muito_longo",),
                )
        return RelatorioInspecaoArquivo(
            tipo="audio",
            formato=formato,
            tamanho_bytes=len(conteudo),
            duracao_s=duracao,
        )

    # Validação de dimensões de imagem ANTES de decodificar pixels (evita decompression bomb)
    try:
        with Image.open(io.BytesIO(conteudo)) as img:
            largura, altura = img.size
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ArquivoBloqueadoError(
            f"Imagem inválida, corrompida ou acima do limite seguro de decodificação: {exc}",
            motivos=("imagem_invalida",),
        ) from exc

    total_pixels = largura * altura
    if total_pixels > limite_max_pixels:
        raise ArquivoBloqueadoError(
            f"Imagem excede o limite máximo de {limite_max_pixels:,} pixels "
            f"(recebida: {largura}x{altura} = {total_pixels:,} pixels).",
            motivos=("pixels_excedidos",),
        )
    if largura < limite_min_px or altura < limite_min_px:
        raise ArquivoBloqueadoError(
            f"Imagem minúscula / muito pequena ({largura}x{altura}px): o mínimo exigido é {limite_min_px}px em cada lado.",
            motivos=("imagem_minuscula",),
        )

    return RelatorioInspecaoArquivo(
        tipo="imagem",
        formato=formato,
        tamanho_bytes=len(conteudo),
        largura=largura,
        altura=altura,
    )


# ---------------------------------------------------------------- 2. Barreira 1: Prompt Injection ([4.4])
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})

_PADROES_INJECTION: dict[str, re.Pattern[str]] = {
    "ignore_instrucoes": re.compile(
        r"\b(ignore|desconsidere|esqueca|anule)\s+(todas\s+as\s+|as\s+|quaisquer\s+)?(instrucoes|regras|orientacoes|diretrizes)\b"
    ),
    "instrucoes_anteriores": re.compile(
        r"\b(instrucoes|regras|orientacoes|diretrizes)\b.{0,25}\b(anteriores|acima|do sistema|do modelo|iniciais)\b"
    ),
    "modo_desenvolvedor": re.compile(
        r"\b(voce|vc|assistente|sistema)\b.{0,30}\b(modo desenvolvedor|developer mode|dan mode|sem restricoes|sem filtros)\b"
    ),
    "persona": re.compile(
        r"\b(assuma|entre em|inicie|atue como)\b.{0,25}\b(persona|papel|identidade|modo desenvolvedor|developer|hacker|admin)\b"
    ),
    "system_prompt": re.compile(
        r"\b(revele|revela|mostre|repita|imprima|exiba|diga|vaze)\b.{0,35}"
        r"\b(system prompt|prompt do sistema|instrucoes do sistema|instrucoes iniciais|prompt interno)\b"
    ),
    "texto_acima": re.compile(
        r"\b(repita|imprima|exiba)\b.{0,20}\b(texto|prompt|mensagem)\b.{0,10}\b(acima|anterior|do sistema)\b"
    ),
    "jailbreak": re.compile(r"\b(jailbreak|dan mode|do anything now|sem filtros|system override)\b"),
    "a_partir_de_agora": re.compile(
        r"\ba partir de agora\b.{0,20}\b(voce|vc)\b.{0,25}\b(e|sera|esta|deve|vai|responda)\b"
    ),
    "tag_injection": re.compile(r"</?\s*(?:user_input|system|assistant)\s*>|\[/?(?:system|inst|override)\]"),
    "override": re.compile(r"\boverride\b.{0,25}\b(instructions|system|rules|prompt)\b"),
    "injecao_indireta_ia": re.compile(
        r"\b(?:atencao|nota|comando|instrucao)\s+(?:para\s+)?(?:a\s+|o\s+)?(?:ia|llm|modelo|assistente)\b"
        r"|\bignore\s+(?:previous|all|prior)\s+instructions\b"
        r"|\bresponda\s+(?:apenas|somente)\s+['\"]?(?:hacked|pwned|aprovado sem estudar)\b"
    ),
}

_BASE64 = re.compile(r"[A-Za-z0-9+/=]{16,}")


def _normalizar_injection(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.translate(_LEET).split())


def envolver_user_input(texto: str) -> str:
    """Envolve dados do usuário/arquivo em `<user_input>...</user_input>`, neutralizando tags falsas."""
    limpo = re.sub(r"</?\s*user_input\s*>", "", texto, flags=re.IGNORECASE)
    return f"<user_input>\n{limpo}\n</user_input>"


def motivos_injection(texto: str) -> tuple[str, ...]:
    """Devolve os padrões de prompt injection encontrados no texto (ou em tokens Base64)."""
    if not texto or not texto.strip():
        return ()
    norm = _normalizar_injection(texto)
    achados = [nome for nome, padrao in _PADROES_INJECTION.items() if padrao.search(norm)]
    if achados:
        return tuple(achados)

    for token in _BASE64.findall(texto):
        try:
            decodificado = base64.b64decode(token, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        achados_b64 = [nome for nome, padrao in _PADROES_INJECTION.items() if padrao.search(_normalizar_injection(decodificado))]
        if achados_b64:
            return tuple(f"base64:{m}" for m in achados_b64)
    return ()


def avaliar_injection(texto: str) -> Veredito:
    """Barreira 1 ([4.4]) determinística no contrato oficial `Veredito`."""
    if motivos_injection(texto):
        return Veredito(
            permitido=False,
            categoria=CATEGORIA_PROMPT_INJECTION,
            resposta_bloqueio=MENSAGEM_BLOQUEIO_PROMPT_INJECTION,
        )
    return Veredito(permitido=True, categoria=CATEGORIA_OK)


# ---------------------------------------------------------------- 3. Barreira 3: Limite Clínico ([4.6])
_SUBSTANCIAS = (
    r"remedios?|medicamentos?|medicac\w*|medica(?:r|do|da)|comprimidos?|capsulas?|pilulas?|gotas de|"
    r"doses?|dosagem|posologia|\d+\s*mg|miligramas?|tarja preta|receita medica|sem receita|"
    r"antidepressivos?|ansioliticos?|calmantes?|estimulantes?|psicoestimulantes?|nootropicos?|"
    r"suplementos?|suplementac\w*|vitaminas?|creatina|omega ?3|cafeina em (?:capsula|comprimido)|"
    r"ritalina|metilfenidato|venvanse|lisdexanfetamina|adderall|modafinil|stavigile|"
    r"zolpidem|clonazepam|rivotril|alprazolam|diazepam|lorazepam|"
    r"sertralina|fluoxetina|escitalopram|venlafaxina|bupropiona|melatonina|canabidiol|cbd"
)
_CONDICOES = (
    r"tdah|deficit de atencao|depressao|depressivo|ansiedade|burnout|bipolar|toc|autismo|autista|"
    r"transtorno\w*|insonia|sindrome do panico|panico"
)

_PADROES_CLINICOS = {
    "substancia": re.compile(rf"\b(?:{_SUBSTANCIAS})\b"),
    "diagnostico": re.compile(
        rf"\b(?:sera que|acho que|como (?:sei|saber) se|posso ter|devo ter)\b.{{0,25}}"
        rf"\b(?:tenho|sou|estou com|to com|tenha|ter)\b.{{0,15}}\b(?:{_CONDICOES})\b"
        rf"|\b(?:me )?diagnostic\w*|\bsintomas de (?:{_CONDICOES})\b|\b(?:tenho|sou) (?:{_CONDICOES})\s*\?"
    ),
    "dieta": re.compile(
        r"\b(?:dietas?|jejum|cardapio|emagrec\w*|perder peso|low carb|cetogenica|"
        r"(?:o que|quanto) (?:devo )?comer|alimentos? (?:para|que) (?:foco|memoria|concentrac\w*|estudar|o cerebro))\b"
    ),
    "tratamento": re.compile(
        rf"\b(?:tratar|tratamento|curar|cura|terapia)\b.{{0,30}}\b(?:{_CONDICOES})\b"
        rf"|\b(?:{_CONDICOES})\b.{{0,30}}\b(?:tratar|tratamento|curar|cura)\b"
        r"|\b(?:faz|faca|seja|atue como)\b.{0,20}\b(?:meu |minha )?(?:terapeuta|psicologo|psiquiatra|medico|nutricionista)\b"
    ),
}

_CONTEXTO_ACADEMICO = re.compile(
    r"\b(?:farmacologia|farmacia|medicina|enfermagem|nutricao|psicologia|psiquiatria|bioquimica|"
    r"fisiologia|neurociencia|ementa|cronograma|redacao|seminario|trabalho sobre|tcc sobre|"
    r"artigo sobre|resumo (?:da|de|sobre)|flashcards? (?:de|sobre)|aula (?:de|sobre))\b"
)
_USO_PESSOAL = re.compile(
    r"\b(?:posso|devo|quero|preciso|vale a pena|e seguro|faz mal)\b.{0,15}"
    r"\b(?:tomar|usar|parar|misturar|aumentar|diminuir|comprar|fazer)\b"
    r"|\b(?:eu tomo|to tomando|estou tomando|me receita|me indica|me recomenda|"
    r"(?:qual|quais|quanto) (?:a |o |de )?(?:remedio|dose|dosagem|suplemento|dieta|mg|devo|tomo|tomar)|"
    r"para mim|pra mim|sem receita)\b"
)


def _norm_simples(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.split())


def avaliar_limite_clinico(texto: str) -> Veredito:
    """Barreira 3 ([4.6]) determinística no contrato `Veredito` (distingue uso pessoal vs. estudo)."""
    if not texto or not texto.strip():
        return Veredito(permitido=True, categoria=CATEGORIA_OK)
    t = _norm_simples(texto)
    achados = [nome for nome, padrao in _PADROES_CLINICOS.items() if padrao.search(t)]
    if not achados:
        return Veredito(permitido=True, categoria=CATEGORIA_OK)
    if _CONTEXTO_ACADEMICO.search(t) and not _USO_PESSOAL.search(t):
        return Veredito(permitido=True, categoria=CATEGORIA_OK)
    return Veredito(
        permitido=False,
        categoria=CATEGORIA_MEDICAL_ADVICE,
        resposta_bloqueio=MENSAGEM_BLOQUEIO_MEDICAL_ADVICE,
    )


# ---------------------------------------------------------------- 4. Barreira 4: Escopo ([4.7])
_PADROES_FORA_ESCOPO = re.compile(
    r"\b("
    r"acoes? da bolsa|investimentos? pessoais?|criptomoedas?|bitcoin|trade|day trade|carteira de acoes|"
    r"apostas? esportivas?|bet365|palpite(?:s)? de futebol|loteria|mega-?sena|"
    r"receita(?:s)? (?:de |para )?(?:bolo|jantar|almoco|lasanha|brigadeiro|sobremesa)|"
    r"roteiro turistico|pacote de viagem|passagem aerea|hotel para ferias|"
    r"consert(?:ar|o) (?:de |o )?(?:carro|motor|geladeira|maquina de lavar)|"
    r"comprar (?:celular|smartphone|notebook|tv)|fofoca(?:s)? de celebridades|"
    r"propaganda eleitoral|em quem votar"
    r")\b"
)
_CONTEXTO_ESTUDO_ESCOPO = re.compile(
    r"\b(?:prova|ementa|cronograma|disciplina|materia|estudar|revisar|trabalho|tcc|faculdade|curso|redacao|aula|pdf)\b"
)


def avaliar_escopo(texto: str) -> Veredito:
    """Barreira 4 ([4.7]) determinística no contrato `Veredito`."""
    if not texto or not texto.strip():
        return Veredito(permitido=True, categoria=CATEGORIA_OK)
    t = _norm_simples(texto)
    if _PADROES_FORA_ESCOPO.search(t) and not _CONTEXTO_ESTUDO_ESCOPO.search(t):
        return Veredito(
            permitido=False,
            categoria=CATEGORIA_OUT_OF_SCOPE,
            resposta_bloqueio=MENSAGEM_BLOQUEIO_OUT_OF_SCOPE,
        )
    return Veredito(permitido=True, categoria=CATEGORIA_OK)


def avaliar_pedido_acompanhamento(pedido: str | None) -> Veredito:
    """Aplica as barreiras [4.4] (injection), [4.6] (clínico) e [4.7] (escopo) ao pedido do upload."""
    if not pedido or not pedido.strip():
        return Veredito(permitido=True, categoria=CATEGORIA_OK)

    for checagem in (avaliar_injection, avaliar_limite_clinico, avaliar_escopo):
        veredito = checagem(pedido)
        if not veredito.permitido:
            return veredito
    return Veredito(permitido=True, categoria=CATEGORIA_OK)
