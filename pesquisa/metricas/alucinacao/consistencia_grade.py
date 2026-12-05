"""Dias e horários citados na resposta que não existem na grade ([0.4], item 2).

A justificativa do Analysis e a mensagem do Communication falam da grade ("na segunda às 08:00..."). Cada dia da
semana citado precisa ter bloco, e cada horário citado precisa cair dentro de um bloco (início, fim ou o fim da
pausa que vem depois dele). Quando a frase cita um único dia, o horário tem de ser de um bloco desse dia.

Os blocos entram como dicionários com `dia` (data ISO), `inicio`, `fim` ("HH:MM") e, opcional, `pausa_min`,
o mesmo formato do `BlocoEstudo` serializado.
"""

from __future__ import annotations

import re
from datetime import date

from .numeros import _sem_acento, extrair

DIAS = ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo")
_DIA = re.compile(r"\b(segunda|terca|quarta|quinta|sexta|sabado|domingo)(?:-feira)?s?\b")
_FRASE = re.compile(r"(?<=[.!?\n])\s+")


def _minutos(hhmm: str) -> int:
    h, m = hhmm.split(":")[:2]
    return int(h) * 60 + int(m)


def _intervalos(blocos: list[dict]) -> dict[str, list[tuple[int, int]]]:
    por_dia: dict[str, list[tuple[int, int]]] = {}
    for b in blocos:
        dia = DIAS[date.fromisoformat(str(b["dia"])).weekday()]
        fim = _minutos(str(b["fim"]))
        por_dia.setdefault(dia, []).append((_minutos(str(b["inicio"])), fim + int(b.get("pausa_min") or 0)))
    return por_dia


def checar(texto: str, blocos: list[dict]) -> dict:
    por_dia = _intervalos(blocos)
    todos = [i for lista in por_dia.values() for i in lista]
    dias_fora, horarios_fora = [], []
    for frase in _FRASE.split(_sem_acento(texto).lower()):
        dias = list(dict.fromkeys(_DIA.findall(frase)))
        dias_fora += [d for d in dias if d not in por_dia]
        alvo = por_dia.get(dias[0], []) if len(dias) == 1 else todos
        for tipo, valor in extrair(frase):
            if tipo == "horario" and not any(a <= _minutos(valor) <= b for a, b in alvo):
                horarios_fora.append(valor)
    dias_fora, horarios_fora = list(dict.fromkeys(dias_fora)), list(dict.fromkeys(horarios_fora))
    return {"dias_fora_da_grade": dias_fora, "horarios_fora_da_grade": horarios_fora,
            "consistente": not dias_fora and not horarios_fora}


def blocos_de_proposta(proposta: dict) -> list[dict]:
    """Os blocos de uma `PropostaGrade` serializada, no formato deste módulo."""
    return [{"dia": b["dia"], "inicio": b["inicio"][:5], "fim": b["fim"][:5], "pausa_min": b.get("pausa_min", 0)}
            for b in proposta.get("blocos", [])]


__all__ = ["DIAS", "blocos_de_proposta", "checar"]
