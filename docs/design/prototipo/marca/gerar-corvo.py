"""Gera o símbolo e os lockups do redesenho a partir da referência em contorno.

Uso:
    python3 gerar-corvo.py referencia.png [pasta]

- referencia.png: mascote em contorno (corvo de capelo e monóculo) sobre fundo liso.
- pasta: destino dos PNGs (padrão: a pasta deste script).

O fundo é removido por distância de cor, o brilho laranja é preservado e o traço
é recolorido nos dois temas. Os wordmarks já existentes são reaproveitados.

Dependências: Pillow e NumPy.
"""

import os
import sys

import numpy as np
from PIL import Image

INK = np.array([31, 32, 38], dtype=np.float32) / 255.0       # #1f2026
LIGHT = np.array([241, 241, 239], dtype=np.float32) / 255.0  # #f1f1ef
ORANGE = np.array([240, 90, 30], dtype=np.float32) / 255.0   # #f05a1e
ORANGE_DARK = np.array([255, 138, 82], dtype=np.float32) / 255.0  # #ff8a52


def hsv(a):
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx, mn = a.max(axis=2), a.min(axis=2)
    d = mx - mn
    sat = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    h = np.zeros_like(mx)
    m = d > 1e-6
    idx = (mx == r) & m
    h[idx] = ((g[idx] - b[idx]) / d[idx]) % 6
    idx = (mx == g) & m
    h[idx] = ((b[idx] - r[idx]) / d[idx]) + 2
    idx = (mx == b) & m
    h[idx] = ((r[idx] - g[idx]) / d[idx]) + 4
    return h / 6, sat, mx


def extrair(caminho):
    """Devolve alfa e máscara do laranja, já isolados do fundo."""
    a = np.asarray(Image.open(caminho).convert("RGB")).astype(np.float32) / 255.0
    borda = np.concatenate(
        [
            a[:32].reshape(-1, 3),
            a[-32:].reshape(-1, 3),
            a[:, :32].reshape(-1, 3),
            a[:, -32:].reshape(-1, 3),
        ]
    )
    fundo = np.median(borda, axis=0)
    lum = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    h, sat, v = hsv(a)
    laranja = (h > 0.01) & (h < 0.13) & (sat > 0.45) & (v > 0.25)

    lum_fundo = float(0.2126 * fundo[0] + 0.7152 * fundo[1] + 0.0722 * fundo[2])
    alfa_traco = np.clip((lum_fundo - lum) / (lum_fundo - 0.02), 0, 1)
    alfa_laranja = np.clip((sat - 0.18) / 0.55, 0, 1)
    alfa = np.where(laranja, alfa_laranja, alfa_traco)
    alfa[alfa < 0.10] = 0
    return a, alfa, laranja


def montar(a, alfa, laranja, cor_traco, cor_laranja):
    rgb = np.zeros_like(a)
    rgb[..., :] = cor_traco
    rgb[laranja] = cor_laranja
    rgba = np.dstack([np.clip(rgb, 0, 1), np.clip(alfa, 0, 1)[..., None]])
    img = Image.fromarray((rgba * 255).round().astype(np.uint8), "RGBA")
    ys, xs = np.where(alfa > 0.15)
    img = img.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    lado = int(max(img.width, img.height) * 1.12)
    tela = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    tela.alpha_composite(img, ((lado - img.width) // 2, (lado - img.height) // 2))
    return tela.resize((1024, 1024), Image.LANCZOS)


def compor(simbolo, wordmark, destino, alt_sim=420, altura_texto=300, gap=52, margem=20):
    sim = simbolo.resize((alt_sim, alt_sim), Image.LANCZOS)
    tex = Image.open(wordmark).convert("RGBA")
    largura_tex = round(tex.width * altura_texto / tex.height)
    tex = tex.resize((largura_tex, altura_texto), Image.LANCZOS)
    largura = margem * 2 + sim.width + gap + tex.width
    altura = margem * 2 + max(sim.height, tex.height)
    tela = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
    tela.alpha_composite(sim, (margem, margem + (max(sim.height, tex.height) - sim.height) // 2))
    tela.alpha_composite(tex, (margem + sim.width + gap, margem + (max(sim.height, tex.height) - tex.height) // 2))
    tela.save(destino)
    print(destino, tela.size)


def principal():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    referencia = sys.argv[1]
    pasta = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(__file__))
    a, alfa, laranja = extrair(referencia)

    claro = montar(a, alfa, laranja, INK, ORANGE)
    escuro = montar(a, alfa, laranja, LIGHT, ORANGE_DARK)
    claro.save(os.path.join(pasta, "simbolo.png"))
    escuro.save(os.path.join(pasta, "simbolo-escuro.png"))

    compor(claro, os.path.join(pasta, "wordmark-claro.png"), os.path.join(pasta, "logo-horizontal-claro.png"))
    compor(escuro, os.path.join(pasta, "wordmark-escuro.png"), os.path.join(pasta, "logo-horizontal-escuro.png"))


if __name__ == "__main__":
    principal()
