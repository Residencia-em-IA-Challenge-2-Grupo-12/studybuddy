"""Camada de persistência do Banco do Estudante ([2.1] Issue #40).

Armazena e consulta dados acadêmicos, perfil circadiano base (cronotipo, horários habituais de
sono e refeições), acervo de materiais/disciplinas com prazos e histórico de check-ins diários.

Persiste no Postgres (schema `app`, [18.4]) com validação estrita via contratos Pydantic (`Contrato` com
`extra="forbid"`). O modo SQLite (arquivo temporário ou `:memory:`) existe só para os testes unitários
rodarem sem banco.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from app.core import cifra
from app.core.config import API_DIR, settings
from app.modules.agentes.contratos import (
    CheckIn,
    ContextoEstudante,
    Contrato,
    Cronotipo,
    Janela,
    Material,
    PropostaGrade,
)
from app.modules.agentes.research.agenda import (
    GOOGLE_CALENDAR_SCOPE_READONLY,
    validar_escopo_somente_leitura,
)

DEFAULT_DB_PATH = API_DIR / "data" / "estudantes.db"

logger = logging.getLogger("studybuddy.research.banco")

# URLs do Postgres cujo esquema já foi garantido neste processo: o DDL roda uma vez, não a cada request
_ESQUEMA_PRONTO: set[str] = set()


class HorarioSono(Contrato):
    """Horário habitual de sono diário informado no onboarding (pode cruzar a meia-noite)."""

    inicio: time = time(22, 0)
    fim: time = time(6, 0)


class HorariosRefeicoes(Contrato):
    """Horários habituais de início das refeições (cada refeição padrão dura 60 min)."""

    cafe: time | None = time(7, 0)
    almoco: time = time(12, 0)
    jantar: time = time(19, 0)
    duracao_min: int = Field(default=60, ge=15, le=180)
    incluir_cafe: bool = False


class PerfilEstudante(Contrato):
    """Dados cadastrais e perfil circadiano base do estudante."""

    estudante_id: str = Field(min_length=1)
    nome: str = "Estudante"
    cronotipo: Cronotipo = "matutino"
    sono: HorarioSono = Field(default_factory=HorarioSono)
    refeicoes: HorariosRefeicoes = Field(default_factory=HorariosRefeicoes)
    expediente_inicio: time = time(7, 0)
    expediente_fim: time = time(18, 0)
    agenda_conectada: bool = False


class MetaEstudo(Contrato):
    """Meta acadêmica ou edital vinculado ao estudante."""

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    titulo: str = Field(min_length=1)
    horas_semanais_meta: float = Field(gt=0, le=80)
    prazo_final: date | None = None
    prioridade: int = Field(default=3, ge=1, le=5)
    concluida: bool = False


class RegistroCheckIn(Contrato):
    """Registro histórico de um check-in diário do estudante."""

    estudante_id: str = Field(min_length=1)
    data_referencia: date
    checkin: CheckIn
    indice_capacidade: float = Field(ge=0.0, le=1.0)
    humor: int | None = Field(default=None, ge=1, le=5)
    qualidade_sono: int | None = Field(default=None, ge=1, le=5)
    fadiga: int | None = Field(default=None, ge=1, le=5)


class RegistroHistoricoEstudo(Contrato):
    """Registro de sessão/bloco de estudo concluído pelo estudante."""

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    dia: date
    minutos_estudados: int = Field(ge=0)
    planejado_min: int | None = Field(default=None, gt=0, frozen=True)
    bloco_ocorrencia_id: str | None = None
    tecnica: str = ""
    concluido: bool = True


class CompromissoFixo(Contrato):
    """Compromisso fixo recorrente semanal (ex.: trabalho, aulas, estágio).

    `dias_semana` segue a convenção Python `date.weekday()`: 0 = segunda, ..., 6 = domingo.
    """

    id: str = Field(min_length=1)
    estudante_id: str = Field(min_length=1)
    titulo: str = Field(min_length=1)
    dias_semana: list[int] = Field(min_length=1)
    inicio: time
    fim: time

    @model_validator(mode="after")
    def _validar(self):
        if any(d < 0 or d > 6 for d in self.dias_semana):
            raise ValueError("dias_semana aceita apenas inteiros de 0 (segunda) a 6 (domingo)")
        if self.inicio >= self.fim:
            raise ValueError(f"compromisso {self.id}: inicio ({self.inicio}) precisa ser antes do fim ({self.fim})")
        object.__setattr__(self, "dias_semana", sorted(set(self.dias_semana)))
        return self


def expandir_compromissos_em_janelas(
    compromissos: list[CompromissoFixo],
    dias: list[date],
) -> list[Janela]:
    """Expande compromissos fixos recorrentes em `Janela` ocupadas para os dias informados."""
    janelas: list[Janela] = []
    for dia in dias:
        wd = dia.weekday()
        for comp in compromissos:
            if wd in comp.dias_semana:
                janelas.append(Janela(dia=dia, inicio=comp.inicio, fim=comp.fim))
    return sorted(janelas, key=lambda j: (j.dia, j.inicio, j.fim))


class CredencialAgenda(Contrato):
    """Credencial OAuth somente leitura (`calendar.readonly`) persistida localmente no banco (RNF09)."""

    estudante_id: str = Field(min_length=1)
    access_token: str = Field(min_length=1)
    refresh_token: str | None = None
    escopo: str = GOOGLE_CALENDAR_SCOPE_READONLY
    calendar_id: str = Field(default="primary", min_length=1)
    expira_em: str | None = None

    @model_validator(mode="after")
    def _validar_escopo(self):
        object.__setattr__(self, "escopo", validar_escopo_somente_leitura(self.escopo))
        return self

    def __repr__(self) -> str:
        return (
            f"CredencialAgenda(estudante_id={self.estudante_id!r}, "
            f"calendar_id={self.calendar_id!r}, escopo={self.escopo!r}, access_token='***')"
        )

    def __str__(self) -> str:
        return self.__repr__()


class PlanoConfirmado(Contrato):
    """Plano semanal confirmado pelo estudante e salvo exclusivamente no produto (ADR-0007)."""

    estudante_id: str = Field(min_length=1)
    semana_inicio: date
    proposta: PropostaGrade
    confirmado_em: str


def decodificar_credencial_agenda(row: Any) -> CredencialAgenda | None:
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


_SCHEMA_HISTORICO = """
CREATE TABLE IF NOT EXISTS {tabela} (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    material_id TEXT NOT NULL,
    dia TEXT NOT NULL,
    minutos_estudados INTEGER NOT NULL CHECK (minutos_estudados >= 0),
    planejado_min INTEGER CHECK (planejado_min > 0),
    bloco_ocorrencia_id TEXT,
    tecnica TEXT NOT NULL DEFAULT '',
    concluido INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
)
"""

_SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS estudantes (
    estudante_id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    cronotipo TEXT NOT NULL,
    sono_inicio TEXT NOT NULL,
    sono_fim TEXT NOT NULL,
    refeicao_cafe TEXT,
    refeicao_almoco TEXT NOT NULL,
    refeicao_jantar TEXT NOT NULL,
    refeicao_duracao_min INTEGER NOT NULL DEFAULT 60,
    refeicao_incluir_cafe INTEGER NOT NULL DEFAULT 0,
    expediente_inicio TEXT NOT NULL DEFAULT '07:00',
    expediente_fim TEXT NOT NULL DEFAULT '18:00',
    agenda_conectada INTEGER NOT NULL DEFAULT 0,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materiais (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    disciplina TEXT NOT NULL,
    titulo TEXT NOT NULL,
    carga TEXT NOT NULL,
    horas_estimadas REAL NOT NULL,
    dificuldade INTEGER NOT NULL,
    prazo TEXT,
    ordem INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS metas_estudo (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    titulo TEXT NOT NULL,
    horas_semanais_meta REAL NOT NULL,
    prazo_final TEXT,
    prioridade INTEGER NOT NULL DEFAULT 3,
    concluida INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    estudante_id TEXT NOT NULL,
    data_referencia TEXT NOT NULL,
    energia INTEGER NOT NULL,
    horas_sono REAL NOT NULL,
    estresse INTEGER NOT NULL,
    indice_capacidade REAL NOT NULL,
    humor INTEGER,
    qualidade_sono INTEGER,
    fadiga INTEGER,
    criado_em TEXT NOT NULL,
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
);

{_SCHEMA_HISTORICO.format(tabela="historico_estudo")};

CREATE TABLE IF NOT EXISTS compromissos_fixos (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    titulo TEXT NOT NULL,
    dias_semana TEXT NOT NULL,
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL,
    ordem INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS contextos_snapshot (
    estudante_id TEXT NOT NULL,
    semana_inicio TEXT NOT NULL,
    contexto_json TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (estudante_id, semana_inicio)
);

CREATE TABLE IF NOT EXISTS credenciais_agenda (
    estudante_id TEXT PRIMARY KEY,
    access_token TEXT NOT NULL,
    refresh_token TEXT,
    escopo TEXT NOT NULL,
    calendar_id TEXT NOT NULL DEFAULT 'primary',
    expira_em TEXT,
    atualizado_em TEXT NOT NULL,
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS planos_confirmados (
    estudante_id TEXT NOT NULL,
    semana_inicio TEXT NOT NULL,
    proposta_json TEXT NOT NULL,
    confirmado_em TEXT NOT NULL,
    PRIMARY KEY (estudante_id, semana_inicio),
    FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
);
"""


_SCHEMA_PG_SQL = """
CREATE SCHEMA IF NOT EXISTS app;

CREATE TABLE IF NOT EXISTS app.estudantes (
    estudante_id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    cronotipo TEXT NOT NULL,
    sono_inicio TEXT NOT NULL,
    sono_fim TEXT NOT NULL,
    refeicao_cafe TEXT,
    refeicao_almoco TEXT NOT NULL,
    refeicao_jantar TEXT NOT NULL,
    refeicao_duracao_min INTEGER NOT NULL DEFAULT 60,
    refeicao_incluir_cafe INTEGER NOT NULL DEFAULT 0,
    expediente_inicio TEXT NOT NULL DEFAULT '07:00',
    expediente_fim TEXT NOT NULL DEFAULT '18:00',
    agenda_conectada INTEGER NOT NULL DEFAULT 0,
    atualizado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app.materiais (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    disciplina TEXT NOT NULL,
    titulo TEXT NOT NULL,
    carga TEXT NOT NULL,
    horas_estimadas DOUBLE PRECISION NOT NULL,
    dificuldade INTEGER NOT NULL,
    prazo TEXT,
    ordem INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.metas_estudo (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    titulo TEXT NOT NULL,
    horas_semanais_meta DOUBLE PRECISION NOT NULL,
    prazo_final TEXT,
    prioridade INTEGER NOT NULL DEFAULT 3,
    concluida INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.checkins (
    id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    estudante_id TEXT NOT NULL,
    data_referencia TEXT NOT NULL,
    energia INTEGER NOT NULL,
    horas_sono DOUBLE PRECISION NOT NULL,
    estresse INTEGER NOT NULL,
    indice_capacidade DOUBLE PRECISION NOT NULL,
    humor INTEGER,
    qualidade_sono INTEGER,
    fadiga INTEGER,
    criado_em TEXT NOT NULL,
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.historico_estudo (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    material_id TEXT NOT NULL,
    dia TEXT NOT NULL,
    minutos_estudados INTEGER NOT NULL,
    tecnica TEXT NOT NULL DEFAULT '',
    concluido INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.compromissos_fixos (
    estudante_id TEXT NOT NULL,
    id TEXT NOT NULL,
    titulo TEXT NOT NULL,
    dias_semana TEXT NOT NULL,
    inicio TEXT NOT NULL,
    fim TEXT NOT NULL,
    ordem INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (estudante_id, id),
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.contextos_snapshot (
    estudante_id TEXT NOT NULL,
    semana_inicio TEXT NOT NULL,
    contexto_json TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    PRIMARY KEY (estudante_id, semana_inicio),
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.credenciais_agenda (
    estudante_id TEXT PRIMARY KEY,
    access_token TEXT NOT NULL,
    refresh_token TEXT,
    escopo TEXT NOT NULL,
    calendar_id TEXT NOT NULL DEFAULT 'primary',
    expira_em TEXT,
    atualizado_em TEXT NOT NULL,
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app.planos_confirmados (
    estudante_id TEXT NOT NULL,
    semana_inicio TEXT NOT NULL,
    proposta_json TEXT NOT NULL,
    confirmado_em TEXT NOT NULL,
    PRIMARY KEY (estudante_id, semana_inicio),
    FOREIGN KEY (estudante_id) REFERENCES app.estudantes(estudante_id) ON DELETE CASCADE
);
"""

_TABELAS_APP_RE = re.compile(
    r"\b(FROM|INTO|UPDATE)\s+(estudantes|materiais|metas_estudo|checkins|"
    r"historico_estudo|compromissos_fixos|contextos_snapshot|credenciais_agenda|planos_confirmados)\b"
)


def _eh_url_pg(valor: str | Path) -> bool:
    s = str(valor).strip().lower()
    return s.startswith("postgresql://") or s.startswith("postgres://")


def _traduzir_sql_pg(sql: str) -> str:
    com_schema = _TABELAS_APP_RE.sub(r"\1 app.\2", sql)
    return com_schema.replace("?", "%s")


class _ConexaoPgAdaptada:
    """Adapta `psycopg.Connection` (`dict_row`) para a interface SQL usada em `RepositorioEstudante`."""

    def __init__(self, conn: Any, *, proprietaria: bool = True) -> None:
        self._conn = conn
        self._proprietaria = proprietaria
        self._tx = None

    def __enter__(self):
        self._tx = self._conn.transaction()
        self._tx.__enter__()
        return self

    def __exit__(self, tipo, erro, rastro):
        assert self._tx is not None
        res = self._tx.__exit__(tipo, erro, rastro)
        self._tx = None
        return res

    def execute(self, sql: str, params: tuple = ()):
        return self._conn.execute(_traduzir_sql_pg(sql), params)

    def executemany(self, sql: str, seq):
        trad = _traduzir_sql_pg(sql)
        with self._conn.cursor() as cur:
            cur.executemany(trad, seq)

    def executescript(self, sql: str) -> None:
        self._conn.execute(sql)

    def close(self) -> None:
        if self._proprietaria:
            self._conn.close()


def _fmt_time(t: time | None) -> str | None:
    if t is None:
        return None
    return t.strftime("%H:%M")


def _parse_time(valor: str | None) -> time | None:
    if not valor:
        return None
    return time.fromisoformat(valor)


class RepositorioEstudante:
    """Repositório do estudante: Postgres (`app.*`, [18.4]) quando recebe `postgresql://...`, SQLite nos testes."""

    def __init__(self, db_path: str | Path = ":memory:", *, conexao: Any | None = None) -> None:
        self.db_path = str(db_path)
        self._conexao_externa = conexao
        self._pg = conexao is not None or _eh_url_pg(self.db_path)
        self._memoria_conn: sqlite3.Connection | None = None
        if not self._pg:
            if self.db_path != ":memory:":
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            else:
                self._memoria_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._memoria_conn.row_factory = sqlite3.Row
                self._memoria_conn.execute("PRAGMA foreign_keys = ON;")
        self._inicializar_banco()

    @property
    def usa_postgres(self) -> bool:
        return self._pg

    def _conectar(self):
        if self._conexao_externa is not None:
            return _ConexaoPgAdaptada(self._conexao_externa, proprietaria=False)
        if self._pg:
            import psycopg
            from psycopg.rows import dict_row

            return _ConexaoPgAdaptada(
                psycopg.connect(self.db_path, autocommit=False, row_factory=dict_row),
                proprietaria=True,
            )
        if self._memoria_conn is not None:
            return self._memoria_conn
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _fechar_se_arquivo(self, conn) -> None:
        if self._pg:
            conn.close()
        elif self._memoria_conn is None:
            conn.close()

    TABELAS_DO_ESTUDANTE = (  # filhas antes de `estudantes`, por causa das chaves estrangeiras
        "materiais", "metas_estudo", "checkins", "historico_estudo", "compromissos_fixos",
        "contextos_snapshot", "credenciais_agenda", "planos_confirmados", "estudantes",
    )

    def _tabelas_ativas(self) -> tuple[str, ...]:
        return self.TABELAS_DO_ESTUDANTE

    def excluir_estudante(self, estudante_id: str) -> int:
        """Apaga todos os dados do estudante em todas as tabelas ([8.3], RNF08). Devolve as linhas apagadas."""
        conn = self._conectar()
        try:
            with conn:
                return sum(
                    int(conn.execute(f"DELETE FROM {t} WHERE estudante_id = ?", (estudante_id,)).rowcount or 0)
                    for t in self._tabelas_ativas()
                )
        finally:
            self._fechar_se_arquivo(conn)

    def contar_dados_do_estudante(self, estudante_id: str) -> int:
        conn = self._conectar()
        try:
            return sum(
                int(
                    conn.execute(
                        f"SELECT count(*) AS total FROM {t} WHERE estudante_id = ?", (estudante_id,)
                    ).fetchone()["total"]
                )
                for t in self._tabelas_ativas()
            )
        finally:
            self._fechar_se_arquivo(conn)

    @staticmethod
    def _migrar_historico(conn: sqlite3.Connection) -> None:
        # A leitura do esquema e a troca de tabelas usam a mesma transação de escrita.
        conn.execute("BEGIN IMMEDIATE")
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'historico_estudo'").fetchone()[0]
        colunas = {r["name"] for r in conn.execute("PRAGMA table_info(historico_estudo)")}
        novas = ("planejado_min", "bloco_ocorrencia_id")
        if "check(minutos_estudados>=0)" not in "".join(sql.lower().split()) or not colunas.issuperset(novas):
            conn.execute(_SCHEMA_HISTORICO.format(tabela="historico_estudo_migracao"))
            base = "estudante_id, id, material_id, dia, minutos_estudados, tecnica, concluido"
            campos = ", ".join((base, *(campo for campo in novas if campo in colunas)))
            conn.execute(
                f"INSERT INTO historico_estudo_migracao ({campos}) SELECT {campos} FROM historico_estudo"
            )
            conn.execute("DROP TABLE historico_estudo")
            conn.execute("ALTER TABLE historico_estudo_migracao RENAME TO historico_estudo")
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS historico_planejado_imutavel
            BEFORE UPDATE OF planejado_min ON historico_estudo
            WHEN NEW.planejado_min IS NOT OLD.planejado_min
            BEGIN
                SELECT RAISE(ABORT, 'planejado_min e imutavel');
            END
        """)

    def _inicializar_banco(self) -> None:
        por_url = self._pg and self._conexao_externa is None
        if por_url and self.db_path in _ESQUEMA_PRONTO:
            return
        conn = self._conectar()
        try:
            with conn:
                conn.executescript(_SCHEMA_PG_SQL if self._pg else _SCHEMA_SQL)
                if not self._pg:
                    self._migrar_historico(conn)
        finally:
            self._fechar_se_arquivo(conn)
        if por_url:
            _ESQUEMA_PRONTO.add(self.db_path)

    # ---------------------------------------------------------------- Perfil do Estudante
    def salvar_perfil(self, perfil: PerfilEstudante) -> PerfilEstudante:
        agora = datetime.now(timezone.utc).isoformat()
        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO estudantes (
                        estudante_id, nome, cronotipo, sono_inicio, sono_fim,
                        refeicao_cafe, refeicao_almoco, refeicao_jantar,
                        refeicao_duracao_min, refeicao_incluir_cafe,
                        expediente_inicio, expediente_fim, agenda_conectada, atualizado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def obter_perfil(self, estudante_id: str) -> PerfilEstudante | None:
        conn = self._conectar()
        try:
            row = conn.execute(
                "SELECT * FROM estudantes WHERE estudante_id = ?",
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
        finally:
            self._fechar_se_arquivo(conn)

    def listar_perfis(self) -> list[PerfilEstudante]:
        conn = self._conectar()
        try:
            rows = conn.execute("SELECT estudante_id FROM estudantes ORDER BY estudante_id").fetchall()
            ids = [r["estudante_id"] for r in rows]
        finally:
            self._fechar_se_arquivo(conn)
        return [p for eid in ids if (p := self.obter_perfil(eid)) is not None]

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

        conn = self._conectar()
        try:
            with conn:
                if substituir:
                    conn.execute("DELETE FROM materiais WHERE estudante_id = ?", (estudante_id,))
                for idx, m in enumerate(materiais):
                    conn.execute(
                        """
                        INSERT INTO materiais (
                            estudante_id, id, disciplina, titulo, carga,
                            horas_estimadas, dificuldade, prazo, ordem
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            return list(materiais)
        finally:
            self._fechar_se_arquivo(conn)

    def listar_materiais(self, estudante_id: str) -> list[Material]:
        conn = self._conectar()
        try:
            rows = conn.execute(
                "SELECT * FROM materiais WHERE estudante_id = ? ORDER BY ordem ASC, id ASC",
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
        finally:
            self._fechar_se_arquivo(conn)

    def remover_material(self, estudante_id: str, material_id: str) -> bool:
        conn = self._conectar()
        try:
            with conn:
                cur = conn.execute(
                    "DELETE FROM materiais WHERE estudante_id = ? AND id = ?",
                    (estudante_id, material_id),
                )
                return cur.rowcount > 0
        finally:
            self._fechar_se_arquivo(conn)

    # ---------------------------------------------------------------- Compromissos Fixos Recorrentes
    def salvar_compromisso(self, compromisso: CompromissoFixo) -> CompromissoFixo:
        if self.obter_perfil(compromisso.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=compromisso.estudante_id))

        conn = self._conectar()
        try:
            with conn:
                row_ord = conn.execute(
                    "SELECT COALESCE(MAX(ordem), -1) + 1 AS prox FROM compromissos_fixos WHERE estudante_id = ?",
                    (compromisso.estudante_id,),
                ).fetchone()
                prox_ordem = int(row_ord["prox"]) if row_ord is not None else 0
                conn.execute(
                    """
                    INSERT INTO compromissos_fixos (
                        estudante_id, id, titulo, dias_semana, inicio, fim, ordem
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def obter_compromisso(self, estudante_id: str, compromisso_id: str) -> CompromissoFixo | None:
        conn = self._conectar()
        try:
            row = conn.execute(
                "SELECT * FROM compromissos_fixos WHERE estudante_id = ? AND id = ?",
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
        finally:
            self._fechar_se_arquivo(conn)

    def listar_compromissos(self, estudante_id: str) -> list[CompromissoFixo]:
        conn = self._conectar()
        try:
            rows = conn.execute(
                "SELECT * FROM compromissos_fixos WHERE estudante_id = ? ORDER BY ordem ASC, id ASC",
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
        finally:
            self._fechar_se_arquivo(conn)

    def remover_compromisso(self, estudante_id: str, compromisso_id: str) -> bool:
        conn = self._conectar()
        try:
            with conn:
                cur = conn.execute(
                    "DELETE FROM compromissos_fixos WHERE estudante_id = ? AND id = ?",
                    (estudante_id, compromisso_id),
                )
                return cur.rowcount > 0
        finally:
            self._fechar_se_arquivo(conn)

    # ---------------------------------------------------------------- Metas de Estudo
    def salvar_meta(self, meta: MetaEstudo) -> MetaEstudo:
        if self.obter_perfil(meta.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=meta.estudante_id))

        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO metas_estudo (
                        estudante_id, id, titulo, horas_semanais_meta,
                        prazo_final, prioridade, concluida
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def listar_metas(self, estudante_id: str) -> list[MetaEstudo]:
        conn = self._conectar()
        try:
            rows = conn.execute(
                "SELECT * FROM metas_estudo WHERE estudante_id = ? ORDER BY prioridade DESC, id ASC",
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
        finally:
            self._fechar_se_arquivo(conn)

    # ---------------------------------------------------------------- Check-ins e Histórico
    def registrar_checkin(self, registro: RegistroCheckIn) -> RegistroCheckIn:
        if self.obter_perfil(registro.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=registro.estudante_id))

        agora = datetime.now(timezone.utc).isoformat()
        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO checkins (
                        estudante_id, data_referencia, energia, horas_sono, estresse,
                        indice_capacidade, humor, qualidade_sono, fadiga, criado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def obter_ultimo_checkin(self, estudante_id: str) -> RegistroCheckIn | None:
        conn = self._conectar()
        try:
            row = conn.execute(
                """
                SELECT * FROM checkins
                WHERE estudante_id = ?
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
        finally:
            self._fechar_se_arquivo(conn)

    def listar_checkins(self, estudante_id: str, limite: int = 30) -> list[RegistroCheckIn]:
        conn = self._conectar()
        try:
            rows = conn.execute(
                """
                SELECT * FROM checkins
                WHERE estudante_id = ?
                ORDER BY data_referencia DESC, id DESC
                LIMIT ?
                """,
                (estudante_id, limite),
            ).fetchall()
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
        finally:
            self._fechar_se_arquivo(conn)

    def registrar_sessao_estudo(self, sessao: RegistroHistoricoEstudo) -> RegistroHistoricoEstudo:
        if self.obter_perfil(sessao.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=sessao.estudante_id))

        colunas = "estudante_id, id, material_id, dia, minutos_estudados, tecnica, concluido"
        valores = (
            sessao.estudante_id, sessao.id, sessao.material_id, sessao.dia.isoformat(),
            int(sessao.minutos_estudados), sessao.tecnica, int(sessao.concluido),
        )
        if not self._pg:
            colunas += ", planejado_min, bloco_ocorrencia_id"
            valores += (sessao.planejado_min, sessao.bloco_ocorrencia_id)
        marcadores = ", ".join(["?"] * len(valores))
        conn = self._conectar()
        try:
            with conn:
                gravada = conn.execute(
                    f"""
                    INSERT INTO historico_estudo ({colunas}) VALUES ({marcadores})
                    ON CONFLICT(estudante_id, id) DO UPDATE SET
                        material_id = excluded.material_id,
                        dia = excluded.dia,
                        minutos_estudados = excluded.minutos_estudados,
                        tecnica = excluded.tecnica,
                        concluido = excluded.concluido
                    RETURNING *
                    """,
                    valores,
                ).fetchone()
            return self._sessao_do_banco(gravada)
        finally:
            self._fechar_se_arquivo(conn)

    def listar_historico_estudo(self, estudante_id: str) -> list[RegistroHistoricoEstudo]:
        conn = self._conectar()
        try:
            rows = conn.execute(
                "SELECT * FROM historico_estudo WHERE estudante_id = ? ORDER BY dia DESC, id ASC",
                (estudante_id,),
            ).fetchall()
            return [self._sessao_do_banco(r) for r in rows]
        finally:
            self._fechar_se_arquivo(conn)

    def _sessao_do_banco(self, r: Any) -> RegistroHistoricoEstudo:
        return RegistroHistoricoEstudo(
            id=r["id"], estudante_id=r["estudante_id"], material_id=r["material_id"],
            dia=date.fromisoformat(r["dia"]), minutos_estudados=r["minutos_estudados"],
            tecnica=r["tecnica"], concluido=bool(r["concluido"]),
            planejado_min=None if self._pg else r["planejado_min"],
            bloco_ocorrencia_id=None if self._pg else r["bloco_ocorrencia_id"],
        )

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
        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO contextos_snapshot (
                        estudante_id, semana_inicio, contexto_json, atualizado_em
                    ) VALUES (?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def obter_contexto(self, estudante_id: str, semana_inicio: date) -> ContextoEstudante | None:
        conn = self._conectar()
        try:
            row = conn.execute(
                """
                SELECT contexto_json FROM contextos_snapshot
                WHERE estudante_id = ? AND semana_inicio = ?
                """,
                (estudante_id, semana_inicio.isoformat()),
            ).fetchone()
            if row is None:
                return None
            return ContextoEstudante.model_validate_json(row["contexto_json"])
        finally:
            self._fechar_se_arquivo(conn)

    # ---------------------------------------------------------------- Credenciais OAuth Agenda (somente leitura)
    def salvar_credencial_agenda(self, credencial: CredencialAgenda) -> None:
        """Persiste credencial OAuth `calendar.readonly` apenas no banco local (nunca em log/prompt)."""
        if self.obter_perfil(credencial.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=credencial.estudante_id, agenda_conectada=True))

        agora = datetime.now(timezone.utc).isoformat()
        contexto_cifra = f"agenda:{credencial.estudante_id}"
        access_cifrado = cifra.cifrar(credencial.access_token, contexto=contexto_cifra)
        refresh_cifrado = cifra.cifrar(credencial.refresh_token, contexto=contexto_cifra)
        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO credenciais_agenda (
                        estudante_id, access_token, refresh_token, escopo,
                        calendar_id, expira_em, atualizado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def obter_credencial_agenda(self, estudante_id: str) -> CredencialAgenda | None:
        conn = self._conectar()
        try:
            row = conn.execute(
                "SELECT * FROM credenciais_agenda WHERE estudante_id = ?",
                (estudante_id,),
            ).fetchone()
            if row is None:
                return None
            return decodificar_credencial_agenda(row)
        finally:
            self._fechar_se_arquivo(conn)

    def remover_credencial_agenda(self, estudante_id: str) -> bool:
        conn = self._conectar()
        try:
            with conn:
                cur = conn.execute(
                    "DELETE FROM credenciais_agenda WHERE estudante_id = ?",
                    (estudante_id,),
                )
                return cur.rowcount > 0
        finally:
            self._fechar_se_arquivo(conn)

    # ---------------------------------------------------------------- Planos Confirmados (apenas no produto)
    def salvar_plano_confirmado(self, proposta: PropostaGrade) -> PlanoConfirmado:
        """Persiste o plano confirmado exclusivamente no banco do produto (ADR-0007)."""
        if self.obter_perfil(proposta.estudante_id) is None:
            self.salvar_perfil(PerfilEstudante(estudante_id=proposta.estudante_id))

        agora = datetime.now(timezone.utc).isoformat()
        conn = self._conectar()
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO planos_confirmados (
                        estudante_id, semana_inicio, proposta_json, confirmado_em
                    ) VALUES (?, ?, ?, ?)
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
        finally:
            self._fechar_se_arquivo(conn)

    def obter_plano_confirmado(
        self,
        estudante_id: str,
        semana_inicio: date | None = None,
    ) -> PlanoConfirmado | None:
        conn = self._conectar()
        try:
            if semana_inicio is not None:
                row = conn.execute(
                    """
                    SELECT * FROM planos_confirmados
                    WHERE estudante_id = ? AND semana_inicio = ?
                    """,
                    (estudante_id, semana_inicio.isoformat()),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM planos_confirmados
                    WHERE estudante_id = ?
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
        finally:
            self._fechar_se_arquivo(conn)

    def listar_planos_confirmados(self, estudante_id: str) -> list[PlanoConfirmado]:
        conn = self._conectar()
        try:
            rows = conn.execute(
                """
                SELECT * FROM planos_confirmados
                WHERE estudante_id = ?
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
        finally:
            self._fechar_se_arquivo(conn)


def criar_repositorio_estudante() -> RepositorioEstudante:
    """Usa Postgres (`app.*`) pela `DATABASE_URL`; com ela vazia (só nos testes) cai no SQLite."""
    url = settings.database_url.strip()
    if url:
        return RepositorioEstudante(url)
    return RepositorioEstudante(settings.estudantes_db_path)
