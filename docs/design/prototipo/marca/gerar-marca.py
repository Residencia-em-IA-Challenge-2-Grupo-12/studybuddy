"""Gera os wordmarks do StudyBuddy a partir do lockup original.

Uso:
    python3 gerar-marca.py lockup.jpg simbolo.jpg .

- lockup.jpg: imagem horizontal com fundo branco (StudyBuddy + símbolo).
- simbolo.jpg: mantido na assinatura por compatibilidade; não é mais usado.
- destino: pasta onde os wordmarks transparentes serão gravados.

O símbolo em contorno e os lockups são gerados por `gerar-corvo.py`. Este script
só produz `wordmark-claro.png` e `wordmark-escuro.png`.

Dependências: Pillow e NumPy.
"""

import sys, os
import numpy as np
from PIL import Image

INK = np.array([31, 32, 38], dtype=np.float32) / 255.0      # #1F2026
ORANGE = np.array([240, 90, 30], dtype=np.float32) / 255.0  # #F05A1E
ORANGE_DARK = np.array([255, 138, 82], dtype=np.float32) / 255.0  # #FF8A52
LIGHT = np.array([241, 241, 239], dtype=np.float32) / 255.0 # #F1F1EF

def hsv(arr):
    mx = arr.max(axis=2); mn = arr.min(axis=2); d = mx - mn
    v = mx
    s = np.where(mx > 0, d / np.maximum(mx, 1e-6), 0)
    h = np.zeros_like(mx)
    m = d > 1e-6
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    idx = (mx == r) & m; h[idx] = ((g[idx] - b[idx]) / d[idx]) % 6
    idx = (mx == g) & m; h[idx] = ((b[idx] - r[idx]) / d[idx]) + 2
    idx = (mx == b) & m; h[idx] = ((r[idx] - g[idx]) / d[idx]) + 4
    return h / 6, s, v

def lum(arr):
    return 0.2126 * arr[..., 0] + 0.7152 * arr[..., 1] + 0.0722 * arr[..., 2]

def para_rgba(rgb, alpha):
    out = np.dstack([np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)])
    return (out * 255).round().astype(np.uint8)

def simbolo(caminho, destino):
    arr = np.asarray(Image.open(caminho).convert("RGB")).astype(np.float32) / 255.0
    h, s, v = hsv(arr)
    l = lum(arr)

    # Recorte no círculo: bbox de tudo que não é o fundo preto.
    mask = v > 0.055
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    arr = arr[y0:y1+1, x0:x1+1]
    h, s, v = hsv(arr)
    l = lum(arr)

    # Base monocromática: tinta -> cinza -> branco, preservando o bico.
    t = np.clip((l - 0.06) / 0.94, 0, 1)[..., None]
    rgb = INK * (1 - t) + 1.0 * t

    # Brilho roxo vira laranja, com borda suave sobre o disco.
    roxo = (h > 0.63) & (h < 0.82) & (s > 0.45) & (v > 0.3)
    a = np.clip((v - 0.25) / 0.7, 0, 1)[..., None]
    rgb = np.where(roxo[..., None], INK * (1 - a) + ORANGE * a, rgb)

    # Alfa: separa o disco do fundo preto preservando a antialias.
    alpha = np.clip((v - 0.015) / 0.12, 0, 1)

    img = Image.fromarray(para_rgba(rgb, alpha), "RGBA")
    img = img.resize((1024, 1024), Image.LANCZOS)
    img.save(destino)
    print("simbolo", destino, img.size)

def wordmark(caminho, destino_claro, destino_escuro):
    arr = np.asarray(Image.open(caminho).convert("RGB")).astype(np.float32) / 255.0
    # Região do texto, à direita do símbolo.
    arr = arr[:, 500:, :]
    h, s, v = hsv(arr)
    l = lum(arr)

    roxo = (h > 0.63) & (h < 0.82) & (s > 0.12) & (v > 0.4)

    # Cobertura do glifo escuro sobre branco.
    a_escuro = np.clip((0.96 - l) / 0.93, 0, 1)
    # Cobertura do glifo roxo: a saturação cai nas bordas com o branco.
    a_roxo = np.clip((s - 0.04) / 0.74, 0, 1)

    alpha = np.where(roxo, a_roxo, a_escuro)
    alpha[alpha < 0.025] = 0

    def montar(cor_escura, cor_acento):
        rgb = np.zeros_like(arr)
        rgb[..., 0] = cor_escura[0]; rgb[..., 1] = cor_escura[1]; rgb[..., 2] = cor_escura[2]
        rgb = np.where(roxo[..., None], cor_acento, rgb)
        img = Image.fromarray(para_rgba(rgb, alpha), "RGBA")
        bbox = img.getbbox()
        return img.crop(bbox)

    claro = montar(INK, ORANGE)
    escuro = montar(LIGHT, ORANGE_DARK)
    claro.save(destino_claro)
    escuro.save(destino_escuro)
    print("wordmark claro", destino_claro, claro.size)
    print("wordmark escuro", destino_escuro, escuro.size)

def compor(simbolo_path, texto_path, destino, altura_texto=300, gap=52):
    sim = Image.open(simbolo_path).convert("RGBA")
    tex = Image.open(texto_path).convert("RGBA")

    alt_sim = 420
    sim = sim.resize((alt_sim, alt_sim), Image.LANCZOS)
    largura_tex = round(tex.width * altura_texto / tex.height)
    tex = tex.resize((largura_tex, altura_texto), Image.LANCZOS)

    margem = 20
    largura = margem * 2 + sim.width + gap + tex.width
    altura = margem * 2 + max(sim.height, tex.height)
    tela = Image.new("RGBA", (largura, altura), (0, 0, 0, 0))
    tela.alpha_composite(sim, (margem, margem + (max(sim.height, tex.height) - sim.height) // 2))
    tela.alpha_composite(tex, (margem + sim.width + gap, margem + (max(sim.height, tex.height) - tex.height) // 2))
    tela.save(destino)
    print("composto", destino, tela.size)

if __name__ == "__main__":
    img1, img2, pasta = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(pasta, exist_ok=True)
    # O símbolo e os lockups são gerados por gerar-corvo.py.
    wordmark(
        img1,
        os.path.join(pasta, "wordmark-claro.png"),
        os.path.join(pasta, "wordmark-escuro.png"),
    )
