"""Normalização determinística de datas para extração de PDFs ([6.2]).

Trata datas completas (`YYYY-MM-DD`, `DD/MM/YYYY`) e datas `DD/MM` sem ano usando
`semana_inicio`, `semestre` (ex.: "2026/2") ou o ano detectado no cabeçalho do documento.
Datas ambíguas sinalizam `ambigua=True` para acionar `requer_confirmacao`.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_DMY = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})$")
_DM = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})$")
_SEMESTRE = re.compile(r"\b(20\d{2})\s*[/.\-]\s*([12])\b")
_ANO_SOLTO = re.compile(r"\b(20\d{2})\b")
_MULTI_DATAS = re.compile(r"\d{1,2}/\d{1,2}.*(?:\bou\b|\ba\b|\bate\b|\b-\b).*\d{1,2}/\d{1,2}", re.IGNORECASE)


@dataclass(frozen=True)
class DataNormalizada:
    data: date | None
    ambigua: bool
    aviso: str | None = None


def extrair_ano_semestre(texto: str) -> tuple[int | None, int | None]:
    """Detecta `(ano, semestre)` em cabeçalhos como '2026/2', '2026.1' ou apenas '2026'."""
    m = _SEMESTRE.search(texto)
    if m:
        return int(m.group(1)), int(m.group(2))
    m_ano = _ANO_SOLTO.search(texto)
    if m_ano:
        return int(m_ano.group(1)), None
    return None, None


def _parse_semestre(semestre: str | None) -> tuple[int | None, int | None]:
    if not semestre:
        return None, None
    return extrair_ano_semestre(semestre)


def _construir_data(ano: int, mes: int, dia: int) -> date | None:
    try:
        return date(ano, mes, dia)
    except ValueError:
        return None


def normalizar_data(
    bruta: str | date | None,
    *,
    semana_inicio: date | None = None,
    semestre: str | None = None,
    ano_documento: int | None = None,
) -> DataNormalizada:
    """Normaliza uma data extraída para `date`, sinalizando ambiguidade quando necessário."""
    if bruta is None:
        return DataNormalizada(data=None, ambigua=False)
    if isinstance(bruta, date):
        return DataNormalizada(data=bruta, ambigua=False)

    texto = bruta.strip()
    if not texto:
        return DataNormalizada(data=None, ambigua=False)

    # Expressões com múltiplas datas (ex.: "03/12 ou 04/12") são inerentemente ambíguas
    if _MULTI_DATAS.search(texto):
        return DataNormalizada(
            data=None,
            ambigua=True,
            aviso=f"data ambígua '{texto}' — confirme manualmente",
        )

    m_iso = _ISO.match(texto)
    if m_iso:
        d = _construir_data(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        if d is None:
            return DataNormalizada(data=None, ambigua=True, aviso=f"data ISO inválida '{texto}'")
        return DataNormalizada(data=d, ambigua=False)

    m_dmy = _DMY.match(texto)
    if m_dmy:
        dia, mes, ano = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if ano < 100:
            ano += 2000
        d = _construir_data(ano, mes, dia)
        if d is None:
            return DataNormalizada(data=None, ambigua=True, aviso=f"data inválida '{texto}'")
        return DataNormalizada(data=d, ambigua=False)

    m_dm = _DM.match(texto)
    if m_dm:
        dia, mes = int(m_dm.group(1)), int(m_dm.group(2))
        ano_sem, num_sem = _parse_semestre(semestre)
        ano_ref = semana_inicio.year if semana_inicio is not None else (ano_sem or ano_documento)
        if ano_ref is None:
            return DataNormalizada(
                data=None,
                ambigua=True,
                aviso=f"data '{texto}' sem ano e sem referência de semana/semestre",
            )

        ambigua = False
        aviso: str | None = None

        # Virada de ano: semana_inicio no fim do ano (nov/dez) com data em jan/fev -> ano seguinte
        if semana_inicio is not None and semana_inicio.month >= 11 and mes <= 2:
            ano_ref += 1
            ambigua = True
            aviso = f"data '{texto}' sem ano assumida na virada para {ano_ref} — confirme"

        d = _construir_data(ano_ref, mes, dia)
        if d is None:
            return DataNormalizada(data=None, ambigua=True, aviso=f"data '{texto}' inválida para o ano {ano_ref}")

        # Coerência com semestre explícito (1º sem: jan-jul; 2º sem: jul-dez)
        if num_sem == 1 and mes > 7:
            ambigua = True
            aviso = f"data '{texto}' fora do 1º semestre ({semestre}) — confirme"
        elif num_sem == 2 and mes < 7:
            ambigua = True
            aviso = f"data '{texto}' fora do 2º semestre ({semestre}) — confirme"

        # Se a data inferida sem ano cair muito antes da semana_inicio (> 30 dias) ou muito longe (> 180 dias)
        if semana_inicio is not None:
            delta = (d - semana_inicio).days
            if delta < -30 or delta > 180:
                ambigua = True
                aviso = f"data '{texto}' normalizada como {d.isoformat()} distante de semana_inicio ({semana_inicio.isoformat()}) — confirme"

        return DataNormalizada(data=d, ambigua=ambigua, aviso=aviso)

    # Qualquer texto relativo/não-estruturado ("próxima sexta", "a definir", etc.)
    return DataNormalizada(
        data=None,
        ambigua=True,
        aviso=f"data não estruturada/ambígua '{texto}' — confirme manualmente",
    )


_DIAS_SEMANA = {
    "seg": 0,
    "segunda": 0,
    "segunda-feira": 0,
    "2a": 0,
    "ter": 1,
    "terca": 1,
    "terca-feira": 1,
    "3a": 1,
    "qua": 2,
    "quarta": 2,
    "quarta-feira": 2,
    "4a": 2,
    "qui": 3,
    "quinta": 3,
    "quinta-feira": 3,
    "5a": 3,
    "sex": 4,
    "sexta": 4,
    "sexta-feira": 4,
    "6a": 4,
    "sab": 5,
    "sabado": 5,
    "dom": 6,
    "domingo": 6,
}


def resolver_dia_semana(dia_semana: str | None, semana_inicio: date | None) -> date | None:
    """Converte um dia da semana (ex.: 'Seg', 'Quarta-feira') na data dentro da semana do plano.

    A semana do plano abrange os 7 dias `[semana_inicio, semana_inicio + 6]`.
    """
    if not dia_semana or semana_inicio is None:
        return None
    sem_acento = unicodedata.normalize("NFKD", dia_semana.strip().lower()).encode("ascii", "ignore").decode()
    limpo = re.sub(r"[.\s]+", " ", sem_acento).strip().replace(" feira", "-feira").replace("ª", "a")
    chave = limpo.split()[0] if limpo not in _DIAS_SEMANA and limpo else limpo
    alvo = _DIAS_SEMANA.get(limpo)
    if alvo is None:
        alvo = _DIAS_SEMANA.get(chave)
    if alvo is None:
        return None
    deslocamento = (alvo - semana_inicio.weekday()) % 7
    return semana_inicio + timedelta(days=deslocamento)
