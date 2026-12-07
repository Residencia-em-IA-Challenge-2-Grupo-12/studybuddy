"""Alocação determinística em disponibilidade contígua."""

import math
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import date

from app.modules.agentes.contratos import (
    AlinhamentoBloco,
    AvisoValidacao,
    BlocoEstudo,
    CargaCognitiva,
    ContextoEstudante,
    Material,
    gerar_bloco_ocorrencia_id,
)

from .janelas import Intervalo, TrechoLivre, hora, por_dia, recortar, trechos_livres
from .tecnicas import TECNICA_PADRAO, CardId, PresetId

_MOTIVOS: dict[AlinhamentoBloco, str] = {
    "preferido": "O foco aproveita o período circadiano preferencial para a carga.",
    "aceitavel": "O foco cabe em horário livre compatível com a carga.",
    "fallback_vale": "O foco usa parte do vale porque a demanda restante não coube em pico ou horário neutro.",
}


def blocos_necessarios(m: Material, foco_min: int) -> int:
    return math.ceil(m.horas_estimadas * 60 / foco_min)


def deficit_por_material(materiais: list[Material], blocos: list[BlocoEstudo]) -> dict[str, int]:
    feito: Counter[str] = Counter()
    for b in blocos:
        feito[b.material_id] += b.foco_min
    return {m.id: falta for m in materiais if (falta := math.ceil(m.horas_estimadas * 60) - feito[m.id]) > 0}


def avisos_alocacao(blocos: list[BlocoEstudo], deficit_min: int) -> list[AvisoValidacao]:
    avisos = [
        AvisoValidacao(
            codigo="FALLBACK_VALE", mensagem=_MOTIVOS["fallback_vale"], dia=b.dia, disciplina=b.disciplina,
            blocos_ids=[b.bloco_ocorrencia_id or b.id],
        )
        for b in blocos if b.alinhamento == "fallback_vale"
    ]
    if deficit_min:
        avisos.append(AvisoValidacao(
            codigo="DEFICIT_ESTUDO", mensagem="Parte do tempo estimado ficou fora da grade.",
        ))
    return avisos


def _minutos_em(ini: int, fim: int, intervalos: list[Intervalo]) -> int:
    return sum(max(0, min(fim, b) - max(ini, a)) for a, b in intervalos)


def _candidatas(
    trecho: TrechoLivre, foco: int, pausa: int, carga: CargaCognitiva,
    picos: list[Intervalo], vales: list[Intervalo],
) -> Iterator[tuple[int, int, int, int]]:
    reserva = foco + pausa
    ultimo = trecho.fim - reserva
    if ultimo < trecho.ini:
        return
    # A sobreposição muda de inclinação quando uma das bordas do foco cruza uma borda circadiana.
    # Encaixes múltiplos, medidos das duas bordas, evitam perder um bloco por um corte no meio.
    inicios = set(range(trecho.ini, ultimo + 1, reserva)) | set(range(ultimo, trecho.ini - 1, -reserva))
    total = (trecho.fim - trecho.ini) // reserva
    for a, b in [*picos, *vales]:
        inicios.update(i for i in (a - foco, b - foco, a, b) if trecho.ini <= i <= ultimo)
    for ini in sorted(inicios):
        pico = _minutos_em(ini, ini + foco, picos)
        vale = _minutos_em(ini, ini + foco, vales)
        perda = total - 1 - (ini - trecho.ini) // reserva - (ultimo - ini) // reserva
        if carga == "alta":
            categoria, desvio = (2, vale) if vale else (0 if pico else 1, -pico)
        else:
            categoria, desvio = (0, -vale) if vale else (1 if pico == 0 else 2, pico)
        yield categoria, perda, desvio, ini


def alocar(
    ctx: ContextoEstudante,
    *,
    foco_min: int = 25,
    pausa_min: int = 5,
    materiais: list[Material] | None = None,
    necessidade: Callable[[Material], int] | None = None,
    urgentes: set[str] | frozenset[str] = frozenset(),
    max_blocos_dia: int | None = None,
    max_blocos_semana: int | None = None,
    trechos_base: list[TrechoLivre] | None = None,
    carga_inicial: dict[date, int] | None = None,
    preset_id: PresetId | None = None,
) -> tuple[list[BlocoEstudo], list[str]]:
    """Intercala materiais em ordem de prioridade e espalha seus blocos pela semana."""
    materiais = materiais if materiais is not None else sorted(ctx.materiais, key=lambda m: m.id)
    faltam = {m.id: (necessidade(m) if necessidade else blocos_necessarios(m, foco_min)) for m in materiais}
    livres = trechos_base if trechos_base is not None else trechos_livres(ctx)
    picos, vales = por_dia(ctx.picos), por_dia(ctx.vales)
    do_material: Counter[tuple[str, date]] = Counter()
    do_dia: Counter[date] = Counter(carga_inicial or {})
    blocos: list[BlocoEstudo] = []
    reserva = foco_min + pausa_min

    def candidatas(m: Material, *, fallback: bool):
        for trecho in livres:
            dia = trecho.dia
            if (m.prazo is not None and dia >= m.prazo) or (
                max_blocos_dia is not None and do_dia[dia] >= max_blocos_dia
            ):
                continue
            for categoria, perda, desvio, inicio in _candidatas(
                trecho, foco_min, pausa_min, m.carga, picos.get(dia, []), vales.get(dia, []),
            ):
                if (m.carga == "alta" and categoria == 2) == fallback:
                    yield categoria, perda, desvio, do_material[m.id, dia], dia, inicio

    prioritarios = [m for m in materiais if m.id in urgentes]
    demais = [m for m in materiais if m.id not in urgentes]
    for fallback in (False, True):
        for grupo in (prioritarios, demais):
            pendentes = [m for m in grupo if faltam[m.id] > 0 and (not fallback or m.carga == "alta")]
            while pendentes and (max_blocos_semana is None or len(blocos) < max_blocos_semana):
                rodada = []
                for m in pendentes:
                    if max_blocos_semana is not None and len(blocos) >= max_blocos_semana:
                        break
                    melhor = min(candidatas(m, fallback=fallback), default=None)
                    if melhor is None:
                        continue
                    categoria, _, _, _, dia, ini = melhor
                    inicio, fim = hora(ini), hora(ini + foco_min)
                    alinhamento: AlinhamentoBloco = (
                        "fallback_vale" if fallback else "preferido" if categoria == 0 else "aceitavel"
                    )
                    tecnica, justificativa, fontes = TECNICA_PADRAO[m.carga]
                    blocos.append(BlocoEstudo(
                        id="", dia=dia, inicio=inicio, fim=fim, disciplina=m.disciplina,
                        material_id=m.id, carga=m.carga, tecnica=tecnica, foco_min=foco_min, pausa_min=pausa_min,
                        justificativa=justificativa, fontes=list(fontes),
                        bloco_ocorrencia_id=gerar_bloco_ocorrencia_id(ctx.estudante_id, dia, inicio, fim, m.id),
                        alinhamento=alinhamento, motivo_escolha=_MOTIVOS[alinhamento], preset_id=preset_id,
                        card_id=CardId.RECUPERACAO_ATIVA if m.carga == "alta" else None,
                    ))
                    livres = recortar(livres, {dia: [(ini, ini + reserva)]})
                    do_material[m.id, dia] += 1
                    do_dia[dia] += 1
                    faltam[m.id] -= 1
                    if faltam[m.id] > 0:
                        rodada.append(m)
                pendentes = rodada

    blocos.sort(key=lambda b: (b.dia, b.inicio))
    return (
        [b.model_copy(update={"id": f"b{i:02d}"}) for i, b in enumerate(blocos, start=1)],
        [m.id for m in materiais if faltam[m.id] > 0],
    )
