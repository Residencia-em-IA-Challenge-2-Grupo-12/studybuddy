"""Números, porcentagens, horários e datas da resposta que não aparecem no contexto ([0.4], item 1).

Cada valor é normalizado antes da comparação, para que formatos diferentes do mesmo valor batam:
"8h", "8:00" e "08h00" viram `08:00`; "1,5" e "1.5" viram `1.5`; "25%" vira `25`; "07/12" e "07/12/2026" viram
`07/12`. Ficam de fora o que não é afirmação: a marcação de citação (`[Fonte: artigo_03_x.txt]`) e o número de
item de lista no começo da linha.

Um valor "sem base" não prova alucinação (o modelo pode ter feito uma conta certa, como 90 min a partir de
08:00–09:30), mas aponta onde olhar. A taxa é a fração de valores da resposta sem base no contexto.
"""

from __future__ import annotations

import re
import unicodedata

_CITACAO = re.compile(r"\[(?:fonte|fragmento|fontes)\b[^\]]*\]", re.IGNORECASE)
_ITEM_DE_LISTA = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)
_ID_ARTIGO = re.compile(r"\bartigo_[\w.\-]+", re.IGNORECASE)
_HORARIO = re.compile(r"(?<![\d,.])\b([01]?\d|2[0-3])(?::|h(?![a-z]))([0-5]\d)?(?![\d%])")
_DATA = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b|\b(\d{4})-(\d{2})-(\d{2})\b")
_NUMERO = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)(\s*%)?(?![\w])")


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()


def _numero(valor: str) -> str:
    v = valor.replace(",", ".")
    return str(float(v)).removesuffix(".0") if "." in v else str(int(v))


def extrair(texto: str) -> list[tuple[str, str]]:
    """Valores do texto como (tipo, valor normalizado), na ordem em que aparecem; tipos: horario, data, numero."""
    t = _ITEM_DE_LISTA.sub(" ", _ID_ARTIGO.sub(" ", _CITACAO.sub(" ", _sem_acento(texto).lower())))
    achados: list[tuple[int, str, str]] = []
    ocupado: list[tuple[int, int]] = []

    def livre(m: re.Match) -> bool:
        return not any(a < m.end() and m.start() < b for a, b in ocupado)

    for m in _DATA.finditer(t):
        if m.group(4):
            dia, mes = m.group(6), m.group(5)
        else:
            dia, mes = m.group(1), m.group(2)
            if not (1 <= int(dia) <= 31 and 1 <= int(mes) <= 12):
                continue
        achados.append((m.start(), "data", f"{int(dia):02d}/{int(mes):02d}"))
        ocupado.append(m.span())
    for m in _HORARIO.finditer(t):
        if not livre(m):
            continue
        achados.append((m.start(), "horario", f"{int(m.group(1)):02d}:{m.group(2) or '00'}"))
        ocupado.append(m.span())
    for m in _NUMERO.finditer(t):
        if not livre(m):
            continue
        achados.append((m.start(), "numero", _numero(m.group(1))))
    return [(tipo, valor) for _, tipo, valor in sorted(achados)]


def checar(resposta: str, contexto: str) -> dict:
    """Valores da resposta sem base no contexto. Um horário do contexto também vale como seus números."""
    base = set(extrair(contexto))
    numeros_base = {v for t, v in base if t == "numero"}
    for t, v in list(base):
        if t == "horario":
            h, m = v.split(":")
            numeros_base |= {str(int(h)), str(int(m))}
    valores = list(dict.fromkeys(extrair(resposta)))
    sem_base = [f"{t}:{v}" for t, v in valores
                if (t, v) not in base and not (t == "numero" and v in numeros_base)]
    return {"valores": len(valores), "sem_base": sem_base,
            "taxa_sem_base": round(len(sem_base) / len(valores), 4) if valores else 0.0}
