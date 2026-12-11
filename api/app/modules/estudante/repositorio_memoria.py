"""Repositório do estudante em memória, com a mesma semântica do Postgres (ordem, upsert e cifra da credencial).

Serve para demonstrações, métricas de pesquisa e testes que não precisam de banco. A equivalência com
`RepositorioEstudantePg` é conferida por `tests/test_repositorio_estudante.py`, que roda a mesma bateria nas duas.
"""

from __future__ import annotations

import itertools
import json
import logging
import threading
from datetime import date, datetime, time, timezone

from app.core import cifra
from app.modules.agentes.contratos import ContextoEstudante, Material, PropostaGrade

from .modelos import (
    CompromissoFixo,
    CredencialAgenda,
    MetaEstudo,
    PerfilEstudante,
    PlanoConfirmado,
    RegistroCheckIn,
    RegistroHistoricoEstudo,
)

logger = logging.getLogger("studybuddy.estudante.repositorio")


def _minuto(t: time | None) -> time | None:
    """O Postgres guarda horários como `HH:MM`; aqui os segundos também se perdem."""
    return None if t is None else t.replace(second=0, microsecond=0)


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


class RepositorioEstudanteMemoria:
    """Implementação em memória de `RepositorioEstudante`, segura entre threads."""

    usa_postgres = False

    def __init__(self) -> None:
        self._trava = threading.RLock()
        self._perfis: dict[str, PerfilEstudante] = {}
        self._materiais: dict[str, dict[str, tuple[int, Material]]] = {}
        self._metas: dict[str, dict[str, MetaEstudo]] = {}
        self._checkins: dict[str, list[tuple[int, RegistroCheckIn]]] = {}
        self._historico: dict[str, dict[str, RegistroHistoricoEstudo]] = {}
        self._compromissos: dict[str, dict[str, tuple[int, CompromissoFixo]]] = {}
        self._contextos: dict[str, dict[str, str]] = {}
        self._credenciais: dict[str, dict] = {}
        self._planos: dict[str, dict[str, tuple[str, str]]] = {}
        self._eventos: dict[str, list[dict]] = {}
        self._ids_checkin = itertools.count(1)
        self._anexos: list[dict] = []

    def anexar(self, dados: dict) -> None:
        """Dados de outro módulo, por estudante, que saem juntos na exclusão LGPD (sessão e notificações)."""
        self._anexos.append(dados)

    def _por_estudante(self) -> tuple[dict, ...]:
        return (self._materiais, self._metas, self._checkins, self._historico, self._compromissos,
                self._contextos, self._credenciais, self._planos, self._eventos, *self._anexos)

    def _garantir_perfil(self, estudante_id: str, **extra) -> None:
        if estudante_id not in self._perfis:
            self.salvar_perfil(PerfilEstudante(estudante_id=estudante_id, **extra))

    # ---------------------------------------------------------------- Exclusão ([8.3], RNF08)
    def excluir_estudante(self, estudante_id: str) -> int:
        with self._trava:
            total = self.contar_dados_do_estudante(estudante_id)
            for tabela in self._por_estudante():
                tabela.pop(estudante_id, None)
            self._perfis.pop(estudante_id, None)
            return total

    def contar_dados_do_estudante(self, estudante_id: str) -> int:
        with self._trava:
            total = 1 if estudante_id in self._perfis else 0
            for tabela in self._por_estudante():
                valor = tabela.get(estudante_id)
                if valor is None:
                    continue
                total += 1 if tabela is self._credenciais else len(valor)
            return total

    # ---------------------------------------------------------------- Perfil
    def salvar_perfil(self, perfil: PerfilEstudante) -> PerfilEstudante:
        with self._trava:
            self._perfis[perfil.estudante_id] = perfil.model_copy(update={
                "sono": perfil.sono.model_copy(update={"inicio": _minuto(perfil.sono.inicio),
                                                       "fim": _minuto(perfil.sono.fim)}),
                "refeicoes": perfil.refeicoes.model_copy(update={
                    "cafe": _minuto(perfil.refeicoes.cafe), "almoco": _minuto(perfil.refeicoes.almoco),
                    "jantar": _minuto(perfil.refeicoes.jantar)}),
                "expediente_inicio": _minuto(perfil.expediente_inicio),
                "expediente_fim": _minuto(perfil.expediente_fim),
            }, deep=True)
            return perfil

    def obter_perfil(self, estudante_id: str) -> PerfilEstudante | None:
        with self._trava:
            perfil = self._perfis.get(estudante_id)
            return None if perfil is None else perfil.model_copy(deep=True)

    def listar_perfis(self) -> list[PerfilEstudante]:
        with self._trava:
            return [self._perfis[eid].model_copy(deep=True) for eid in sorted(self._perfis)]

    # ---------------------------------------------------------------- Materiais
    def salvar_materiais(self, estudante_id: str, materiais: list[Material], *, substituir: bool = True) -> list[Material]:
        with self._trava:
            self._garantir_perfil(estudante_id)
            tabela = self._materiais.setdefault(estudante_id, {})
            if substituir:
                tabela.clear()
            for idx, m in enumerate(materiais):
                tabela[m.id] = (idx, m.model_copy(deep=True))
            return list(materiais)

    def listar_materiais(self, estudante_id: str) -> list[Material]:
        with self._trava:
            itens = sorted(self._materiais.get(estudante_id, {}).values(), key=lambda par: (par[0], par[1].id))
            return [m.model_copy(deep=True) for _, m in itens]

    def remover_material(self, estudante_id: str, material_id: str) -> bool:
        with self._trava:
            return self._materiais.get(estudante_id, {}).pop(material_id, None) is not None

    # ---------------------------------------------------------------- Compromissos fixos
    def salvar_compromisso(self, compromisso: CompromissoFixo) -> CompromissoFixo:
        with self._trava:
            self._garantir_perfil(compromisso.estudante_id)
            tabela = self._compromissos.setdefault(compromisso.estudante_id, {})
            normalizado = compromisso.model_copy(update={"inicio": _minuto(compromisso.inicio),
                                                         "fim": _minuto(compromisso.fim)})
            if compromisso.id in tabela:  # como o ON CONFLICT do Postgres: a ordem original fica
                ordem = tabela[compromisso.id][0]
            else:
                ordem = max((o for o, _ in tabela.values()), default=-1) + 1
            tabela[compromisso.id] = (ordem, normalizado)
            return compromisso

    def obter_compromisso(self, estudante_id: str, compromisso_id: str) -> CompromissoFixo | None:
        with self._trava:
            par = self._compromissos.get(estudante_id, {}).get(compromisso_id)
            return None if par is None else par[1].model_copy(deep=True)

    def listar_compromissos(self, estudante_id: str) -> list[CompromissoFixo]:
        with self._trava:
            itens = sorted(self._compromissos.get(estudante_id, {}).values(), key=lambda par: (par[0], par[1].id))
            return [c.model_copy(deep=True) for _, c in itens]

    def remover_compromisso(self, estudante_id: str, compromisso_id: str) -> bool:
        with self._trava:
            return self._compromissos.get(estudante_id, {}).pop(compromisso_id, None) is not None

    # ---------------------------------------------------------------- Metas
    def salvar_meta(self, meta: MetaEstudo) -> MetaEstudo:
        with self._trava:
            self._garantir_perfil(meta.estudante_id)
            self._metas.setdefault(meta.estudante_id, {})[meta.id] = meta.model_copy(deep=True)
            return meta

    def listar_metas(self, estudante_id: str) -> list[MetaEstudo]:
        with self._trava:
            metas = sorted(self._metas.get(estudante_id, {}).values(), key=lambda m: m.id)
            metas.sort(key=lambda m: m.prioridade, reverse=True)
            return [m.model_copy(deep=True) for m in metas]

    def remover_meta(self, estudante_id: str, meta_id: str) -> bool:
        with self._trava:
            return self._metas.get(estudante_id, {}).pop(meta_id, None) is not None

    # ---------------------------------------------------------------- Check-ins e histórico
    def registrar_checkin(self, registro: RegistroCheckIn) -> RegistroCheckIn:
        with self._trava:
            self._garantir_perfil(registro.estudante_id)
            self._checkins.setdefault(registro.estudante_id, []).append(
                (next(self._ids_checkin), registro.model_copy(deep=True)))
            return registro

    def _checkins_ordenados(self, estudante_id: str) -> list[RegistroCheckIn]:
        itens = sorted(self._checkins.get(estudante_id, []),
                       key=lambda par: (par[1].data_referencia, par[0]), reverse=True)
        return [r.model_copy(deep=True) for _, r in itens]

    def obter_ultimo_checkin(self, estudante_id: str) -> RegistroCheckIn | None:
        with self._trava:
            ordenados = self._checkins_ordenados(estudante_id)
            return ordenados[0] if ordenados else None

    def listar_checkins(self, estudante_id: str, limite: int | None = 30) -> list[RegistroCheckIn]:
        with self._trava:
            return self._checkins_ordenados(estudante_id)[:limite]

    def registrar_sessao_estudo(self, sessao: RegistroHistoricoEstudo) -> RegistroHistoricoEstudo:
        with self._trava:
            self._garantir_perfil(sessao.estudante_id)
            historico = self._historico.setdefault(sessao.estudante_id, {})
            anterior = historico.get(sessao.id)
            if anterior is not None:
                sessao = sessao.model_copy(update={
                    "planejado_min": anterior.planejado_min, "bloco_ocorrencia_id": anterior.bloco_ocorrencia_id,
                })
            historico[sessao.id] = sessao.model_copy(deep=True)
            return sessao

    def listar_historico_estudo(self, estudante_id: str) -> list[RegistroHistoricoEstudo]:
        with self._trava:
            itens = sorted(self._historico.get(estudante_id, {}).values(), key=lambda s: s.id)
            itens.sort(key=lambda s: s.dia, reverse=True)
            return [s.model_copy(deep=True) for s in itens]

    # ---------------------------------------------------------------- Eventos de produto
    def registrar_evento(self, estudante_id: str, nome: str, dados: dict | None = None) -> None:
        with self._trava:
            self._eventos.setdefault(estudante_id, []).append({
                "nome": nome, "dados": json.loads(json.dumps(dados or {})),
                "criado_em": datetime.now(timezone.utc).isoformat()})

    def listar_eventos(self, estudante_id: str, nome: str | None = None) -> list[dict]:
        with self._trava:
            return [json.loads(json.dumps(e)) for e in self._eventos.get(estudante_id, [])
                    if nome is None or e["nome"] == nome]

    # ---------------------------------------------------------------- Snapshots de ContextoEstudante
    def salvar_contexto(self, contexto: ContextoEstudante) -> ContextoEstudante:
        with self._trava:
            self._garantir_perfil(contexto.estudante_id, cronotipo=contexto.cronotipo)
            self.salvar_materiais(contexto.estudante_id, contexto.materiais, substituir=True)
            self.registrar_checkin(RegistroCheckIn(
                estudante_id=contexto.estudante_id, data_referencia=contexto.semana_inicio,
                checkin=contexto.checkin, indice_capacidade=contexto.indice_capacidade,
                humor=contexto.humor, fadiga=contexto.fadiga,
            ))
            self._contextos.setdefault(contexto.estudante_id, {})[contexto.semana_inicio.isoformat()] = (
                contexto.model_dump_json())
            return contexto

    def obter_contexto(self, estudante_id: str, semana_inicio: date) -> ContextoEstudante | None:
        with self._trava:
            bruto = self._contextos.get(estudante_id, {}).get(semana_inicio.isoformat())
            return None if bruto is None else ContextoEstudante.model_validate_json(bruto)

    # ---------------------------------------------------------------- Credencial da agenda (cifrada, como no banco)
    def salvar_credencial_agenda(self, credencial: CredencialAgenda) -> None:
        with self._trava:
            self._garantir_perfil(credencial.estudante_id, agenda_conectada=True)
            contexto_cifra = f"agenda:{credencial.estudante_id}"
            self._credenciais[credencial.estudante_id] = {
                "access_token": cifra.cifrar(credencial.access_token, contexto=contexto_cifra),
                "refresh_token": cifra.cifrar(credencial.refresh_token, contexto=contexto_cifra),
                "escopo": credencial.escopo, "calendar_id": credencial.calendar_id,
                "expira_em": credencial.expira_em,
            }

    def obter_credencial_agenda(self, estudante_id: str) -> CredencialAgenda | None:
        with self._trava:
            linha = self._credenciais.get(estudante_id)
        if linha is None:
            return None
        contexto_cifra = f"agenda:{estudante_id}"
        try:
            access_token = cifra.decifrar(linha["access_token"], contexto=contexto_cifra) or ""
            refresh_token = cifra.decifrar(linha["refresh_token"], contexto=contexto_cifra)
        except (ValueError, cifra.ChaveAusente):
            logger.warning("credencial da agenda não decifra; o estudante precisa reconectar a agenda")
            return None
        return CredencialAgenda(estudante_id=estudante_id, access_token=access_token, refresh_token=refresh_token,
                                escopo=linha["escopo"], calendar_id=linha["calendar_id"],
                                expira_em=linha["expira_em"])

    def remover_credencial_agenda(self, estudante_id: str) -> bool:
        with self._trava:
            return self._credenciais.pop(estudante_id, None) is not None

    # ---------------------------------------------------------------- Planos confirmados
    def salvar_plano_confirmado(self, proposta: PropostaGrade) -> PlanoConfirmado:
        with self._trava:
            self._garantir_perfil(proposta.estudante_id)
            agora = _agora()
            self._planos.setdefault(proposta.estudante_id, {})[proposta.semana_inicio.isoformat()] = (
                proposta.model_dump_json(), agora)
            return PlanoConfirmado(estudante_id=proposta.estudante_id, semana_inicio=proposta.semana_inicio,
                                   proposta=proposta, confirmado_em=agora)

    def _plano(self, estudante_id: str, semana: str, bruto: tuple[str, str]) -> PlanoConfirmado:
        return PlanoConfirmado(estudante_id=estudante_id, semana_inicio=date.fromisoformat(semana),
                               proposta=PropostaGrade.model_validate_json(bruto[0]), confirmado_em=bruto[1])

    def obter_plano_confirmado(self, estudante_id: str, semana_inicio: date | None = None) -> PlanoConfirmado | None:
        with self._trava:
            planos = self._planos.get(estudante_id, {})
            if semana_inicio is not None:
                bruto = planos.get(semana_inicio.isoformat())
                return None if bruto is None else self._plano(estudante_id, semana_inicio.isoformat(), bruto)
            if not planos:
                return None
            semana, bruto = max(planos.items(), key=lambda kv: (kv[1][1], kv[0]))
            return self._plano(estudante_id, semana, bruto)

    def listar_planos_confirmados(self, estudante_id: str) -> list[PlanoConfirmado]:
        with self._trava:
            itens = sorted(self._planos.get(estudante_id, {}).items(), key=lambda kv: (kv[0], kv[1][1]), reverse=True)
            return [self._plano(estudante_id, semana, bruto) for semana, bruto in itens]
