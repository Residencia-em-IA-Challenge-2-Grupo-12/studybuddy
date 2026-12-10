"""Casos de uso das métricas de produto ([11.4]).

Os números saem do que o produto já guarda (planos confirmados, histórico de sessões, check-ins, perfil) e de
eventos que só existem como evento (`checkin_exibido`, `upload_processado`). Cada evento também vira uma linha de
log em JSON, com o `request_id` da requisição.
"""

from __future__ import annotations

import logging
from datetime import time
from uuid import uuid4

from app.modules.agentes.contratos import BlocoEstudo
from app.modules.agentes.research.circadiano import PICOS_PADRAO
from app.modules.estudante.modelos import HorarioSono, PerfilEstudante, RegistroHistoricoEstudo
from app.modules.estudante.repositorio import RepositorioEstudante

from .schemas import (
    CheckinsOut,
    CronotipoOut,
    ResumoMetricasOut,
    SessaoConcluidaIn,
    SessoesOut,
    SonoOut,
    UploadsOut,
)

logger = logging.getLogger("studybuddy.metricas")

DIA_MIN = 24 * 60


def registrar_evento(repo: RepositorioEstudante, estudante_id: str, nome: str, dados: dict | None = None) -> None:
    """Grava o evento e escreve o log. Nunca derruba a requisição que o originou."""
    logger.info("evento_produto", extra={"evento": nome, **(dados or {})})
    try:
        repo.registrar_evento(estudante_id, nome, dados or {})
    except Exception as exc:
        logger.warning("não consegui gravar o evento de produto", extra={"evento": nome, "erro": type(exc).__name__})


def registrar_sessao_concluida(repo: RepositorioEstudante, estudante_id: str,
                               dados: SessaoConcluidaIn) -> RegistroHistoricoEstudo:
    sessao = RegistroHistoricoEstudo(
        id=dados.bloco_id or f"sessao-{uuid4().hex[:12]}", estudante_id=estudante_id, material_id=dados.material_id,
        dia=dados.dia, minutos_estudados=dados.minutos_estudados, tecnica=dados.tecnica, concluido=True)
    salvo = repo.registrar_sessao_estudo(sessao)
    logger.info("evento_produto", extra={"evento": "sessao_concluida", "minutos": dados.minutos_estudados})
    return salvo


def _min(t: time) -> int:
    return t.hour * 60 + t.minute


def _intervalos_sono(sono: HorarioSono) -> list[tuple[int, int]]:
    ini, fim = _min(sono.inicio), _min(sono.fim)
    return [(ini, fim)] if ini < fim else [(ini, DIA_MIN), (0, fim)]


def _cruza(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def bloco_no_sono(bloco: BlocoEstudo, sono: HorarioSono) -> bool:
    janela = (_min(bloco.inicio), _min(bloco.fim))
    return any(_cruza(janela, s) for s in _intervalos_sono(sono))


def bloco_no_pico(bloco: BlocoEstudo, pico: tuple[time, time]) -> bool:
    return _cruza((_min(bloco.inicio), _min(bloco.fim)), (_min(pico[0]), _min(pico[1])))


def _taxa(parte: int, total: int) -> float | None:
    return round(parte / total, 4) if total else None


def _blocos_confirmados(repo: RepositorioEstudante, estudante_id: str) -> list[BlocoEstudo]:
    """Blocos do plano confirmado mais recente de cada semana."""
    vistos, blocos = set(), []
    for plano in repo.listar_planos_confirmados(estudante_id):  # mais recente primeiro
        if plano.semana_inicio in vistos:
            continue
        vistos.add(plano.semana_inicio)
        blocos.extend(plano.proposta.blocos)
    return blocos


def resumo(repo: RepositorioEstudante, estudante_id: str) -> ResumoMetricasOut:
    perfil = repo.obter_perfil(estudante_id) or PerfilEstudante(estudante_id=estudante_id)
    blocos = _blocos_confirmados(repo, estudante_id)

    concluidas = sum(1 for s in repo.listar_historico_estudo(estudante_id) if s.concluido)

    pico = PICOS_PADRAO[perfil.cronotipo]
    densos = [b for b in blocos if b.carga == "alta"]
    no_pico = sum(1 for b in densos if bloco_no_pico(b, pico))

    exibidos = len(repo.listar_eventos(estudante_id, "checkin_exibido"))
    # Conta o envio pela rota do check-in, não a tabela: o onboarding também grava um check-in inicial
    enviados = len(repo.listar_eventos(estudante_id, "checkin_enviado"))

    tempos = [float(e["dados"].get("segundos", 0.0)) for e in repo.listar_eventos(estudante_id, "upload_processado")]

    return ResumoMetricasOut(
        sessoes=SessoesOut(planejadas=len(blocos), concluidas=concluidas, taxa_conclusao=_taxa(concluidas, len(blocos))),
        cronotipo=CronotipoOut(cronotipo=perfil.cronotipo, pico=f"{pico[0]:%H:%M}-{pico[1]:%H:%M}",
                               blocos_densos=len(densos), densos_no_pico=no_pico,
                               percentual_no_pico=_taxa(no_pico, len(densos))),
        sono=SonoOut(janela_sono=f"{perfil.sono.inicio:%H:%M}-{perfil.sono.fim:%H:%M}",
                     blocos_no_sono=sum(1 for b in blocos if bloco_no_sono(b, perfil.sono))),
        checkins=CheckinsOut(exibidos=exibidos, enviados=enviados, taxa_resposta=_taxa(enviados, exibidos)),
        uploads=UploadsOut(quantidade=len(tempos), media_s=round(sum(tempos) / len(tempos), 3) if tempos else None,
                           maximo_s=round(max(tempos), 3) if tempos else None),
    )
