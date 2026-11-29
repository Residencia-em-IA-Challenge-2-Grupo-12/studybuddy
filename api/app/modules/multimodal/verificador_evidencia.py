"""Conferência determinística de evidências em Python ([6.2]).

Mesma filosofia do verificador de citações (`rag/verificador.py`):
- Nenhum campo mantém uma evidência cujo trecho não exista no texto da página.
- Nenhum prazo sobrevive sem evidência válida no documento (garantia contra alucinação de datas).
- Campos sem evidência válida são descartados ou sinalizados com `requer_confirmacao=True` + aviso.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

_TOKENS = re.compile(r"[a-z0-9]{2,}")
_DATA_NO_TRECHO = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?\b|\b(\d{4})-(\d{2})-(\d{2})\b")


def normalizar_busca(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    limpo = re.sub(r"[^a-z0-9:/\-\s]", " ", sem_acento)
    return " ".join(limpo.split())


def trecho_existe_na_pagina(trecho: str, texto_pagina: str) -> bool:
    """Confere se `trecho` ocorre no `texto_pagina` após normalização de acentos, espaços e pontuação."""
    t_norm = normalizar_busca(trecho)
    p_norm = normalizar_busca(texto_pagina)
    if len(t_norm) < 4 or not p_norm:
        return False
    if t_norm in p_norm:
        return True

    t_compacto = " ".join(re.sub(r"[^a-z0-9\s]", " ", t_norm).split())
    p_compacto = " ".join(re.sub(r"[^a-z0-9\s]", " ", p_norm).split())
    if len(t_compacto) >= 4 and t_compacto in p_compacto:
        return True

    tokens_t = _TOKENS.findall(t_compacto)
    tokens_p = set(_TOKENS.findall(p_compacto))
    if len(tokens_t) < 2:
        return False

    # Todos os tokens numéricos (datas/horários/números de prova) do trecho precisam existir na página
    numeros_t = [tk for tk in tokens_t if any(ch.isdigit() for ch in tk)]
    if any(num not in tokens_p for num in numeros_t):
        return False

    encontrados = sum(1 for tk in tokens_t if tk in tokens_p)
    return (encontrados / len(tokens_t)) >= 0.85


def evidencia_sustenta_data(trecho: str, data_alvo: date) -> bool:
    """Confere se o trecho de evidência contém dia/mês compatíveis com `data_alvo`."""
    for m in _DATA_NO_TRECHO.finditer(trecho):
        if m.group(1) and m.group(2):
            dia, mes = int(m.group(1)), int(m.group(2))
            ano_txt = m.group(3)
            if dia == data_alvo.day and mes == data_alvo.month:
                if not ano_txt:
                    return True
                ano = int(ano_txt) + 2000 if len(ano_txt) == 2 else int(ano_txt)
                if ano == data_alvo.year:
                    return True
        elif m.group(4) and m.group(5) and m.group(6):
            if (
                int(m.group(4)) == data_alvo.year
                and int(m.group(5)) == data_alvo.month
                and int(m.group(6)) == data_alvo.day
            ):
                return True
    return False
