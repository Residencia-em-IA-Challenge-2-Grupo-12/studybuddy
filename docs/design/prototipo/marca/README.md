# Marca — StudyBuddy

Marca do redesenho em **contorno**: o corvo de capelo e monóculo, com o livro e o brilho
laranja, desenhado com traço (sem preenchimento) e fundo transparente. O lettering
“StudyBuddy” continua o mesmo dos lockups anteriores.

## Arquivos

| Arquivo | Tamanho | Uso |
|---|---|---|
| [`logo-horizontal-claro.png`](logo-horizontal-claro.png) | 1848×460 | Fundos claros: corvo em tinta e “Buddy” em laranja |
| [`logo-horizontal-escuro.png`](logo-horizontal-escuro.png) | 1848×460 | Fundos escuros: corvo em off-white e “Buddy” no laranja do tema escuro |
| [`simbolo.png`](simbolo.png) | 1024×1024 | Só o corvo, para favicon, avatar e cabeçalho compacto (tema claro) |
| [`simbolo-escuro.png`](simbolo-escuro.png) | 1024×1024 | Só o corvo no tema escuro |
| [`wordmark-claro.png`](wordmark-claro.png) | 1029×231 | Só o lettering, para composições |
| [`wordmark-escuro.png`](wordmark-escuro.png) | 1029×231 | Só o lettering na versão escura |
| [`gerar-corvo.py`](gerar-corvo.py) | — | Gera o símbolo e os lockups a partir da referência em contorno |
| [`gerar-marca.py`](gerar-marca.py) | — | Gera os wordmarks a partir do lockup original em JPG |

## Cores

| Elemento | Tema claro | Tema escuro |
|---|---|---|
| Traço do corvo | tinta `#1F2026` | off-white `#F1F1EF` |
| Brilho | laranja `#F05A1E` | laranja claro `#FF8A52` |
| “Study” no wordmark | tinta `#1F2026` | off-white `#F1F1EF` |
| “Buddy” no wordmark | laranja `#F05A1E` | laranja claro `#FF8A52` |

## Como usar

- Em fundo claro, use `logo-horizontal-claro.png`.
- Em fundo escuro, use `logo-horizontal-escuro.png`.
- Mantenha a proporção original e uma área de respiro de pelo menos a altura do símbolo.
- Em tamanhos muito pequenos (abaixo de ~40px), prefira o símbolo isolado ao lockup, porque o
  capelo e o monóculo perdem detalhe.

## Regerar

Com Pillow e NumPy instalados:

```sh
# Wordmarks (a partir do lockup original em JPG)
python3 gerar-marca.py lockup.jpg simbolo.jpg .

# Símbolo e lockups (a partir da referência em contorno)
python3 gerar-corvo.py referencia.png .
```

O `gerar-marca.py` só grava os wordmarks. O símbolo e os lockups vêm do `gerar-corvo.py`, que
remove o fundo da referência, preserva o brilho laranja e recoloriza o traço nos dois temas.
Se regenerar os wordmarks, rode o `gerar-corvo.py` em seguida para recompor os lockups.

## Integração no mockup

O [protótipo do redesenho](../README.md) usa o lockup no cabeçalho, na autenticação e no
onboarding, alternando `logo-horizontal-claro.png` e `logo-horizontal-escuro.png` conforme o
tema.
