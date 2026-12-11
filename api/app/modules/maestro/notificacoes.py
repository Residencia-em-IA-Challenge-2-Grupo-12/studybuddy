"""Notificações pendentes que a web consulta ([1.4]). Uma por estudante, tipo e dia."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Literal, Protocol

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg

from .sessao import novo_id

FUSO_PADRAO = "America/Sao_Paulo"


class Notificacao(BaseModel):
    id: str
    tipo: Literal["checkin_matinal"]
    data_referencia: date
    intencao: str
    mensagem: str
    criada_em: datetime


@dataclass(frozen=True)
class Alvo:
    """Quem o agendador acompanha: o horário de acordar do perfil, no fuso do estudante."""

    estudante_id: str
    acordar: time
    fuso: str = FUSO_PADRAO


class RepositorioNotificacoes(Protocol):
    def alvos(self) -> list[Alvo]: ...
    def tem_checkin(self, estudante_id: str, dia: date) -> bool: ...
    def criar(self, estudante_id: str, dia: date, intencao: str, mensagem: str) -> bool: ...
    def pendentes(self, estudante_id: str, dia: date) -> list[Notificacao]: ...
    def marcar_lida(self, estudante_id: str, notificacao_id: str) -> bool: ...
    def fuso(self, estudante_id: str) -> str: ...


class RepositorioNotificacoesMemoria:
    def __init__(self, estudantes: RepositorioEstudanteMemoria, fusos: dict[str, str] | None = None) -> None:
        self._estudantes = estudantes
        self._fusos = fusos or {}
        self._trava = threading.RLock()
        self._itens: dict[str, dict[str, Notificacao]] = {}
        self._lidas: set[str] = set()
        estudantes.anexar(self._itens)

    def fuso(self, estudante_id: str) -> str:
        return self._fusos.get(estudante_id, FUSO_PADRAO)

    def alvos(self) -> list[Alvo]:
        return [Alvo(p.estudante_id, p.sono.fim, self.fuso(p.estudante_id)) for p in self._estudantes.listar_perfis()]

    def tem_checkin(self, estudante_id: str, dia: date) -> bool:
        return any(c.data_referencia == dia for c in self._estudantes.listar_checkins(estudante_id))

    def criar(self, estudante_id: str, dia: date, intencao: str, mensagem: str) -> bool:
        with self._trava:
            itens = self._itens.setdefault(estudante_id, {})
            if any(n.data_referencia == dia for n in itens.values()):
                return False
            nova = Notificacao(id=novo_id(), tipo="checkin_matinal", data_referencia=dia, intencao=intencao,
                               mensagem=mensagem, criada_em=datetime.now(timezone.utc))
            itens[nova.id] = nova
            return True

    def pendentes(self, estudante_id: str, dia: date) -> list[Notificacao]:
        if self.tem_checkin(estudante_id, dia):
            return []
        return [n for n in self._itens.get(estudante_id, {}).values()
                if n.data_referencia == dia and n.id not in self._lidas]

    def marcar_lida(self, estudante_id: str, notificacao_id: str) -> bool:
        if notificacao_id not in self._itens.get(estudante_id, {}):
            return False
        self._lidas.add(notificacao_id)
        return True


class RepositorioNotificacoesPg:
    """`app.notificacoes`. A lista de contas não tem RLS; perfil, check-in e notificação são lidos como o titular."""

    def __init__(self, estudantes: RepositorioEstudantePg) -> None:
        self._url = estudantes.url
        self._leitura = estudantes._leitura
        self._escrita = estudantes._escrita

    def alvos(self) -> list[Alvo]:
        with psycopg.connect(self._url, row_factory=dict_row, connect_timeout=3) as conn:
            ids = [r["estudante_id"] for r in conn.execute(
                """SELECT estudante_id FROM app.contas
                   WHERE deletando_em IS NULL AND consentimento_revogado_em IS NULL
                   ORDER BY estudante_id""").fetchall()]
            alvos = []
            for estudante_id in ids:
                # O titular vale até o próximo set_config; a linha só aparece para o dono (RLS)
                conn.execute("SELECT set_config('app.estudante_id', %s, true)", (estudante_id,))
                row = conn.execute("SELECT sono_fim, fuso_horario FROM app.estudantes WHERE estudante_id = %s",
                                   (estudante_id,)).fetchone()
                if row:
                    alvos.append(Alvo(estudante_id, time.fromisoformat(row["sono_fim"]), row["fuso_horario"]))
            return alvos

    def fuso(self, estudante_id: str) -> str:
        with self._leitura(estudante_id) as conn:
            row = conn.execute("SELECT fuso_horario FROM app.estudantes WHERE estudante_id = %s",
                               (estudante_id,)).fetchone()
            return row["fuso_horario"] if row else FUSO_PADRAO

    @staticmethod
    def _fez_checkin(conn, estudante_id: str, dia: date) -> bool:
        return conn.execute("SELECT 1 FROM app.checkins WHERE estudante_id = %s AND data_referencia = %s LIMIT 1",
                            (estudante_id, dia.isoformat())).fetchone() is not None

    def tem_checkin(self, estudante_id: str, dia: date) -> bool:
        with self._leitura(estudante_id) as conn:
            return self._fez_checkin(conn, estudante_id, dia)

    def criar(self, estudante_id: str, dia: date, intencao: str, mensagem: str) -> bool:
        with self._escrita(estudante_id, avancar_estado=False) as conn:
            return conn.execute(
                """INSERT INTO app.notificacoes (estudante_id, notificacao_id, tipo, data_referencia, intencao, mensagem)
                   VALUES (%s, %s, 'checkin_matinal', %s, %s, %s)
                   ON CONFLICT (estudante_id, tipo, data_referencia) DO NOTHING""",
                (estudante_id, novo_id(), dia, intencao, mensagem),
            ).rowcount == 1

    def pendentes(self, estudante_id: str, dia: date) -> list[Notificacao]:
        with self._leitura(estudante_id) as conn:
            if self._fez_checkin(conn, estudante_id, dia):
                return []
            rows = conn.execute(
                """SELECT notificacao_id AS id, tipo, data_referencia, intencao, mensagem, criada_em
                   FROM app.notificacoes
                   WHERE estudante_id = %s AND data_referencia = %s AND lida_em IS NULL ORDER BY criada_em""",
                (estudante_id, dia)).fetchall()
            return [Notificacao(**r) for r in rows]

    def marcar_lida(self, estudante_id: str, notificacao_id: str) -> bool:
        with self._escrita(estudante_id, avancar_estado=False) as conn:
            return conn.execute(
                """UPDATE app.notificacoes SET lida_em = COALESCE(lida_em, now())
                   WHERE estudante_id = %s AND notificacao_id = %s""", (estudante_id, notificacao_id)).rowcount == 1


def criar_repositorio_notificacoes(estudantes) -> RepositorioNotificacoes:
    return (RepositorioNotificacoesPg(estudantes) if estudantes.usa_postgres
            else RepositorioNotificacoesMemoria(estudantes))
