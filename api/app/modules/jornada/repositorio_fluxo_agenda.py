"""Armazenamento de prévias e respostas idempotentes, com isolamento por titular."""

from __future__ import annotations

import json
from contextlib import contextmanager

from psycopg.types.json import Jsonb

from app.modules.jornada.repositorio_pg import RepositorioJornadaPostgres


class RepositorioFluxoAgenda:
    def __init__(self, jornada, estudante_id: str):
        self.jornada = jornada
        self.estudante_id = estudante_id
        self.pg = isinstance(jornada, RepositorioJornadaPostgres)
        self.tabela = "app.fluxo_agenda_registros" if self.pg else "fluxo_agenda_registros"
        self.param = "%s" if self.pg else "?"

    @contextmanager
    def _conexao(self, *, escrita: bool):
        if self.pg and escrita:
            with self.jornada.escrita(self.estudante_id, exigir_lgpd=True) as (conn, _):
                yield conn
        elif self.pg:
            with self.jornada.leitura(self.estudante_id) as conn:
                yield conn
        else:
            conexao = self.jornada._transacao if escrita else self.jornada._conexao
            with conexao() as conn:
                if escrita:
                    self.jornada._exigir_conta(conn, self.estudante_id, exigir_lgpd=True)
                yield conn

    def obter(self, tipo: str, chave: str) -> dict | None:
        p = self.param
        with self._conexao(escrita=False) as conn:
            row = conn.execute(
                f"SELECT dados FROM {self.tabela} WHERE estudante_id = {p} AND tipo = {p} AND chave = {p}",
                (self.estudante_id, tipo, chave),
            ).fetchone()
        if row is None:
            return None
        return row["dados"] if self.pg else json.loads(row["dados"])

    def salvar(self, tipo: str, chave: str, dados: dict, *, substituir: bool = False) -> bool:
        p = self.param
        acao = "DO UPDATE SET dados = excluded.dados" if substituir else "DO NOTHING"
        with self._conexao(escrita=True) as conn:
            return conn.execute(
                f"""INSERT INTO {self.tabela} (estudante_id, tipo, chave, dados)
                    VALUES ({p}, {p}, {p}, {p})
                    ON CONFLICT (estudante_id, tipo, chave) {acao}""",
                (self.estudante_id, tipo, chave, Jsonb(dados) if self.pg else json.dumps(dados)),
            ).rowcount == 1

    def remover_reserva(self, chave: str) -> None:
        p = self.param
        with self._conexao(escrita=True) as conn:
            conn.execute(
                f"DELETE FROM {self.tabela} WHERE estudante_id = {p} AND tipo = 'confirmacao' AND chave = {p}",
                (self.estudante_id, chave),
            )
