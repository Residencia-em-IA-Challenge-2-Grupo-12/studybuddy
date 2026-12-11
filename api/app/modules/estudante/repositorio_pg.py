"""Repositório do estudante no Postgres (`app.*`, ver `scripts/sql/app/002_estudantes_e_contas.sql`).

O schema é criado pelas migrações (`make migrate`); este módulo só lê e escreve. SQL nativo do Postgres.
"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from typing import Any, Mapping

import psycopg
from psycopg.rows import dict_row

from app.core import cifra, rastreio
from app.core.config import settings
from app.modules.agentes.contratos import CheckIn, ContextoEstudante, Material, PropostaGrade
from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.jornada.travas_pg import definir_titular, travar_conta

from .modelos import (
    CompromissoFixo,
    CredencialAgenda,
    HorariosRefeicoes,
    HorarioSono,
    MetaEstudo,
    PerfilEstudante,
    PlanoConfirmado,
    RegistroCheckIn,
    RegistroHistoricoEstudo,
)
from .repositorio import TABELAS_DO_ESTUDANTE

logger = logging.getLogger("studybuddy.estudante.repositorio")


def _fmt_time(t: time | None) -> str | None:
    return None if t is None else t.strftime("%H:%M")


def _parse_time(valor: str | None) -> time | None:
    return time.fromisoformat(valor) if valor else None


def decodificar_credencial_agenda(row: Mapping[str, Any]) -> CredencialAgenda | None:
    contexto_cifra = f"agenda:{row['estudante_id']}"
    try:
        access_token = cifra.decifrar(row["access_token"], contexto=contexto_cifra) or ""
        refresh_token = cifra.decifrar(row["refresh_token"], contexto=contexto_cifra)
    except (ValueError, cifra.ChaveAusente):
        # Chave trocada, perdida ou não configurada: trata como agenda desconectada
        logger.warning("credencial da agenda não decifra; o estudante precisa reconectar a agenda")
        return None
    return CredencialAgenda(
        estudante_id=row["estudante_id"],
        access_token=access_token,
        refresh_token=refresh_token,
        escopo=row["escopo"],
        calendar_id=row["calendar_id"],
        expira_em=row["expira_em"],
    )


class RepositorioEstudantePg:
    """Implementação Postgres de `RepositorioEstudante`. Abre uma conexão por operação."""

    usa_postgres = True

    def __init__(self, url: str) -> None:
        self.url = url

    def _conectar(self) -> psycopg.Connection:
        return psycopg.connect(self.url, autocommit=False, row_factory=dict_row, connect_timeout=3)

    @contextmanager
    def _leitura(self, estudante_id: str):
        with self._conectar() as conn, conn.transaction():
            definir_titular(conn, estudante_id)
            yield conn

    @contextmanager
    def _escrita(
        self, estudante_id: str, *, entrada_jornada: bool = False, avancar_estado: bool = True,
        exigir_conta: bool = True,
    ):
        with self._conectar() as conn, conn.transaction():
            conta = travar_conta(conn, estudante_id).fetchone()
            if exigir_conta and conta is None and (settings.auth_obrigatoria or rastreio.conta_autenticada.get()):
                raise ContaIndisponivelError("Conta indisponível.")
            definir_titular(conn, estudante_id)
            yield conn
            if conta is not None and avancar_estado:
                conn.execute(
                    """UPDATE app.contas SET versao_estado = versao_estado + 1, revisao = revisao + %s, atualizado_em = %s
                       WHERE estudante_id = %s""",
                    (int(entrada_jornada), datetime.now(timezone.utc).isoformat(), estudante_id),
                )

    def excluir_estudante(self, estudante_id: str) -> int:
        """Apaga todos os dados do estudante em todas as tabelas ([8.3], RNF08). Devolve as linhas apagadas."""
        with self._escrita(estudante_id, avancar_estado=False, exigir_conta=False) as conn:
            return sum(
                int(conn.execute(f"DELETE FROM app.{t} WHERE estudante_id = %s", (estudante_id,)).rowcount or 0)
                for t in TABELAS_DO_ESTUDANTE
            )

    def contar_dados_do_estudante(self, estudante_id: str) -> int:
        with self._leitura(estudante_id) as conn:
            return sum(
                int(conn.execute(f"SELECT count(*) AS total FROM app.{t} WHERE estudante_id = %s",
                                 (estudante_id,)).fetchone()["total"])
                for t in TABELAS_DO_ESTUDANTE
            )

    # ---------------------------------------------------------------- Perfil do Estudante
    def salvar_perfil(self, perfil: PerfilEstudante) -> PerfilEstudante:
        agora = datetime.now(timezone.utc).isoformat()
        with self._escrita(perfil.estudante_id, entrada_jornada=True) as conn:
            conn.execute(
                """
                INSERT INTO app.estudantes (
                    estudante_id, nome, cronotipo, sono_inicio, sono_fim,
                    refeicao_cafe, refeicao_almoco, refeicao_jantar,
                    refeicao_duracao_min, refeicao_incluir_cafe,
                    expediente_inicio, expediente_fim, agenda_conectada, atualizado_em
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(estudante_id) DO UPDATE SET
                    nome = excluded.nome,
                    cronotipo = excluded.cronotipo,
                    sono_inicio = excluded.sono_inicio,
                    sono_fim = excluded.sono_fim,
                    refeicao_cafe = excluded.refeicao_cafe,
                    refeicao_almoco = excluded.refeicao_almoco,
                    refeicao_jantar = excluded.refeicao_jantar,
                    refeicao_duracao_min = excluded.refeicao_duracao_min,
                    refeicao_incluir_cafe = excluded.refeicao_incluir_cafe,
                    expediente_inicio = excluded.expediente_inicio,
                    expediente_fim = excluded.expediente_fim,
                    agenda_conectada = excluded.agenda_conectada,
                    atualizado_em = excluded.atualizado_em
                """,
                (
                    perfil.estudante_id,
                    perfil.nome,
                    perfil.cronotipo,
                    _fmt_time(perfil.sono.inicio),
                    _fmt_time(perfil.sono.fim),
                    _fmt_time(perfil.refeicoes.cafe),
                    _fmt_time(perfil.refeicoes.almoco),
                    _fmt_time(perfil.refeicoes.jantar),
                    perfil.refeicoes.duracao_min,
                    int(perfil.refeicoes.incluir_cafe),
                    _fmt_time(perfil.expediente_inicio),
                    _fmt_time(perfil.expediente_fim),
                    int(perfil.agenda_conectada),
                    agora,
                ),
            )
            return perfil

    def obter_perfil(self, estudante_id: str) -> PerfilEstudante | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute(
                "SELECT * FROM app.estudantes WHERE estudante_id = %s",
                (estudante_id,),
            ).fetchone()
            if row is None:
                return None
            return PerfilEstudante(
                estudante_id=row["estudante_id"],
                nome=row["nome"],
                cronotipo=row["cronotipo"],
                sono=HorarioSono(
                    inicio=_parse_time(row["sono_inicio"]) or time(22, 0),
                    fim=_parse_time(row["sono_fim"]) or time(6, 0),
                ),
                refeicoes=HorariosRefeicoes(
                    cafe=_parse_time(row["refeicao_cafe"]),
                    almoco=_parse_time(row["refeicao_almoco"]) or time(12, 0),
                    jantar=_parse_time(row["refeicao_jantar"]) or time(19, 0),
                    duracao_min=int(row["refeicao_duracao_min"]),
                    incluir_cafe=bool(row["refeicao_incluir_cafe"]),
                ),
                expediente_inicio=_parse_time(row["expediente_inicio"]) or time(7, 0),
                expediente_fim=_parse_time(row["expediente_fim"]) or time(18, 0),
                agenda_conectada=bool(row["agenda_conectada"]),
            )

    # ---------------------------------------------------------------- Materiais Acadêmicos
    def salvar_materiais(
        self,
        estudante_id: str,
        materiais: list[Material],
        *,
        substituir: bool = True,
    ) -> list[Material]:
        """Persiste a lista de materiais do estudante mantendo a ordem de inserção."""
        if self.obter_perfil(estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=estudante_id))

        with self._escrita(estudante_id, entrada_jornada=True) as conn:
            for idx, m in enumerate(materiais):
                conn.execute(
                    """
                    INSERT INTO app.materiais (
                        estudante_id, id, disciplina, titulo, carga,
                        horas_estimadas, dificuldade, prazo, ordem
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT(estudante_id, id) DO UPDATE SET
                        disciplina = excluded.disciplina,
                        titulo = excluded.titulo,
                        carga = excluded.carga,
                        horas_estimadas = excluded.horas_estimadas,
                        dificuldade = excluded.dificuldade,
                        prazo = excluded.prazo,
                        ordem = excluded.ordem
                    """,
                    (
                        estudante_id,
                        m.id,
                        m.disciplina,
                        m.titulo,
                        m.carga,
                        float(m.horas_estimadas),
                        int(m.dificuldade),
                        m.prazo.isoformat() if m.prazo else None,
                        idx,
                    ),
                )
            if substituir:
                conn.execute(
                    "DELETE FROM app.materiais WHERE estudante_id = %s AND NOT (id = ANY(%s))",
                    (estudante_id, [m.id for m in materiais]),
                )
            return list(materiais)

    def listar_materiais(self, estudante_id: str) -> list[Material]:
        with self._leitura(estudante_id) as conn:
            rows = conn.execute(
                "SELECT * FROM app.materiais WHERE estudante_id = %s ORDER BY ordem ASC, id ASC",
                (estudante_id,),
            ).fetchall()
            return [
                Material(
                    id=r["id"],
                    disciplina=r["disciplina"],
                    titulo=r["titulo"],
                    carga=r["carga"],
                    horas_estimadas=float(r["horas_estimadas"]),
                    dificuldade=int(r["dificuldade"]),
                    prazo=date.fromisoformat(r["prazo"]) if r["prazo"] else None,
                )
                for r in rows
            ]

    def remover_material(self, estudante_id: str, material_id: str) -> bool:
        with self._escrita(estudante_id, entrada_jornada=True) as conn:
            cur = conn.execute(
                "DELETE FROM app.materiais WHERE estudante_id = %s AND id = %s",
                (estudante_id, material_id),
            )
            return cur.rowcount > 0

    # ---------------------------------------------------------------- Compromissos Fixos Recorrentes
    def salvar_compromisso(self, compromisso: CompromissoFixo) -> CompromissoFixo:
        if self.obter_perfil(compromisso.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=compromisso.estudante_id))

        with self._escrita(compromisso.estudante_id) as conn:
            row_ord = conn.execute(
                "SELECT COALESCE(MAX(ordem), -1) + 1 AS prox FROM app.compromissos_fixos WHERE estudante_id = %s",
                (compromisso.estudante_id,),
            ).fetchone()
            prox_ordem = int(row_ord["prox"]) if row_ord is not None else 0
            conn.execute(
                """
                INSERT INTO app.compromissos_fixos (
                    estudante_id, id, titulo, dias_semana, inicio, fim, ordem
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(estudante_id, id) DO UPDATE SET
                    titulo = excluded.titulo,
                    dias_semana = excluded.dias_semana,
                    inicio = excluded.inicio,
                    fim = excluded.fim
                """,
                (
                    compromisso.estudante_id,
                    compromisso.id,
                    compromisso.titulo,
                    json.dumps(compromisso.dias_semana),
                    _fmt_time(compromisso.inicio),
                    _fmt_time(compromisso.fim),
                    prox_ordem,
                ),
            )
            return compromisso

    def obter_compromisso(self, estudante_id: str, compromisso_id: str) -> CompromissoFixo | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute(
                "SELECT * FROM app.compromissos_fixos WHERE estudante_id = %s AND id = %s",
                (estudante_id, compromisso_id),
            ).fetchone()
            if row is None:
                return None
            return CompromissoFixo(
                id=row["id"],
                estudante_id=row["estudante_id"],
                titulo=row["titulo"],
                dias_semana=json.loads(row["dias_semana"]),
                inicio=_parse_time(row["inicio"]) or time(8, 0),
                fim=_parse_time(row["fim"]) or time(9, 0),
            )

    def listar_compromissos(self, estudante_id: str) -> list[CompromissoFixo]:
        with self._leitura(estudante_id) as conn:
            rows = conn.execute(
                "SELECT * FROM app.compromissos_fixos WHERE estudante_id = %s ORDER BY ordem ASC, id ASC",
                (estudante_id,),
            ).fetchall()
            return [
                CompromissoFixo(
                    id=r["id"],
                    estudante_id=r["estudante_id"],
                    titulo=r["titulo"],
                    dias_semana=json.loads(r["dias_semana"]),
                    inicio=_parse_time(r["inicio"]) or time(8, 0),
                    fim=_parse_time(r["fim"]) or time(9, 0),
                )
                for r in rows
            ]

    def remover_compromisso(self, estudante_id: str, compromisso_id: str) -> bool:
        with self._escrita(estudante_id) as conn:
            cur = conn.execute(
                "DELETE FROM app.compromissos_fixos WHERE estudante_id = %s AND id = %s",
                (estudante_id, compromisso_id),
            )
            return cur.rowcount > 0

    # ---------------------------------------------------------------- Metas de Estudo
    def salvar_meta(self, meta: MetaEstudo) -> MetaEstudo:
        if self.obter_perfil(meta.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=meta.estudante_id))

        with self._escrita(meta.estudante_id) as conn:
            conn.execute(
                """
                INSERT INTO app.metas_estudo (
                    estudante_id, id, titulo, horas_semanais_meta,
                    prazo_final, prioridade, concluida
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(estudante_id, id) DO UPDATE SET
                    titulo = excluded.titulo,
                    horas_semanais_meta = excluded.horas_semanais_meta,
                    prazo_final = excluded.prazo_final,
                    prioridade = excluded.prioridade,
                    concluida = excluded.concluida
                """,
                (
                    meta.estudante_id,
                    meta.id,
                    meta.titulo,
                    float(meta.horas_semanais_meta),
                    meta.prazo_final.isoformat() if meta.prazo_final else None,
                    int(meta.prioridade),
                    int(meta.concluida),
                ),
            )
            return meta

    def listar_metas(self, estudante_id: str) -> list[MetaEstudo]:
        with self._leitura(estudante_id) as conn:
            rows = conn.execute(
                "SELECT * FROM app.metas_estudo WHERE estudante_id = %s ORDER BY prioridade DESC, id ASC",
                (estudante_id,),
            ).fetchall()
            return [
                MetaEstudo(
                    id=r["id"],
                    estudante_id=r["estudante_id"],
                    titulo=r["titulo"],
                    horas_semanais_meta=float(r["horas_semanais_meta"]),
                    prazo_final=date.fromisoformat(r["prazo_final"]) if r["prazo_final"] else None,
                    prioridade=int(r["prioridade"]),
                    concluida=bool(r["concluida"]),
                )
                for r in rows
            ]

    def remover_meta(self, estudante_id: str, meta_id: str) -> bool:
        with self._escrita(estudante_id) as conn:
            cur = conn.execute(
                "DELETE FROM app.metas_estudo WHERE estudante_id = %s AND id = %s",
                (estudante_id, meta_id),
            )
            return cur.rowcount > 0

    # ---------------------------------------------------------------- Check-ins e Histórico
    def registrar_checkin(self, registro: RegistroCheckIn) -> RegistroCheckIn:
        if self.obter_perfil(registro.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=registro.estudante_id))

        agora = datetime.now(timezone.utc).isoformat()
        with self._escrita(registro.estudante_id) as conn:
            conn.execute(
                """
                INSERT INTO app.checkins (
                    estudante_id, data_referencia, energia, horas_sono, estresse,
                    indice_capacidade, humor, qualidade_sono, fadiga, criado_em
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    registro.estudante_id,
                    registro.data_referencia.isoformat(),
                    int(registro.checkin.energia),
                    float(registro.checkin.horas_sono),
                    int(registro.checkin.estresse),
                    float(registro.indice_capacidade),
                    registro.humor,
                    registro.qualidade_sono,
                    registro.fadiga,
                    agora,
                ),
            )
            return registro

    def obter_ultimo_checkin(self, estudante_id: str) -> RegistroCheckIn | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute(
                """
                SELECT * FROM app.checkins
                WHERE estudante_id = %s
                ORDER BY data_referencia DESC, id DESC
                LIMIT 1
                """,
                (estudante_id,),
            ).fetchone()
            if row is None:
                return None
            return RegistroCheckIn(
                estudante_id=row["estudante_id"],
                data_referencia=date.fromisoformat(row["data_referencia"]),
                checkin=CheckIn(
                    energia=int(row["energia"]),
                    horas_sono=float(row["horas_sono"]),
                    estresse=int(row["estresse"]),
                ),
                indice_capacidade=float(row["indice_capacidade"]),
                humor=row["humor"],
                qualidade_sono=row["qualidade_sono"],
                fadiga=row["fadiga"],
            )

    def listar_checkins(self, estudante_id: str, limite: int | None = 30) -> list[RegistroCheckIn]:
        with self._leitura(estudante_id) as conn:
            consulta = """
                SELECT * FROM app.checkins
                WHERE estudante_id = %s
                ORDER BY data_referencia DESC, id DESC
            """
            parametros = (estudante_id,)
            if limite is not None:
                consulta += " LIMIT %s"
                parametros = (estudante_id, limite)
            rows = conn.execute(consulta, parametros).fetchall()
            return [
                RegistroCheckIn(
                    estudante_id=r["estudante_id"],
                    data_referencia=date.fromisoformat(r["data_referencia"]),
                    checkin=CheckIn(
                        energia=int(r["energia"]),
                        horas_sono=float(r["horas_sono"]),
                        estresse=int(r["estresse"]),
                    ),
                    indice_capacidade=float(r["indice_capacidade"]),
                    humor=r["humor"],
                    qualidade_sono=r["qualidade_sono"],
                    fadiga=r["fadiga"],
                )
                for r in rows
            ]

    def registrar_sessao_estudo(self, sessao: RegistroHistoricoEstudo) -> RegistroHistoricoEstudo:
        if self.obter_perfil(sessao.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=sessao.estudante_id))

        with self._escrita(sessao.estudante_id) as conn:
            gravada = conn.execute(
                """
                INSERT INTO app.historico_estudo (
                    estudante_id, id, material_id, dia, minutos_estudados, tecnica, concluido, planejado_min, bloco_ocorrencia_id
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(estudante_id, id) DO UPDATE SET
                    material_id = excluded.material_id,
                    dia = excluded.dia,
                    minutos_estudados = excluded.minutos_estudados,
                    tecnica = excluded.tecnica,
                    concluido = excluded.concluido
                RETURNING *
                """,
                (
                    sessao.estudante_id,
                    sessao.id,
                    sessao.material_id,
                    sessao.dia.isoformat(),
                    int(sessao.minutos_estudados),
                    sessao.tecnica,
                    int(sessao.concluido),
                    sessao.planejado_min,
                    sessao.bloco_ocorrencia_id,
                ),
            ).fetchone()
            return self._sessao_do_banco(gravada)

    def listar_historico_estudo(self, estudante_id: str) -> list[RegistroHistoricoEstudo]:
        with self._leitura(estudante_id) as conn:
            rows = conn.execute(
                "SELECT * FROM app.historico_estudo WHERE estudante_id = %s ORDER BY dia DESC, id ASC",
                (estudante_id,),
            ).fetchall()
            return [self._sessao_do_banco(row) for row in rows]

    @staticmethod
    def _sessao_do_banco(row) -> RegistroHistoricoEstudo:
        return RegistroHistoricoEstudo(
            id=row["id"], estudante_id=row["estudante_id"], material_id=row["material_id"],
            dia=date.fromisoformat(row["dia"]), minutos_estudados=row["minutos_estudados"],
            tecnica=row["tecnica"], concluido=bool(row["concluido"]), planejado_min=row["planejado_min"],
            bloco_ocorrencia_id=row["bloco_ocorrencia_id"],
        )

    # ---------------------------------------------------------------- Eventos de produto ([11.4])
    def registrar_evento(self, estudante_id: str, nome: str, dados: dict | None = None) -> None:
        with self._escrita(estudante_id, avancar_estado=False) as conn:
            conn.execute(
                "INSERT INTO app.eventos_produto (estudante_id, nome, dados, criado_em) VALUES (%s, %s, %s::jsonb, %s)",
                (estudante_id, nome, json.dumps(dados or {}), datetime.now(timezone.utc).isoformat()),
            )

    def listar_eventos(self, estudante_id: str, nome: str | None = None) -> list[dict]:
        with self._leitura(estudante_id) as conn:
            rows = conn.execute(
                "SELECT nome, dados, criado_em FROM app.eventos_produto "
                "WHERE estudante_id = %s AND (%s::text IS NULL OR nome = %s) ORDER BY id",
                (estudante_id, nome, nome),
            ).fetchall()
            return [{"nome": r["nome"], "dados": r["dados"] or {}, "criado_em": r["criado_em"]} for r in rows]

    # ---------------------------------------------------------------- Snapshots de ContextoEstudante
    def salvar_contexto(self, contexto: ContextoEstudante) -> ContextoEstudante:
        """Salva um ContextoEstudante completo e sincroniza materiais e check-in no banco."""
        if self.obter_perfil(contexto.estudante_id) is None:
            self.salvar_perfil(
                PerfilEstudante(
                    estudante_id=contexto.estudante_id,
                    cronotipo=contexto.cronotipo,
                )
            )
        self.salvar_materiais(contexto.estudante_id, contexto.materiais, substituir=True)
        self.registrar_checkin(
            RegistroCheckIn(
                estudante_id=contexto.estudante_id,
                data_referencia=contexto.semana_inicio,
                checkin=contexto.checkin,
                indice_capacidade=contexto.indice_capacidade,
                humor=contexto.humor,
                fadiga=contexto.fadiga,
            )
        )

        agora = datetime.now(timezone.utc).isoformat()
        with self._escrita(contexto.estudante_id) as conn:
            conn.execute(
                """
                INSERT INTO app.contextos_snapshot (
                    estudante_id, semana_inicio, contexto_json, atualizado_em
                ) VALUES (%s, %s, %s, %s)
                ON CONFLICT(estudante_id, semana_inicio) DO UPDATE SET
                    contexto_json = excluded.contexto_json,
                    atualizado_em = excluded.atualizado_em
                """,
                (
                    contexto.estudante_id,
                    contexto.semana_inicio.isoformat(),
                    contexto.model_dump_json(),
                    agora,
                ),
            )
            return contexto

    def obter_contexto(self, estudante_id: str, semana_inicio: date) -> ContextoEstudante | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute(
                """
                SELECT contexto_json FROM app.contextos_snapshot
                WHERE estudante_id = %s AND semana_inicio = %s
                """,
                (estudante_id, semana_inicio.isoformat()),
            ).fetchone()
            if row is None:
                return None
            return ContextoEstudante.model_validate_json(row["contexto_json"])

    # ---------------------------------------------------------------- Credenciais OAuth Agenda (somente leitura)
    def salvar_credencial_agenda(self, credencial: CredencialAgenda) -> None:
        """Persiste credencial OAuth `calendar.readonly` apenas no banco local (nunca em log/prompt)."""
        if self.obter_perfil(credencial.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=credencial.estudante_id, agenda_conectada=True))

        agora = datetime.now(timezone.utc).isoformat()
        contexto_cifra = f"agenda:{credencial.estudante_id}"
        access_cifrado = cifra.cifrar(credencial.access_token, contexto=contexto_cifra)
        refresh_cifrado = cifra.cifrar(credencial.refresh_token, contexto=contexto_cifra)
        with self._escrita(credencial.estudante_id, entrada_jornada=True) as conn:
            conn.execute(
                """
                INSERT INTO app.credenciais_agenda (
                    estudante_id, access_token, refresh_token, escopo,
                    calendar_id, expira_em, atualizado_em
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT(estudante_id) DO UPDATE SET
                    access_token = excluded.access_token,
                    refresh_token = excluded.refresh_token,
                    escopo = excluded.escopo,
                    calendar_id = excluded.calendar_id,
                    expira_em = excluded.expira_em,
                    atualizado_em = excluded.atualizado_em
                """,
                (
                    credencial.estudante_id,
                    access_cifrado,
                    refresh_cifrado,
                    credencial.escopo,
                    credencial.calendar_id,
                    credencial.expira_em,
                    agora,
                ),
            )

    def obter_credencial_agenda(self, estudante_id: str) -> CredencialAgenda | None:
        with self._leitura(estudante_id) as conn:
            row = conn.execute(
                "SELECT * FROM app.credenciais_agenda WHERE estudante_id = %s",
                (estudante_id,),
            ).fetchone()
            if row is None:
                return None
            return decodificar_credencial_agenda(row)

    def remover_credencial_agenda(self, estudante_id: str) -> bool:
        with self._escrita(estudante_id, entrada_jornada=True) as conn:
            cur = conn.execute(
                "DELETE FROM app.credenciais_agenda WHERE estudante_id = %s",
                (estudante_id,),
            )
            return cur.rowcount > 0

    # ---------------------------------------------------------------- Planos Confirmados (apenas no produto)
    def salvar_plano_confirmado(self, proposta: PropostaGrade) -> PlanoConfirmado:
        """Persiste o plano confirmado exclusivamente no banco do produto (ADR-0007)."""
        if self.obter_perfil(proposta.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=proposta.estudante_id))

        agora = datetime.now(timezone.utc).isoformat()
        with self._escrita(proposta.estudante_id) as conn:
            conn.execute(
                """
                INSERT INTO app.planos_confirmados (
                    estudante_id, semana_inicio, proposta_json, confirmado_em
                ) VALUES (%s, %s, %s, %s)
                ON CONFLICT(estudante_id, semana_inicio) DO UPDATE SET
                    proposta_json = excluded.proposta_json,
                    confirmado_em = excluded.confirmado_em
                """,
                (
                    proposta.estudante_id,
                    proposta.semana_inicio.isoformat(),
                    proposta.model_dump_json(),
                    agora,
                ),
            )
            return PlanoConfirmado(
                estudante_id=proposta.estudante_id,
                semana_inicio=proposta.semana_inicio,
                proposta=proposta,
                confirmado_em=agora,
            )

    def obter_plano_confirmado(
        self,
        estudante_id: str,
        semana_inicio: date | None = None,
    ) -> PlanoConfirmado | None:
        with self._leitura(estudante_id) as conn:
            if semana_inicio is not None:
                row = conn.execute(
                    """
                    SELECT * FROM app.planos_confirmados
                    WHERE estudante_id = %s AND semana_inicio = %s
                    """,
                    (estudante_id, semana_inicio.isoformat()),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM app.planos_confirmados
                    WHERE estudante_id = %s
                    ORDER BY confirmado_em DESC, semana_inicio DESC
                    LIMIT 1
                    """,
                    (estudante_id,),
                ).fetchone()
            if row is None:
                return None
            return PlanoConfirmado(
                estudante_id=row["estudante_id"],
                semana_inicio=date.fromisoformat(row["semana_inicio"]),
                proposta=PropostaGrade.model_validate_json(row["proposta_json"]),
                confirmado_em=row["confirmado_em"],
            )

    def listar_planos_confirmados(self, estudante_id: str) -> list[PlanoConfirmado]:
        with self._leitura(estudante_id) as conn:
            rows = conn.execute(
                """
                SELECT * FROM app.planos_confirmados
                WHERE estudante_id = %s
                ORDER BY semana_inicio DESC, confirmado_em DESC
                """,
                (estudante_id,),
            ).fetchall()
            return [
                PlanoConfirmado(
                    estudante_id=r["estudante_id"],
                    semana_inicio=date.fromisoformat(r["semana_inicio"]),
                    proposta=PropostaGrade.model_validate_json(r["proposta_json"]),
                    confirmado_em=r["confirmado_em"],
                )
                for r in rows
            ]
