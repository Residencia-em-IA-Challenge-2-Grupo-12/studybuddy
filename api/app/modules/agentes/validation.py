"""Camada de Validation determinística da grade de estudos. Só regras, sem LLM.

Recebe uma `PropostaGrade` e um `ContextoEstudante` (com janelas livres/ocupadas vindas
da integração com o Google Agenda via `ProvedorAgenda`, além de sono, refeições, vales
circadianos e check-in) e devolve um `ResultadoValidacao`.

Regras verificadas:
  - `CONFLITO_AGENDA`: nenhum bloco de estudo pode se sobrepor a eventos ocupados
    (intervalos semiabertos `[inicio, fim)` — eventos adjacentes não conflitam).
    Aceita opcionalmente um `ProvedorAgenda` para conferir compromissos atualizados
    diretamente na agenda (ex.: Google Calendar) antes da gravação.
  - `INTEGRIDADE_CIRCADIANA`: protege sono, higiene do sono (margem configurável em
    `config.py`, padrão 60 min antes de dormir), janelas de
    refeição e vales circadianos/pós-prandiais (blocos de alta carga).
  - `SOBRECARGA`: limita a carga total diária e o tamanho máximo de foco contínuo sem
    pausa, aplicando corte automático (até `validation_percentual_corte`, padrão 30%)
    quando o check-in indica estresse alto ou privação de sono.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, time

from app.core.config import settings

from .contratos import (
    BlocoEstudo,
    ContextoEstudante,
    Janela,
    PropostaGrade,
    ProvedorAgenda,
    ResultadoValidacao,
    Violacao,
)

from .limiares import LimiaresEfetivos as LimiaresEfetivos
from .limiares import calcular_limiares as calcular_limiares
from .limiares import janelas_higiene_sono as janelas_higiene_sono
from .limiares import Intervalo, _SEGUNDOS_DIA, _para_segundos, _por_dia
from .analysis.alocacao import avisos_alocacao

REGRA_CONFLITO_AGENDA = "CONFLITO_AGENDA"
REGRA_INTEGRIDADE_CIRCADIANA = "INTEGRIDADE_CIRCADIANA"
REGRA_SOBRECARGA = "SOBRECARGA"

HIGIENE_SONO_PADRAO_MIN = settings.validation_margem_sono_min

_DIAS_SEMANA = (
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
)

def _formatar_hora(t: time) -> str:
    return t.strftime("%H:%M") if t.second == 0 else t.strftime("%H:%M:%S")


def _formatar_segundos(seg: int) -> str:
    if seg >= _SEGUNDOS_DIA:
        return "24:00"
    horas, resto = divmod(seg, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02d}:{minutos:02d}" if segundos == 0 else f"{horas:02d}:{minutos:02d}:{segundos:02d}"


def _formatar_duracao(minutos: int) -> str:
    horas, resto = divmod(minutos, 60)
    if horas and resto:
        return f"{horas}h{resto:02d} ({minutos} min)"
    if horas:
        return f"{horas}h ({minutos} min)"
    return f"{minutos} min"


def _nome_dia(dia: date) -> str:
    return _DIAS_SEMANA[dia.weekday()]


def _sobrepoe(a: Intervalo, b: Intervalo) -> bool:
    """Sobreposição estrita de intervalos semiabertos [inicio, fim)."""
    return max(a[0], b[0]) < min(a[1], b[1])


def _intervalo_bloco(bloco: BlocoEstudo) -> Intervalo:
    return _para_segundos(bloco.inicio), _para_segundos(bloco.fim) + bloco.pausa_min * 60


def _encontrar_sobreposta(iv_bloco: Intervalo, janelas: list[Intervalo]) -> Intervalo | None:
    for iv in janelas:
        if _sobrepoe(iv_bloco, iv):
            return iv
    return None


def _eh_noturno(seq: list[BlocoEstudo]) -> bool:
    """Identifica estudo contínuo em período noturno (início >= 18h ou término >= 20h)."""
    return _para_segundos(seq[0].inicio) >= 18 * 3600 or _para_segundos(seq[-1].fim) >= 20 * 3600


def formatar_relatorio(resultado: ResultadoValidacao) -> str:
    """Formata um `ResultadoValidacao` em relatório legível para logs, demonstração ou reajuste."""
    if resultado.status == "APROVADO":
        return "APROVADO: nenhuma violação encontrada."

    linhas = [f"REPROVADO ({len(resultado.violacoes)} violação(ões)):"]
    for v in resultado.violacoes:
        alvo = f"bloco={v.bloco_id}" if v.bloco_id else "dia inteiro"
        excesso = f" | excesso={v.excesso_min} min" if v.excesso_min is not None else ""
        linhas.append(f"- [{v.regra}] {v.dia.isoformat()} ({alvo}{excesso}): {v.mensagem}")
    return "\n".join(linhas)


def verificar_conflito_agenda(
    proposta: PropostaGrade,
    contexto: ContextoEstudante,
    *,
    ocupados_extras: Iterable[Janela] = (),
) -> list[Violacao]:
    """Regra `CONFLITO_AGENDA`: nenhum bloco sobreposto a eventos ocupados da agenda."""
    # Unifica apenas eventos que se sobrepõem (comum em convites simultâneos no Google Agenda),
    # preservando compromissos adjacentes (ex.: 09:00-10:00 e 10:00-11:00) para mensagens precisas.
    ocupados_por_dia = _por_dia([*contexto.ocupados, *ocupados_extras], unir_adjacentes=False)
    violacoes: list[Violacao] = []

    for bloco in proposta.blocos:
        iv_bloco = _intervalo_bloco(bloco)
        faixa_bloco = f"{_formatar_hora(bloco.inicio)}–{_formatar_hora(bloco.fim)}"
        if bloco.pausa_min:
            faixa_bloco += f", pausa até {_formatar_segundos(iv_bloco[1])}"
        for occ_ini, occ_fim in ocupados_por_dia.get(bloco.dia, []):
            if _sobrepoe(iv_bloco, (occ_ini, occ_fim)):
                violacoes.append(
                    Violacao(
                        regra=REGRA_CONFLITO_AGENDA,
                        dia=bloco.dia,
                        bloco_id=bloco.id,
                        mensagem=(
                            f"{_nome_dia(bloco.dia)}: o bloco {bloco.id} ({faixa_bloco}, {bloco.disciplina}) "
                            f"se sobrepõe ao compromisso das {_formatar_segundos(occ_ini)} às "
                            f"{_formatar_segundos(occ_fim)}; mover {bloco.foco_min} min para um horário livre."
                        ),
                        excesso_min=None,
                    )
                )
    return violacoes


def verificar_integridade_circadiana(
    proposta: PropostaGrade,
    contexto: ContextoEstudante,
    *,
    higiene_sono_min: int | None = None,
) -> list[Violacao]:
    """Regra `INTEGRIDADE_CIRCADIANA`: protege sono, higiene do sono, refeições e vales circadianos."""
    margem = settings.validation_margem_sono_min if higiene_sono_min is None else higiene_sono_min
    sono_por_dia = _por_dia(contexto.sono, unir_adjacentes=True)
    higiene_por_dia = janelas_higiene_sono(contexto.sono, higiene_sono_min=margem)
    refeicoes_por_dia = _por_dia(contexto.refeicoes, unir_adjacentes=True)
    vales_por_dia = _por_dia(contexto.vales, unir_adjacentes=True)

    violacoes: list[Violacao] = []
    for bloco in proposta.blocos:
        iv_bloco = _intervalo_bloco(bloco)
        alta = bloco.carga == "alta"
        rotulo_carga = "alta carga" if alta else "baixa carga"
        dia_txt = _nome_dia(bloco.dia)
        faixa_bloco = f"{_formatar_hora(bloco.inicio)}–{_formatar_hora(bloco.fim)}"

        iv_sono = _encontrar_sobreposta(iv_bloco, sono_por_dia.get(bloco.dia, []))
        if iv_sono is not None:
            violacoes.append(
                Violacao(
                    regra=REGRA_INTEGRIDADE_CIRCADIANA,
                    dia=bloco.dia,
                    bloco_id=bloco.id,
                    mensagem=(
                        f"{dia_txt}: bloco {bloco.id} de {rotulo_carga} ({faixa_bloco}) invade a janela de sono "
                        f"({_formatar_segundos(iv_sono[0])}–{_formatar_segundos(iv_sono[1])}), violando o descanso "
                        f"circadiano; mover {bloco.foco_min} min para fora do horário de sono."
                    ),
                    excesso_min=None,
                )
            )
        else:
            iv_higiene = _encontrar_sobreposta(iv_bloco, higiene_por_dia.get(bloco.dia, []))
            if iv_higiene is not None:
                violacoes.append(
                    Violacao(
                        regra=REGRA_INTEGRIDADE_CIRCADIANA,
                        dia=bloco.dia,
                        bloco_id=bloco.id,
                        mensagem=(
                            f"{dia_txt}: bloco {bloco.id} de {rotulo_carga} ({faixa_bloco}) cai na janela de higiene do "
                            f"sono ({margem} min antes de dormir, "
                            f"{_formatar_segundos(iv_higiene[0])}–{_formatar_segundos(iv_higiene[1])}); "
                            f"mover {bloco.foco_min} min para um horário anterior."
                        ),
                        excesso_min=None,
                    )
                )

        iv_refeicao = _encontrar_sobreposta(iv_bloco, refeicoes_por_dia.get(bloco.dia, []))
        if iv_refeicao is not None:
            violacoes.append(
                Violacao(
                    regra=REGRA_INTEGRIDADE_CIRCADIANA,
                    dia=bloco.dia,
                    bloco_id=bloco.id,
                    mensagem=(
                        f"{dia_txt}: bloco {bloco.id} de {rotulo_carga} ({faixa_bloco}) invade a janela de refeição "
                        f"({_formatar_segundos(iv_refeicao[0])}–{_formatar_segundos(iv_refeicao[1])}); "
                        f"mover {bloco.foco_min} min para fora do horário de refeição."
                    ),
                    excesso_min=None,
                )
            )

        if alta and bloco.alinhamento != "fallback_vale":
            iv_foco = (_para_segundos(bloco.inicio), _para_segundos(bloco.fim))
            iv_vale = _encontrar_sobreposta(iv_foco, vales_por_dia.get(bloco.dia, []))
            if iv_vale is not None:
                violacoes.append(
                    Violacao(
                        regra=REGRA_INTEGRIDADE_CIRCADIANA,
                        dia=bloco.dia,
                        bloco_id=bloco.id,
                        mensagem=(
                            f"{dia_txt}: bloco {bloco.id} de alta carga ({faixa_bloco}) está no vale pós-prandial "
                            f"({_formatar_segundos(iv_vale[0])}–{_formatar_segundos(iv_vale[1])}); "
                            f"mover {bloco.foco_min} min para uma janela de pico ou neutra."
                        ),
                        excesso_min=None,
                    )
                )

    return violacoes


def _carga_min(bloco: BlocoEstudo) -> int:
    """Minutos de carga de um bloco para a regra SOBRECARGA.

    Decisão: não validar `foco_min <= duração` em contratos.py porque fixtures existentes (ex.:
    23:00-23:59 com foco_min=60) quebrariam. Em vez disso a regra usa o maior entre `foco_min` e o
    intervalo real [inicio, fim): um bloco 08:00-12:00 com foco_min=25 conta 240 min, não 25.
    """
    intervalo = (_para_segundos(bloco.fim) - _para_segundos(bloco.inicio)) // 60
    return max(bloco.foco_min, intervalo)


def _sequencias_continuas(blocos_do_dia: list[BlocoEstudo]) -> list[list[BlocoEstudo]]:
    """Agrupa blocos do mesmo dia sem intervalo de pausa entre o fim de um e o início do próximo."""
    ordenados = sorted(blocos_do_dia, key=lambda b: (_para_segundos(b.inicio), _para_segundos(b.fim)))
    if not ordenados:
        return []

    grupos: list[list[BlocoEstudo]] = [[ordenados[0]]]
    fim_foco = _para_segundos(ordenados[0].fim)
    fim_reserva = _intervalo_bloco(ordenados[0])[1]
    for b in ordenados[1:]:
        ini, reserva = _intervalo_bloco(b)
        foco = _para_segundos(b.fim)
        if ini <= fim_foco or ini < fim_reserva:
            grupos[-1].append(b)
            fim_foco = max(fim_foco, foco)
            fim_reserva = max(fim_reserva, reserva)
        else:
            grupos.append([b])
            fim_foco, fim_reserva = foco, reserva
    return grupos


def verificar_sobrecarga(
    proposta: PropostaGrade,
    contexto: ContextoEstudante,
    *,
    carga_max_diaria_min: int | None = None,
    bloco_continuo_max_min: int | None = None,
    percentual_corte: float | None = None,
) -> list[Violacao]:
    """Regra `SOBRECARGA`: limita carga diária total e foco contínuo sem pausa, com corte pelo check-in."""
    limiares = calcular_limiares(
        contexto.checkin,
        carga_max_diaria_min=carga_max_diaria_min,
        bloco_continuo_max_min=bloco_continuo_max_min,
        percentual_corte=percentual_corte,
    )

    sufixo_corte = ""
    if limiares.percentual_corte_aplicado > 0:
        pct = round(limiares.percentual_corte_aplicado * 100)
        motivos_txt = " e ".join(limiares.motivos_corte)
        sufixo_corte = f" (limiar reduzido em {pct}% por {motivos_txt})"

    blocos_por_dia: dict[date, list[BlocoEstudo]] = defaultdict(list)
    for b in proposta.blocos:
        blocos_por_dia[b.dia].append(b)

    violacoes: list[Violacao] = []
    for dia in sorted(blocos_por_dia):
        blocos_dia = blocos_por_dia[dia]
        dia_txt = _nome_dia(dia)

        total_dia = sum(_carga_min(b) for b in blocos_dia)
        if total_dia > limiares.carga_max_diaria_min:
            excesso_dia = total_dia - limiares.carga_max_diaria_min
            violacoes.append(
                Violacao(
                    regra=REGRA_SOBRECARGA,
                    dia=dia,
                    bloco_id=None,
                    mensagem=(
                        f"{dia_txt} possui {_formatar_duracao(total_dia)} de estudo, excedendo o limite diário de "
                        f"{_formatar_duracao(limiares.carga_max_diaria_min)}{sufixo_corte}; "
                        f"cortar ou mover {excesso_dia} min para outro dia."
                    ),
                    excesso_min=excesso_dia,
                )
            )

        for seq in _sequencias_continuas(blocos_dia):
            duracao_seq = sum(_carga_min(b) for b in seq)
            if duracao_seq > limiares.bloco_continuo_max_min:
                excesso_seq = duracao_seq - limiares.bloco_continuo_max_min
                ini_txt = _formatar_hora(seq[0].inicio)
                fim_txt = _formatar_hora(seq[-1].fim)
                tipo_estudo = (
                    "estudo noturno ininterrupto" if _eh_noturno(seq) else "estudo contínuo ininterrupto"
                )
                impacto = ", violando o descanso circadiano" if _eh_noturno(seq) else ""
                violacoes.append(
                    Violacao(
                        regra=REGRA_SOBRECARGA,
                        dia=dia,
                        bloco_id=seq[0].id if len(seq) == 1 else None,
                        mensagem=(
                            f"{dia_txt} possui {_formatar_duracao(duracao_seq)} de {tipo_estudo} "
                            f"({ini_txt}–{fim_txt}), excedendo o máximo contínuo de "
                            f"{_formatar_duracao(limiares.bloco_continuo_max_min)}{sufixo_corte}{impacto}; "
                            f"cortar {excesso_seq} min ou dividir com pausas."
                        ),
                        excesso_min=excesso_seq,
                    )
                )
            else:
                for anterior, seguinte in zip(seq, seq[1:]):
                    intervalo = _para_segundos(seguinte.inicio) - _intervalo_bloco(anterior)[1]
                    if intervalo < 0:
                        violacoes.append(Violacao(
                            regra=REGRA_SOBRECARGA, dia=dia, bloco_id=seguinte.id,
                            mensagem=(f"{dia_txt}: a sessão {seguinte.id} começa antes de terminar a "
                                      f"reserva de foco e pausa do bloco {anterior.id}."),
                            excesso_min=min(seguinte.foco_min, (-intervalo + 59) // 60),
                        ))

    return violacoes


def validar(
    proposta: PropostaGrade,
    contexto: ContextoEstudante,
    *,
    higiene_sono_min: int | None = None,
    carga_max_diaria_min: int | None = None,
    bloco_continuo_max_min: int | None = None,
    percentual_corte: float | None = None,
    provedor_agenda: ProvedorAgenda | None = None,
) -> ResultadoValidacao:
    """Valida `PropostaGrade` + `ContextoEstudante` de forma 100% determinística (zero LLM)."""
    ocupados_extras: list[Janela] = []
    if provedor_agenda is not None and proposta.blocos:
        dias = [b.dia for b in proposta.blocos]
        _, ocupados_extras = provedor_agenda.ler_janelas(min(dias), max(dias))

    violacoes = [
        *verificar_conflito_agenda(proposta, contexto, ocupados_extras=ocupados_extras),
        *verificar_integridade_circadiana(proposta, contexto, higiene_sono_min=higiene_sono_min),
        *verificar_sobrecarga(
            proposta,
            contexto,
            carga_max_diaria_min=carga_max_diaria_min,
            bloco_continuo_max_min=bloco_continuo_max_min,
            percentual_corte=percentual_corte,
        ),
    ]

    ordem_bloco = {b.id: idx for idx, b in enumerate(proposta.blocos)}
    violacoes.sort(key=lambda v: (v.dia, ordem_bloco.get(v.bloco_id or "", len(ordem_bloco)), v.regra))

    status = "REPROVADO" if violacoes else "APROVADO"
    avisos = list(proposta.avisos)
    for aviso in avisos_alocacao(proposta.blocos, proposta.deficit_min):
        if aviso not in avisos:
            avisos.append(aviso)
    return ResultadoValidacao(status=status, violacoes=violacoes, avisos=avisos)


class AgenteValidation:
    """Fachada do agente de Validation determinístico (compatível com o Maestro)."""

    nome = "Validation"

    def __init__(
        self,
        *,
        higiene_sono_min: int | None = None,
        carga_max_diaria_min: int | None = None,
        bloco_continuo_max_min: int | None = None,
        percentual_corte: float | None = None,
        provedor_agenda: ProvedorAgenda | None = None,
    ) -> None:
        self.higiene_sono_min = higiene_sono_min
        self.carga_max_diaria_min = carga_max_diaria_min
        self.bloco_continuo_max_min = bloco_continuo_max_min
        self.percentual_corte = percentual_corte
        self.provedor_agenda = provedor_agenda

    def validar(self, proposta: PropostaGrade, contexto: ContextoEstudante) -> ResultadoValidacao:
        return validar(
            proposta,
            contexto,
            higiene_sono_min=self.higiene_sono_min,
            carga_max_diaria_min=self.carga_max_diaria_min,
            bloco_continuo_max_min=self.bloco_continuo_max_min,
            percentual_corte=self.percentual_corte,
            provedor_agenda=self.provedor_agenda,
        )
