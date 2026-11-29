"""Pré-processamento e checagem de qualidade de imagens ([6.3]).

Responsabilidades (100% determinísticas com Pillow, sem LLM):
1. Validar formato e tamanho do arquivo.
2. Girar automaticamente conforme a tag EXIF Orientation (`ImageOps.exif_transpose`).
3. Recusar imagens minúsculas onde o texto de horários/calendários seria ilegível.
4. Avaliar qualidade visual básica (brilho, contraste e nitidez) para sinalizar fotos
   muito escuras, lavadas ou borradas antes de qualquer tentativa de leitura.
5. Redimensionar para a resolução máxima escolhida na [6.0] (`MULTIMODAL_RESOLUCAO_MAX`).
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

MAX_IMAGEM_BYTES = 15 * 1024 * 1024
MIN_LADO_PX = 200
MIN_AREA_PX = 60_000

# Limiares conservadores: fotos normais ou levemente inclinadas passam;
# fotos severamente escuras, lavadas ou borradas são bloqueadas antes de chutar horários.
LIMIAR_BRILHO_MIN = 55.0
LIMIAR_CONTRASTE_MIN = 14.0
LIMIAR_NITIDEZ_MIN = 5.0


class ImagemInvalidaError(ValueError):
    """Arquivo ausente, corrompido, acima do limite de tamanho ou minúsculo demais."""


@dataclass(frozen=True)
class ImagemProcessada:
    bytes_png: bytes
    largura: int
    altura: int
    largura_original: int
    altura_original: int
    rotacionada_exif: bool
    sha256: str
    brilho_medio: float
    contraste: float
    nitidez: float
    qualidade_ruim: bool
    avisos_qualidade: tuple[str, ...]


def _avaliar_qualidade(rgb: Image.Image) -> tuple[float, float, float, bool, tuple[str, ...]]:
    cinza = rgb.convert("L")
    stat_cinza = ImageStat.Stat(cinza)
    brilho = round(float(stat_cinza.mean[0]), 2)
    contraste = round(float(stat_cinza.stddev[0]), 2)

    bordas = cinza.filter(ImageFilter.FIND_EDGES)
    nitidez = round(float(ImageStat.Stat(bordas).mean[0]), 2)

    motivos: list[str] = []
    if brilho < LIMIAR_BRILHO_MIN:
        motivos.append("foto muito escura")
    if contraste < LIMIAR_CONTRASTE_MIN:
        motivos.append("baixo contraste")
    if nitidez < LIMIAR_NITIDEZ_MIN:
        motivos.append("foto muito borrada/sem nitidez")

    qualidade_ruim = bool(motivos)
    return brilho, contraste, nitidez, qualidade_ruim, tuple(motivos)


def preprocessar_imagem(
    origem: str | Path | bytes,
    *,
    resolucao_max: int | None = 1200,
) -> ImagemProcessada:
    """Lê, valida, rotaciona por EXIF, mede qualidade e redimensiona uma imagem para PNG."""
    if isinstance(origem, (str, Path)):
        caminho = Path(origem)
        try:
            tamanho = caminho.stat().st_size
        except OSError as exc:
            raise ImagemInvalidaError(f"Não foi possível acessar a imagem: {caminho}") from exc
        if not caminho.is_file():
            raise ImagemInvalidaError(f"O caminho informado não é um arquivo: {caminho}")
        if tamanho > MAX_IMAGEM_BYTES:
            raise ImagemInvalidaError("A imagem excede o limite de 15 MiB.")
        conteudo = caminho.read_bytes()
    else:
        conteudo = bytes(origem)
        if not conteudo:
            raise ImagemInvalidaError("A imagem enviada está vazia.")
        if len(conteudo) > MAX_IMAGEM_BYTES:
            raise ImagemInvalidaError("A imagem excede o limite de 15 MiB.")

    sha256 = hashlib.sha256(conteudo).hexdigest()

    try:
        with Image.open(io.BytesIO(conteudo)) as img_aberta:
            img_aberta.load()
            orientacao_exif = img_aberta.getexif().get(274, 1)
            rotacionada_exif = orientacao_exif not in (None, 1)
            img_corrigida = ImageOps.exif_transpose(img_aberta)
            rgb = img_corrigida.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImagemInvalidaError(f"Arquivo de imagem inválido ou corrompido: {exc}") from exc

    largura_orig, altura_orig = rgb.size
    if largura_orig < MIN_LADO_PX or altura_orig < MIN_LADO_PX or (largura_orig * altura_orig) < MIN_AREA_PX:
        raise ImagemInvalidaError(
            f"Imagem minúscula ({largura_orig}x{altura_orig}px): envie uma foto com pelo menos "
            f"{MIN_LADO_PX}px em cada lado para leitura legível."
        )

    brilho, contraste, nitidez, qualidade_ruim, avisos_qualidade = _avaliar_qualidade(rgb)

    if resolucao_max is not None:
        maior = max(largura_orig, altura_orig)
        if maior > resolucao_max:
            escala = resolucao_max / maior
            nova = (max(1, int(round(largura_orig * escala))), max(1, int(round(altura_orig * escala))))
            rgb = rgb.resize(nova, Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    rgb.save(buf, format="PNG", optimize=True)
    largura_final, altura_final = rgb.size

    return ImagemProcessada(
        bytes_png=buf.getvalue(),
        largura=largura_final,
        altura=altura_final,
        largura_original=largura_orig,
        altura_original=altura_orig,
        rotacionada_exif=rotacionada_exif,
        sha256=sha256,
        brilho_medio=brilho,
        contraste=contraste,
        nitidez=nitidez,
        qualidade_ruim=qualidade_ruim,
        avisos_qualidade=avisos_qualidade,
    )
