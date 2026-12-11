"""Sessão e memória da conversa do Maestro ([1.1]).

Guarda, por sessão: as mensagens, a última intenção, a última `PropostaGrade` aprovada e quantas voltas o loop
Analysis <-> Validation deu. Os agentes não acessam SQL: recebem e devolvem objetos, e só este módulo grava.
Perfil, check-ins e materiais são do repositório do estudante (épico 2).
"""

from __future__ import annotations

import itertools
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from app.modules.agentes.contratos import DiretivaMaestro, PropostaGrade
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg

MAX_MENSAGENS = 100  # o que volta para a tela; o banco guarda a conversa inteira


class Mensagem(BaseModel):
    papel: Literal["estudante", "maestro"]
    texto: str
    dados: dict | None = None  # a resposta completa do assistente, para a tela remontar o cartão
    criado_em: datetime


class Sessao(BaseModel):
    sessao_id: str
    ultima_intencao: str | None = None
    ultima_rota: str | None = None
    ultima_proposta: PropostaGrade | None = None
    iteracoes: int = 0
    mensagens: list[Mensagem] = Field(default_factory=list)
    atualizado_em: datetime


class RepositorioSessao(Protocol):
    def criar(self, estudante_id: str) -> Sessao: ...
    def obter(self, estudante_id: str, sessao_id: str) -> Sessao | None: ...
    def mais_recente(self, estudante_id: str) -> Sessao | None: ...
    def registrar_turno(self, estudante_id: str, sessao_id: str, pergunta: str, resposta: str,
                        dados: dict | None, diretiva: DiretivaMaestro | None) -> None: ...
    def registrar_plano(self, estudante_id: str, sessao_id: str, diretiva: DiretivaMaestro,
                        proposta: PropostaGrade | None, iteracoes: int) -> None: ...


def novo_id() -> str:
    return uuid.uuid4().hex


def _agora() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- Memória
class RepositorioSessaoMemoria:
    """Para testes e desenvolvimento sem banco. Os dados saem junto com os do estudante na exclusão LGPD."""

    def __init__(self, estudantes: RepositorioEstudanteMemoria) -> None:
        self._trava = threading.RLock()
        self._sessoes: dict[str, dict[str, Sessao]] = {}
        self._ordem: dict[tuple[str, str], int] = {}
        self._relogio = itertools.count(1)
        estudantes.anexar(self._sessoes)

    def _tocar(self, estudante_id: str, sessao: Sessao) -> None:
        sessao.atualizado_em = _agora()
        self._ordem[(estudante_id, sessao.sessao_id)] = next(self._relogio)

    def criar(self, estudante_id: str) -> Sessao:
        with self._trava:
            sessao = Sessao(sessao_id=novo_id(), atualizado_em=_agora())
            self._sessoes.setdefault(estudante_id, {})[sessao.sessao_id] = sessao
            self._tocar(estudante_id, sessao)
            return sessao.model_copy(deep=True)

    def obter(self, estudante_id: str, sessao_id: str) -> Sessao | None:
        with self._trava:
            sessao = self._sessoes.get(estudante_id, {}).get(sessao_id)
            if sessao is None:
                return None
            copia = sessao.model_copy(deep=True)
            copia.mensagens = copia.mensagens[-MAX_MENSAGENS:]
            return copia

    def mais_recente(self, estudante_id: str) -> Sessao | None:
        with self._trava:
            ids = list(self._sessoes.get(estudante_id, {}))
            return self.obter(estudante_id, max(ids, key=lambda i: self._ordem[(estudante_id, i)])) if ids else None

    def registrar_turno(self, estudante_id, sessao_id, pergunta, resposta, dados, diretiva) -> None:
        with self._trava:
            sessao = self._sessoes[estudante_id][sessao_id]
            sessao.mensagens += [Mensagem(papel="estudante", texto=pergunta, criado_em=_agora()),
                                 Mensagem(papel="maestro", texto=resposta, dados=dados, criado_em=_agora())]
            if diretiva is not None:
                sessao.ultima_intencao, sessao.ultima_rota = diretiva.intencao, diretiva.rota
            self._tocar(estudante_id, sessao)

    def registrar_plano(self, estudante_id, sessao_id, diretiva, proposta, iteracoes) -> None:
        with self._trava:
            sessao = self._sessoes[estudante_id][sessao_id]
            sessao.ultima_intencao, sessao.ultima_rota = diretiva.intencao, diretiva.rota
            sessao.iteracoes = iteracoes
            if proposta is not None:
                sessao.ultima_proposta = proposta.model_copy(deep=True)
            self._tocar(estudante_id, sessao)


# ---------------------------------------------------------------- Postgres
class RepositorioSessaoPg:
    """`app.maestro_sessoes` e `app.maestro_mensagens` (`scripts/sql/app/006_maestro.sql`), sob o RLS do titular."""

    def __init__(self, estudantes: RepositorioEstudantePg) -> None:
        self._leitura = estudantes._leitura
        self._gravacao = estudantes._escrita

    def _escrita(self, estudante_id: str):
        # A conversa não muda a entrada do planejamento: a revisão da Jornada fica como está
        return self._gravacao(estudante_id, avancar_estado=False)

    @staticmethod
    def _montar(conn, estudante_id: str, row) -> Sessao:
        mensagens = conn.execute(
            """SELECT papel, texto, dados, criado_em FROM app.maestro_mensagens
               WHERE estudante_id = %s AND sessao_id = %s ORDER BY id DESC LIMIT %s""",
            (estudante_id, row["sessao_id"], MAX_MENSAGENS),
        ).fetchall()
        return Sessao(
            sessao_id=row["sessao_id"], ultima_intencao=row["ultima_intencao"], ultima_rota=row["ultima_rota"],
            ultima_proposta=row["proposta_json"], iteracoes=row["iteracoes"], atualizado_em=row["atualizado_em"],
            mensagens=[Mensagem(**m) for m in reversed(mensagens)],
        )

    def criar(self, estudante_id: str) -> Sessao:
        with self._escrita(estudante_id) as conn:
            row = conn.execute(
                "INSERT INTO app.maestro_sessoes (estudante_id, sessao_id) VALUES (%s, %s) RETURNING *",
                (estudante_id, novo_id()),
            ).fetchone()
            return self._montar(conn, estudante_id, row)

    def obter(self, estudante_id: str, sessao_id: str) -> Sessao | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute("SELECT * FROM app.maestro_sessoes WHERE estudante_id = %s AND sessao_id = %s",
                               (estudante_id, sessao_id)).fetchone()
            return self._montar(conn, estudante_id, row) if row else None

    def mais_recente(self, estudante_id: str) -> Sessao | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute(
                """SELECT * FROM app.maestro_sessoes WHERE estudante_id = %s
                   ORDER BY atualizado_em DESC, sessao_id LIMIT 1""", (estudante_id,)).fetchone()
            return self._montar(conn, estudante_id, row) if row else None

    def registrar_turno(self, estudante_id, sessao_id, pergunta, resposta, dados, diretiva) -> None:
        with self._escrita(estudante_id) as conn:
            for papel, texto, extra in (("estudante", pergunta, None), ("maestro", resposta, dados)):
                conn.execute(
                    """INSERT INTO app.maestro_mensagens (estudante_id, sessao_id, papel, texto, dados)
                       VALUES (%s, %s, %s, %s, %s::jsonb)""",
                    (estudante_id, sessao_id, papel, texto, json.dumps(extra) if extra is not None else None),
                )
            conn.execute(
                """UPDATE app.maestro_sessoes SET ultima_intencao = COALESCE(%s, ultima_intencao),
                          ultima_rota = COALESCE(%s, ultima_rota), atualizado_em = clock_timestamp()
                   WHERE estudante_id = %s AND sessao_id = %s""",
                (diretiva.intencao if diretiva else None, diretiva.rota if diretiva else None, estudante_id, sessao_id),
            )

    def registrar_plano(self, estudante_id, sessao_id, diretiva, proposta, iteracoes) -> None:
        with self._escrita(estudante_id) as conn:
            conn.execute(
                """UPDATE app.maestro_sessoes SET ultima_intencao = %s, ultima_rota = %s, iteracoes = %s,
                          proposta_json = COALESCE(%s::jsonb, proposta_json), atualizado_em = clock_timestamp()
                   WHERE estudante_id = %s AND sessao_id = %s""",
                (diretiva.intencao, diretiva.rota, iteracoes,
                 proposta.model_dump_json() if proposta is not None else None, estudante_id, sessao_id),
            )


def criar_repositorio_sessao(estudantes) -> RepositorioSessao:
    return RepositorioSessaoPg(estudantes) if estudantes.usa_postgres else RepositorioSessaoMemoria(estudantes)
