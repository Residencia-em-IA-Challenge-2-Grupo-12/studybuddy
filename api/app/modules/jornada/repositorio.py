"""Persistência transacional da jornada no Banco do Estudante."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from time import monotonic, sleep
from typing import Any, Literal

from cryptography.exceptions import InvalidTag
from pydantic import SecretStr

from app.modules.conta.dominio import ContaIndisponivelError, ReautenticacaoGoogleNecessaria, ReautenticacaoNecessaria
from app.core import rastreio
from app.core.config import settings
from app.modules.agenda_escrita.contratos import ApprovalClaim, PassoEscrita, ProvedorEscrita, StatusClaim
from app.modules.estudante.modelos import CredencialAgenda
from app.modules.estudante.repositorio import RepositorioEstudante, TABELAS_DO_ESTUDANTE
from app.modules.estudante.repositorio_pg import decodificar_credencial_agenda
from app.modules.multimodal import repositorio_materiais
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector

from .armazenamento import ArmazenamentoArquivos
from .criptografia import CriptografiaCredenciais

FinalidadeOAuth = Literal["login_google", "agenda_google_rw", "calendarpit"]
_BUSY_TIMEOUT_MS = 5000
_LIMITE_ESTADOS_POR_ORIGEM = 16
_MAX_ESTADOS_GLOBAIS = 4096
_TRANSICOES_CLAIM = {
    "pendente": {"enviado", "erro"},
    "enviado": {"enviado", "sincronizado", "conflito_versao", "falha_parcial", "erro"},
}
# O fallback SQLite só cria as tabelas legadas consultadas pela Jornada.
_SCHEMA_RESEARCH = """
CREATE TABLE IF NOT EXISTS estudantes (
    estudante_id TEXT PRIMARY KEY,
    agenda_conectada INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS credenciais_agenda (
    estudante_id TEXT PRIMARY KEY REFERENCES estudantes(estudante_id) ON DELETE CASCADE,
    access_token TEXT NOT NULL,
    refresh_token TEXT,
    escopo TEXT NOT NULL,
    calendar_id TEXT NOT NULL DEFAULT 'primary',
    expira_em TEXT,
    atualizado_em TEXT NOT NULL
);
"""
_SCHEMA_JORNADA = Path(__file__).with_name("persistencia.sql").read_text(encoding="utf-8")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class VinculoGoogleError(Exception):
    pass


class LimiteEstadoOAuthError(Exception):
    pass


@dataclass(frozen=True)
class ContaJornada:
    estudante_id: str
    nome: str
    email: str
    senha_sal: bytes | None = field(repr=False)
    senha_hash: str | bytes | None = field(repr=False)
    google_sub: str | None
    email_verificado: bool
    lgpd_versao: str | None
    lgpd_aceito_em: str | None
    lgpd_pendente: bool
    revisao: int
    versao_estado: int
    provedor_agenda: str
    criado_em: str
    atualizado_em: str
    deletando_em: str | None = None
    consentimento_revogado_em: str | None = None

    @property
    def consentiu_lgpd(self) -> bool:
        return bool(
            self.lgpd_versao
            and self.lgpd_aceito_em
            and not self.lgpd_pendente
            and not self.consentimento_revogado_em
        )


@dataclass(frozen=True)
class SessaoJornada:
    estudante_id: str
    token: SecretStr
    expira_em: datetime
    consentimento_lgpd_pendente: bool
    tipo: Literal["Bearer"] = "Bearer"


@dataclass(frozen=True)
class SessaoAutenticada:
    conta: ContaJornada
    autenticado_em: datetime | None


@dataclass(frozen=True)
class DadosExcluidos:
    linhas: int
    colecao: bool
    chamadas: int


@dataclass(frozen=True)
class EstadoOAuth:
    finalidade: FinalidadeOAuth
    estudante_id: str | None
    code_verifier: SecretStr
    redirect_uri: str
    escopos: str


@dataclass(frozen=True)
class CredencialEscrita:
    estudante_id: str
    provedor: ProvedorEscrita
    calendar_id: str
    access_token: SecretStr
    escopo: str
    refresh_token: SecretStr | None = None
    expira_em: datetime | None = None


class RepositorioJornadaSQLite:
    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        chave: str | bytes | None = None,
        diretorio_chave: Path | None = None,
        sessao_ttl_horas: int | None = None,
        agora: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.db_path = str(db_path if db_path is not None else settings.estudantes_db_path)
        self._agora = agora
        ttl = settings.sessao_ttl_horas if sessao_ttl_horas is None else sessao_ttl_horas
        if ttl <= 0:
            raise ValueError("A duração da sessão deve ser positiva.")
        self._ttl_sessao = timedelta(hours=ttl)
        memoria = self.db_path == ":memory:"
        self._cripto = CriptografiaCredenciais(
            settings.estudante_crypto_key if chave is None else chave,
            diretorio=diretorio_chave, efemera=memoria,
        )
        self._lock = RLock()
        self._memoria: sqlite3.Connection | None = None
        if memoria:
            self._memoria = self._abrir()
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._conexao() as conn:
            if not memoria:
                self._ativar_wal(conn)
            conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA_RESEARCH + _SCHEMA_JORNADA + "\nCOMMIT;")
        with self._transacao() as conn:
            if "versao_estado" not in {row[1] for row in conn.execute("PRAGMA table_info(jornada_contas)")}:
                conn.execute("ALTER TABLE jornada_contas ADD COLUMN versao_estado INTEGER NOT NULL DEFAULT 0")
            if "consentimento_revogado_em" not in {row[1] for row in conn.execute("PRAGMA table_info(jornada_contas)")}:
                conn.execute("ALTER TABLE jornada_contas ADD COLUMN consentimento_revogado_em TEXT")
            if "autenticado_em" not in {row[1] for row in conn.execute("PRAGMA table_info(jornada_sessoes)")}:
                conn.execute("ALTER TABLE jornada_sessoes ADD COLUMN autenticado_em TEXT")
            if not memoria:
                self._migrar_contas_legadas(conn)
            if "origem_hash" not in {row[1] for row in conn.execute("PRAGMA table_info(jornada_oauth_estados)")}:
                conn.execute("ALTER TABLE jornada_oauth_estados ADD COLUMN origem_hash TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS jornada_oauth_estados_origem "
                "ON jornada_oauth_estados(finalidade, origem_hash, expira_em)"
            )
            chaves = [row[1] for row in conn.execute("PRAGMA table_info(jornada_planos)") if row[5]]
            if chaves == ["estudante_id", "plano_id"]:
                conn.execute("ALTER TABLE jornada_planos RENAME TO jornada_planos_legados")
                schema_planos = _SCHEMA_JORNADA.split("CREATE TABLE IF NOT EXISTS jornada_planos (", 1)[1].split(";", 1)[0]
                conn.execute("CREATE TABLE jornada_planos (" + schema_planos)
                conn.execute("INSERT INTO jornada_planos SELECT * FROM jornada_planos_legados")
                conn.execute("DROP TABLE jornada_planos_legados")

    def _migrar_contas_legadas(self, conn: sqlite3.Connection) -> None:
        colunas = {row[1] for row in conn.execute("PRAGMA table_info(contas)")}
        if not colunas:
            return
        if "jornada_conflito" not in colunas:
            conn.execute("ALTER TABLE contas ADD COLUMN jornada_conflito INTEGER NOT NULL DEFAULT 0")
        titulares = {
            row["email"].strip().casefold() for row in conn.execute("SELECT email FROM jornada_contas")
        }
        tem_sessoes = conn.execute("PRAGMA table_info(sessoes)").fetchone() is not None
        legadas = conn.execute("SELECT * FROM contas WHERE jornada_conflito = 0 ORDER BY criado_em, estudante_id")
        for conta in legadas.fetchall():
            estudante_id, email = conta["estudante_id"], conta["email"].strip().casefold()
            if email in titulares or conn.execute(
                """SELECT estudante_id FROM jornada_contas WHERE estudante_id = ?
                   UNION SELECT estudante_id FROM jornada_exclusoes_pendentes WHERE estudante_id = ?""",
                (estudante_id, estudante_id),
            ).fetchone():
                # Isola o registro para revisão. Reabrir o banco, mesmo após uma exclusão, não o promove.
                conn.execute("UPDATE contas SET jornada_conflito = 1 WHERE estudante_id = ?", (estudante_id,))
                continue
            conn.execute(
                """INSERT INTO jornada_contas
                   (estudante_id, nome, email, senha_sal, senha_hash, lgpd_versao, lgpd_aceito_em, criado_em, atualizado_em)
                   VALUES (?, ?, ?, X'', ?, ?, ?, ?, ?)""",
                (estudante_id, conta["nome"], email, conta["senha_hash"], conta["termo_versao"],
                 conta["consentido_em"], conta["criado_em"], conta["criado_em"]),
            )
            titulares.add(email)
            if tem_sessoes:
                conn.execute(
                    """INSERT INTO jornada_sessoes (token_hash, estudante_id, criado_em, expira_em)
                       SELECT token_hash, estudante_id, ?, expira_em FROM sessoes
                       WHERE estudante_id = ? AND julianday(expira_em) > julianday(?)
                       ON CONFLICT(token_hash) DO NOTHING""",
                    (conta["criado_em"], estudante_id, self.agora().isoformat()),
                )
                conn.execute("DELETE FROM sessoes WHERE estudante_id = ?", (estudante_id,))
            conn.execute("DELETE FROM contas WHERE estudante_id = ?", (estudante_id,))

    @staticmethod
    def _ativar_wal(conn: sqlite3.Connection) -> None:
        limite = monotonic() + _BUSY_TIMEOUT_MS / 1000
        while True:
            try:
                modo = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                if modo != "wal":
                    raise RuntimeError("Não foi possível ativar WAL no banco do estudante.")
                return
            except sqlite3.OperationalError as erro:
                # A troca inicial de journal pode retornar SQLITE_BUSY sem esperar pelo busy_timeout.
                if erro.sqlite_errorcode != sqlite3.SQLITE_BUSY or monotonic() >= limite:
                    raise
                sleep(0.025)

    def _abrir(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {_BUSY_TIMEOUT_MS}")
        return conn

    @contextmanager
    def _conexao(self) -> Iterator[sqlite3.Connection]:
        if self._memoria is not None:
            with self._lock:
                yield self._memoria
            return
        conn = self._abrir()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _transacao(self) -> Iterator[sqlite3.Connection]:
        with self._conexao() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def agora(self) -> datetime:
        return self._agora().astimezone(UTC)

    @staticmethod
    def _conta(
        conn: sqlite3.Connection, *, estudante_id: str | None = None, email: str | None = None,
        google_sub: str | None = None,
    ) -> ContaJornada | None:
        if estudante_id is not None:
            coluna, valor = "estudante_id", estudante_id
        elif email is not None:
            coluna, valor = "email", email.strip().casefold()
        else:
            coluna, valor = "google_sub", google_sub
        row = conn.execute(
            f"""SELECT a.*, e.estudante_id IS NOT NULL AS em_exclusao
                FROM jornada_contas a LEFT JOIN jornada_exclusoes_pendentes e USING (estudante_id)
                WHERE a.{coluna} = ?""",
            (valor,),
        ).fetchone()
        if row is None:
            return None
        if row["em_exclusao"]:
            raise ContaIndisponivelError("Conta em exclusão.")
        return RepositorioJornadaSQLite._montar_conta(row)

    @staticmethod
    def _montar_conta(row: sqlite3.Row) -> ContaJornada:
        dados = dict(row)
        dados.pop("em_exclusao", None)
        dados.pop("autenticado_em", None)
        dados["email_verificado"] = bool(dados["email_verificado"])
        dados["lgpd_pendente"] = bool(dados["lgpd_pendente"])
        return ContaJornada(**dados)

    @classmethod
    def _exigir_conta(
        cls, conn: sqlite3.Connection, estudante_id: str, *, exigir_lgpd: bool = False,
    ) -> ContaJornada:
        conta = cls._conta(conn, estudante_id=estudante_id)
        if conta is None:
            raise ContaIndisponivelError("Conta indisponível.")
        if exigir_lgpd and not conta.consentiu_lgpd:
            raise ContaIndisponivelError("Consentimento LGPD obrigatório.")
        return conta

    def obter_conta(self, estudante_id: str) -> ContaJornada | None:
        with self._conexao() as conn:
            return self._conta(conn, estudante_id=estudante_id)

    def obter_conta_por_email(self, email: str) -> ContaJornada | None:
        with self._conexao() as conn:
            return self._conta(conn, email=email)

    def _inserir_conta(
        self, conn: sqlite3.Connection, estudante_id: str, nome: str, email: str, *,
        senha_sal: bytes, senha_hash: str | bytes, lgpd_versao: str,
    ) -> ContaJornada:
        if not lgpd_versao.strip():
            raise ValueError("Versão do termo LGPD obrigatória.")
        agora = self.agora().isoformat()
        # O formato textual inclui o sal no próprio hash e usa um BLOB vazio em senha_sal.
        conn.execute(
            """INSERT INTO jornada_contas
               (estudante_id, nome, email, senha_sal, senha_hash, lgpd_versao, lgpd_aceito_em, criado_em, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (estudante_id, nome, email.strip().casefold(), senha_sal, senha_hash, lgpd_versao, agora, agora, agora),
        )
        return self._exigir_conta(conn, estudante_id)

    def criar_conta(
        self, estudante_id: str, nome: str, email: str, *,
        senha_sal: bytes, senha_hash: str | bytes, lgpd_versao: str,
    ) -> ContaJornada:
        with self._transacao() as conn:
            return self._inserir_conta(
                conn, estudante_id, nome, email, senha_sal=senha_sal, senha_hash=senha_hash, lgpd_versao=lgpd_versao,
            )

    def cadastrar_com_sessao(
        self, estudante_id: str, nome: str, email: str, *,
        senha_sal: bytes, senha_hash: str, lgpd_versao: str, horas: float,
    ) -> SessaoJornada:
        with self._transacao() as conn:
            conta = self._inserir_conta(
                conn, estudante_id, nome, email, senha_sal=senha_sal, senha_hash=senha_hash, lgpd_versao=lgpd_versao,
            )
            return self._criar_sessao(conn, conta, autenticada=True, horas=horas)

    def excluir_conta(self, estudante_id: str) -> None:
        """Remove o principal e suas relações SQLite no adaptador de contas."""
        with self._transacao() as conn:
            conn.execute("DELETE FROM jornada_contas WHERE estudante_id = ?", (estudante_id,))

    def aceitar_lgpd(self, estudante_id: str, versao: str) -> ContaJornada:
        if not versao.strip():
            raise ValueError("Versão do termo LGPD obrigatória.")
        with self._transacao() as conn:
            atual = self._exigir_conta(conn, estudante_id)
            if atual.consentiu_lgpd and atual.lgpd_versao == versao:
                return atual
            agora = self.agora().isoformat()
            conn.execute(
                """UPDATE jornada_contas
                   SET lgpd_versao = ?, lgpd_aceito_em = ?, lgpd_pendente = 0,
                       consentimento_revogado_em = NULL, atualizado_em = ?
                   WHERE estudante_id = ?""",
                (versao, agora, agora, estudante_id),
            )
            return self._exigir_conta(conn, estudante_id)

    def revogar_lgpd(self, estudante_id: str) -> ContaJornada:
        with self._transacao() as conn:
            atual = self._exigir_conta(conn, estudante_id)
            agora = self.agora().isoformat()
            revogado_em = atual.consentimento_revogado_em or agora
            conn.execute(
                """UPDATE jornada_contas
                   SET lgpd_pendente = 1, consentimento_revogado_em = ?, atualizado_em = ?,
                       versao_estado = versao_estado + 1
                   WHERE estudante_id = ?""",
                (revogado_em, agora, estudante_id),
            )
            return self._exigir_conta(conn, estudante_id)

    def atualizar_perfil(
        self,
        estudante_id: str,
        *,
        nome: str | None = None,
        email: str | None = None,
        senha_hash: str | None = None,
    ) -> ContaJornada:
        with self._transacao() as conn:
            atual = self._exigir_conta(conn, estudante_id)
            novo_nome = atual.nome if nome is None else nome
            novo_email = atual.email if email is None else email.strip().casefold()
            verificado = 0 if novo_email != atual.email else int(atual.email_verificado)
            novo_sal = atual.senha_sal if senha_hash is None else b""
            novo_hash = atual.senha_hash if senha_hash is None else senha_hash
            agora = self.agora().isoformat()
            conn.execute(
                """UPDATE jornada_contas
                   SET nome = ?, email = ?, email_verificado = ?, senha_sal = ?, senha_hash = ?,
                       atualizado_em = ?, versao_estado = versao_estado + 1
                   WHERE estudante_id = ?""",
                (novo_nome, novo_email, verificado, novo_sal, novo_hash, agora, estudante_id),
            )
            return self._exigir_conta(conn, estudante_id)

    def _criar_sessao(
        self, conn: sqlite3.Connection, conta: ContaJornada, *,
        autenticada: bool, horas: float | None = None,
    ) -> SessaoJornada:
        token = secrets.token_urlsafe(32)
        agora = self.agora()
        expira = agora + (self._ttl_sessao if horas is None else timedelta(hours=horas))
        conn.execute(
            """INSERT INTO jornada_sessoes (token_hash, estudante_id, criado_em, expira_em, autenticado_em)
               VALUES (?, ?, ?, ?, ?)""",
            (_hash(token), conta.estudante_id, agora.isoformat(), expira.isoformat(),
             agora.isoformat() if autenticada else None),
        )
        return SessaoJornada(conta.estudante_id, SecretStr(token), expira, not conta.consentiu_lgpd)

    def criar_sessao(
        self, estudante_id: str, *, senha_validada: str | bytes | None = None, horas: float | None = None,
    ) -> SessaoJornada:
        with self._transacao() as conn:
            conta = self._exigir_conta(conn, estudante_id)
            if senha_validada is not None and conta.senha_hash != senha_validada:
                raise ContaIndisponivelError("Credencial local indisponível.")
            return self._criar_sessao(conn, conta, autenticada=senha_validada is not None, horas=horas)

    def resolver_sessao(self, token: str) -> SessaoAutenticada | None:
        with self._conexao() as conn:
            row = conn.execute(
                """SELECT a.*, s.autenticado_em FROM jornada_contas a JOIN jornada_sessoes s USING (estudante_id)
                   WHERE s.token_hash = ? AND julianday(s.expira_em) > julianday(?) AND s.revogada_em IS NULL
                     AND a.estudante_id NOT IN (SELECT estudante_id FROM jornada_exclusoes_pendentes)""",
                (_hash(token), self.agora().isoformat()),
            ).fetchone()
        if row is None:
            return None
        instante = row["autenticado_em"]
        return SessaoAutenticada(self._montar_conta(row), datetime.fromisoformat(instante) if instante else None)

    def autenticar_sessao(self, token: str, *, exigir_lgpd: bool = False) -> ContaJornada | None:
        sessao = self.resolver_sessao(token)
        if sessao and (not exigir_lgpd or sessao.conta.consentiu_lgpd):
            return sessao.conta
        return None

    def revogar_sessao(self, token: str) -> None:
        with self._transacao() as conn:
            conn.execute(
                "UPDATE jornada_sessoes SET revogada_em = ? WHERE token_hash = ? AND revogada_em IS NULL",
                (self.agora().isoformat(), _hash(token)),
            )

    def _sessao_valida(self, conn: sqlite3.Connection, estudante_id: str, token: str) -> bool:
        return conn.execute(
            """SELECT 1 FROM jornada_sessoes WHERE estudante_id = ? AND token_hash = ?
               AND julianday(expira_em) > julianday(?) AND revogada_em IS NULL""",
            (estudante_id, _hash(token), self.agora().isoformat()),
        ).fetchone() is not None

    def salvar_estado_oauth(self, state: str, estado: EstadoOAuth, *, cliente: str | None = None) -> None:
        with self._transacao() as conn:
            if estado.estudante_id is not None:
                self._exigir_conta(conn, estado.estudante_id, exigir_lgpd=True)
            agora = self.agora()
            conn.execute("DELETE FROM jornada_oauth_estados WHERE expira_em <= ?", (agora.isoformat(),))
            if estado.estudante_id is not None:
                origem_hash = None
                ativos = conn.execute(
                    "SELECT count(*) FROM jornada_oauth_estados WHERE finalidade = ? AND estudante_id = ?",
                    (estado.finalidade, estado.estudante_id),
                ).fetchone()[0]
            else:
                origem_hash = _hash(f"origem:{cliente or 'padrao'}")
                ativos = conn.execute(
                    "SELECT count(*) FROM jornada_oauth_estados WHERE finalidade = ? AND origem_hash = ?",
                    (estado.finalidade, origem_hash),
                ).fetchone()[0]
            if ativos >= _LIMITE_ESTADOS_POR_ORIGEM:
                raise LimiteEstadoOAuthError("Limite de autorizações OAuth atingido.")
            total = conn.execute(
                "SELECT count(*) FROM jornada_oauth_estados WHERE finalidade = ?", (estado.finalidade,),
            ).fetchone()[0]
            if total >= _MAX_ESTADOS_GLOBAIS:
                excesso = total - _MAX_ESTADOS_GLOBAIS + 1
                conn.execute(
                    """DELETE FROM jornada_oauth_estados WHERE state_hash IN (
                           SELECT state_hash FROM jornada_oauth_estados
                           WHERE finalidade = ? ORDER BY expira_em ASC, rowid ASC LIMIT ?
                       )""",
                    (estado.finalidade, excesso),
                )
            state_hash = _hash(state)
            cifrado = self._cripto.cifrar(
                estado.code_verifier, estudante_id=estado.estudante_id, finalidade=f"{estado.finalidade}:{state_hash}",
            )
            conn.execute(
                """INSERT INTO jornada_oauth_estados
                   (state_hash, finalidade, estudante_id, code_verifier_enc, redirect_uri, escopos, expira_em, origem_hash)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (state_hash, estado.finalidade, estado.estudante_id, cifrado,
                 estado.redirect_uri, estado.escopos, (agora + timedelta(minutes=10)).isoformat(), origem_hash),
            )

    def assinar_estado_navegador(self, state: str, *, finalidade: str) -> str:
        return self._cripto.assinar_estado(state, finalidade=finalidade)

    def consumir_estado_oauth(
        self, state: str, finalidade: FinalidadeOAuth, *, estudante_id: str | None = None,
    ) -> EstadoOAuth | None:
        with self._transacao() as conn:
            if estudante_id is not None:
                self._exigir_conta(conn, estudante_id, exigir_lgpd=True)
            agora = self.agora().isoformat()
            state_hash = _hash(state)
            row = conn.execute(
                """UPDATE jornada_oauth_estados SET consumido_em = ?
                   WHERE state_hash = ? AND finalidade = ? AND estudante_id IS ?
                     AND expira_em > ? AND consumido_em IS NULL
                   RETURNING code_verifier_enc, redirect_uri, escopos""",
                (agora, state_hash, finalidade, estudante_id, agora),
            ).fetchone()
            if row is None:
                return None
            verifier = self._cripto.decifrar(
                row["code_verifier_enc"], estudante_id=estudante_id, finalidade=f"{finalidade}:{state_hash}",
            )
            return EstadoOAuth(finalidade, estudante_id, verifier, row["redirect_uri"], row["escopos"])

    def emitir_troca_google(self, *, sub: str, email: str, nome: str, email_verificado: bool) -> SecretStr:
        if email_verificado is not True:
            raise VinculoGoogleError("Identidade Google exige e-mail verificado.")
        with self._transacao() as conn:
            conta = self._conta(conn, google_sub=sub)
            agora = self.agora()
            instante = agora.isoformat()
            if conta is None:
                conta = self._conta(conn, email=email)
                if conta is None:
                    estudante_id = secrets.token_hex(24)
                    conn.execute(
                        """INSERT INTO jornada_contas
                           (estudante_id, nome, email, google_sub, email_verificado, lgpd_pendente, criado_em, atualizado_em)
                           VALUES (?, ?, ?, ?, 1, 1, ?, ?)""",
                        (estudante_id, nome, email.strip().casefold(), sub, instante, instante),
                    )
                else:
                    if conta.google_sub is not None:
                        raise VinculoGoogleError("Não foi possível vincular a identidade Google.")
                    estudante_id = conta.estudante_id
                    conn.execute(
                        """UPDATE jornada_contas SET google_sub = ?, email_verificado = 1, atualizado_em = ?
                           WHERE estudante_id = ?""",
                        (sub, instante, estudante_id),
                    )
                    if not conta.email_verificado:
                        conn.execute(
                            """UPDATE jornada_contas SET senha_sal = NULL, senha_hash = NULL, lgpd_pendente = 1,
                                      lgpd_versao = NULL, lgpd_aceito_em = NULL, provedor_agenda = 'nenhum', nome = ?,
                                      revisao = revisao + 1, versao_estado = versao_estado + 1
                               WHERE estudante_id = ?""", (nome, estudante_id),
                        )
                        self._invalidar_autenticacao(conn, estudante_id, instante)
                        conn.execute("DELETE FROM jornada_credenciais_escrita WHERE estudante_id = ?", (estudante_id,))
                conta = self._exigir_conta(conn, estudante_id)
            codigo = secrets.token_urlsafe(32)
            conn.execute("DELETE FROM jornada_oauth_trocas WHERE expira_em <= ?", (instante,))
            conn.execute(
                """INSERT INTO jornada_oauth_trocas (codigo_hash, estudante_id, lgpd_pendente, expira_em)
                   VALUES (?, ?, ?, ?)""",
                (_hash(codigo), conta.estudante_id, int(not conta.consentiu_lgpd),
                 (agora + timedelta(seconds=60)).isoformat()),
            )
            return SecretStr(codigo)

    def trocar_codigo_por_sessao(self, codigo: str) -> SessaoJornada | None:
        with self._transacao() as conn:
            agora = self.agora().isoformat()
            row = conn.execute(
                """UPDATE jornada_oauth_trocas SET consumido_em = ?
                   WHERE codigo_hash = ? AND expira_em > ? AND consumido_em IS NULL
                     AND estudante_id NOT IN (SELECT estudante_id FROM jornada_exclusoes_pendentes)
                   RETURNING estudante_id""",
                (agora, _hash(codigo), agora),
            ).fetchone()
            if row is None:
                return None
            return self._criar_sessao(conn, self._exigir_conta(conn, row["estudante_id"]), autenticada=True)

    def salvar_credencial_escrita(self, credencial: CredencialEscrita, *, token_sessao: str | None = None) -> None:
        estudante = credencial.estudante_id
        finalidade = f"agenda_escrita:{credencial.provedor}:{credencial.calendar_id}"
        access = self._cripto.cifrar(credencial.access_token, estudante_id=estudante, finalidade=f"{finalidade}:access")
        refresh = None
        if credencial.refresh_token is not None:
            refresh = self._cripto.cifrar(
                credencial.refresh_token, estudante_id=estudante, finalidade=f"{finalidade}:refresh",
            )
        with self._transacao() as conn:
            self._exigir_conta(conn, estudante, exigir_lgpd=True)
            agora = self.agora().isoformat()
            if token_sessao is not None and not self._sessao_valida(conn, estudante, token_sessao):
                raise ContaIndisponivelError("Sessão válida obrigatória.")
            expira = credencial.expira_em.astimezone(UTC).isoformat() if credencial.expira_em else None
            conn.execute(
                """INSERT INTO jornada_credenciais_escrita VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(estudante_id) DO UPDATE SET provedor = excluded.provedor,
                       calendar_id = excluded.calendar_id, access_token_enc = excluded.access_token_enc,
                       refresh_token_enc = CASE
                           WHEN provedor = excluded.provedor AND calendar_id = excluded.calendar_id AND escopo = excluded.escopo
                           THEN coalesce(excluded.refresh_token_enc, refresh_token_enc)
                           ELSE excluded.refresh_token_enc END,
                       escopo = excluded.escopo, expira_em = excluded.expira_em, atualizado_em = excluded.atualizado_em""",
                (estudante, credencial.provedor, credencial.calendar_id, access, refresh, credencial.escopo, expira, agora),
            )
            conn.execute(
                """UPDATE jornada_contas SET provedor_agenda = ?, atualizado_em = ?, revisao = revisao + 1,
                           versao_estado = versao_estado + 1 WHERE estudante_id = ?""",
                (credencial.provedor, agora, estudante),
            )

    def _montar_credencial_escrita(self, estudante_id: str, row: Mapping[str, Any]) -> CredencialEscrita:
        finalidade = f"agenda_escrita:{row['provedor']}:{row['calendar_id']}"
        access = self._cripto.decifrar(
            row["access_token_enc"], estudante_id=estudante_id, finalidade=f"{finalidade}:access",
        )
        refresh = None
        if row["refresh_token_enc"] is not None:
            refresh = self._cripto.decifrar(
                row["refresh_token_enc"], estudante_id=estudante_id, finalidade=f"{finalidade}:refresh",
            )
        return CredencialEscrita(
            estudante_id, row["provedor"], row["calendar_id"], access, row["escopo"], refresh,
            datetime.fromisoformat(row["expira_em"]) if row["expira_em"] else None,
        )

    def _decifrar_credencial_melhor_esforco(
        self, estudante_id: str, row: Mapping[str, Any] | None,
    ) -> CredencialEscrita | None:
        if row is None:
            return None
        try:
            return self._montar_credencial_escrita(estudante_id, row)
        except (InvalidTag, ValueError, UnicodeDecodeError):
            return None

    def obter_credencial_escrita(self, estudante_id: str) -> CredencialEscrita | None:
        with self._conexao() as conn:
            row = conn.execute(
                """SELECT c.* FROM jornada_credenciais_escrita c JOIN jornada_contas a USING (estudante_id)
                   WHERE c.estudante_id = ? AND a.lgpd_pendente = 0 AND a.lgpd_versao IS NOT NULL
                     AND a.lgpd_aceito_em IS NOT NULL
                     AND c.estudante_id NOT IN (SELECT estudante_id FROM jornada_exclusoes_pendentes)""",
                (estudante_id,),
            ).fetchone()
        if row is None:
            return None
        return self._montar_credencial_escrita(estudante_id, row)

    def obter_credencial_escrita_para_revogacao(self, estudante_id: str) -> CredencialEscrita | None:
        with self._conexao() as conn:
            row = conn.execute(
                "SELECT * FROM jornada_credenciais_escrita WHERE estudante_id = ?", (estudante_id,),
            ).fetchone()
            dados = dict(row) if row is not None else None
        return self._decifrar_credencial_melhor_esforco(estudante_id, dados)

    def obter_credencial_somente_leitura(self, estudante_id: str) -> CredencialAgenda | None:
        with self._conexao() as conn:
            if conn.execute(
                "SELECT 1 FROM estudantes WHERE estudante_id = ? AND agenda_conectada = 1", (estudante_id,),
            ).fetchone() is None:
                return None
            row = conn.execute(
                """SELECT estudante_id, calendar_id, access_token, refresh_token, escopo, expira_em
                   FROM credenciais_agenda WHERE estudante_id = ?""", (estudante_id,),
            ).fetchone()
        return decodificar_credencial_agenda(row) if row is not None else None

    def apagar_credencial_escrita(self, estudante_id: str) -> CredencialEscrita | None:
        with self._transacao() as conn:
            self._exigir_conta(conn, estudante_id, exigir_lgpd=True)
            row = conn.execute(
                "SELECT * FROM jornada_credenciais_escrita WHERE estudante_id = ?", (estudante_id,),
            ).fetchone()
            dados = dict(row) if row is not None else None
            apagada = conn.execute("DELETE FROM jornada_credenciais_escrita WHERE estudante_id = ?", (estudante_id,))
            conn.execute("DELETE FROM jornada_oauth_estados WHERE estudante_id = ?", (estudante_id,))
            if apagada.rowcount:
                conn.execute(
                    """UPDATE jornada_contas SET provedor_agenda = 'nenhum', atualizado_em = ?, revisao = revisao + 1,
                               versao_estado = versao_estado + 1 WHERE estudante_id = ?""",
                    (self.agora().isoformat(), estudante_id),
                )
        return self._decifrar_credencial_melhor_esforco(estudante_id, dados)

    def renovar_credencial_escrita(self, anterior: CredencialEscrita, nova: CredencialEscrita) -> bool:
        estudante = anterior.estudante_id
        finalidade = f"agenda_escrita:{anterior.provedor}:{anterior.calendar_id}"
        with self._transacao() as conn:
            self._exigir_conta(conn, estudante, exigir_lgpd=True)
            row = conn.execute(
                """SELECT access_token_enc, refresh_token_enc FROM jornada_credenciais_escrita
                   WHERE estudante_id = ? AND provedor = ? AND calendar_id = ? AND escopo = ?""",
                (estudante, anterior.provedor, anterior.calendar_id, anterior.escopo),
            ).fetchone()
            if row is None or self._cripto.decifrar(
                row["access_token_enc"], estudante_id=estudante, finalidade=f"{finalidade}:access",
            ) != anterior.access_token:
                return False
            access = self._cripto.cifrar(nova.access_token, estudante_id=estudante, finalidade=f"{finalidade}:access")
            refresh = row["refresh_token_enc"]
            if nova.refresh_token is not None:
                refresh = self._cripto.cifrar(nova.refresh_token, estudante_id=estudante, finalidade=f"{finalidade}:refresh")
            conn.execute(
                """UPDATE jornada_credenciais_escrita SET access_token_enc = ?, refresh_token_enc = ?,
                           escopo = ?, expira_em = ?, atualizado_em = ? WHERE estudante_id = ?""",
                (access, refresh, nova.escopo, nova.expira_em.isoformat(), self.agora().isoformat(), estudante),
            )
            return True

    def salvar_claim(self, claim: ApprovalClaim) -> None:
        if claim.status not in _TRANSICOES_CLAIM:
            raise ValueError("Estado inicial do claim inválido.")
        dados = claim.model_dump(mode="json")
        with self._transacao() as conn:
            self._exigir_conta(conn, claim.estudante_id, exigir_lgpd=True)
            agora = self.agora().isoformat()
            conn.execute(
                "INSERT INTO jornada_claims_escrita VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (claim.claim_id, claim.estudante_id, claim.plano_id, claim.secao, claim.provedor, claim.status,
                 int(claim.aprovacao_humana_explicita), claim.revisao_entrada, claim.digest_agenda,
                 json.dumps(dados["acoes"]), json.dumps(dados["passos"]), int(claim.etag_verificado), agora, agora),
            )

    def obter_claim(self, estudante_id: str, claim_id: str) -> ApprovalClaim | None:
        with self._conexao() as conn:
            row = conn.execute(
                """SELECT c.* FROM jornada_claims_escrita c JOIN jornada_contas a USING (estudante_id)
                   WHERE c.estudante_id = ? AND c.claim_id = ? AND a.lgpd_pendente = 0
                     AND a.lgpd_versao IS NOT NULL AND a.lgpd_aceito_em IS NOT NULL
                     AND c.estudante_id NOT IN (SELECT estudante_id FROM jornada_exclusoes_pendentes)""",
                (estudante_id, claim_id),
            ).fetchone()
        if row is None:
            return None
        dados = dict(row)
        del dados["criado_em"], dados["atualizado_em"]
        dados["acoes"] = json.loads(dados.pop("acoes_json"))
        dados["passos"] = json.loads(dados.pop("passos_json"))
        dados["aprovacao_humana_explicita"] = dados["aprovacao_humana_explicita"] == 1
        dados["etag_verificado"] = bool(dados["etag_verificado"])
        return ApprovalClaim.model_validate(dados)

    def registrar_passo_claim(
        self, estudante_id: str, claim_id: str, passo: PassoEscrita | None, *,
        status_anterior: StatusClaim, status: StatusClaim, etag_verificado: bool,
    ) -> bool:
        if status not in _TRANSICOES_CLAIM.get(status_anterior, ()):
            raise ValueError("Transição do claim inválida.")
        with self._transacao() as conn:
            self._exigir_conta(conn, estudante_id, exigir_lgpd=True)
            resultado = conn.execute(
                """UPDATE jornada_claims_escrita
                   SET passos_json = CASE WHEN ? IS NULL THEN passos_json ELSE json_insert(passos_json, '$[#]', json(?)) END,
                       status = ?, etag_verificado = ?, atualizado_em = ?
                   WHERE estudante_id = ? AND claim_id = ? AND status = ?
                     AND ((? IS NULL AND json_array_length(acoes_json) = 0)
                          OR EXISTS (SELECT 1 FROM json_each(acoes_json) WHERE value ->> 'acao_id' = ?))""",
                (passo.acao_id if passo else None, passo.model_dump_json() if passo else None,
                 status, int(etag_verificado), self.agora().isoformat(), estudante_id, claim_id, status_anterior,
                 passo.acao_id if passo else None, passo.acao_id if passo else None),
            )
            return resultado.rowcount == 1

    @staticmethod
    def _invalidar_autenticacao(conn: sqlite3.Connection, estudante_id: str, agora: str) -> None:
        conn.execute(
            "UPDATE jornada_sessoes SET revogada_em = ? WHERE estudante_id = ? AND revogada_em IS NULL",
            (agora, estudante_id),
        )
        conn.execute("DELETE FROM jornada_oauth_estados WHERE estudante_id = ?", (estudante_id,))
        conn.execute("DELETE FROM jornada_oauth_trocas WHERE estudante_id = ?", (estudante_id,))

    def tem_exclusao_material_pendente(self, estudante_id: str, material_id: str) -> bool:
        with self._conexao() as conn:
            return conn.execute(
                "SELECT 1 FROM jornada_exclusoes_materiais_pendentes WHERE estudante_id = ? AND material_id = ?",
                (estudante_id, material_id),
            ).fetchone() is not None

    def concluir_exclusao_material_pendente(self, estudante_id: str, material_id: str) -> None:
        with self._transacao() as conn:
            conn.execute(
                "DELETE FROM jornada_exclusoes_materiais_pendentes WHERE estudante_id = ? AND material_id = ?",
                (estudante_id, material_id),
            )

    def listar_exclusoes_materiais_pendentes(self, estudante_id: str | None = None) -> list[tuple[str, str]]:
        with self._conexao() as conn:
            if estudante_id is not None:
                rows = conn.execute(
                    "SELECT estudante_id, material_id FROM jornada_exclusoes_materiais_pendentes "
                    "WHERE estudante_id = ? ORDER BY 1, 2",
                    (estudante_id,),
                )
            else:
                rows = conn.execute(
                    "SELECT estudante_id, material_id FROM jornada_exclusoes_materiais_pendentes ORDER BY 1, 2",
                )
            return [(row[0], row[1]) for row in rows]

    def retomar_exclusoes_materiais_pendentes(
        self, *, repo_vetorial: RepositorioMateriaisPgvector | None = None, estudante_id: str | None = None,
    ) -> None:
        pendentes = self.listar_exclusoes_materiais_pendentes(estudante_id)
        if not pendentes:
            return
        if repo_vetorial is None and settings.database_url.strip():
            repo_vetorial = repositorio_materiais.criar_repositorio_materiais()
        erros = []
        for titular_id, material_id in pendentes:
            try:
                if repo_vetorial is not None:
                    repo_vetorial.desvincular_material(titular_id, material_id)
                self.concluir_exclusao_material_pendente(titular_id, material_id)
            except Exception as erro:
                erros.append(erro)
        if erros:
            raise ExceptionGroup("Ainda há exclusões de materiais pendentes.", erros)

    def remover_extracao_falha(self, estudante_id: str, extracao_id: str) -> bool:
        with self._transacao() as conn:
            ext = conn.execute(
                "DELETE FROM jornada_extracoes WHERE estudante_id = ? AND extracao_id = ?",
                (estudante_id, extracao_id),
            )
            arq = conn.execute(
                "DELETE FROM jornada_arquivos WHERE estudante_id = ? AND arquivo_id = ?",
                (estudante_id, extracao_id),
            )
            removido = bool(ext.rowcount or arq.rowcount)
            if removido:
                conn.execute(
                    "UPDATE jornada_contas SET versao_estado = versao_estado + 1, atualizado_em = ? WHERE estudante_id = ?",
                    (self.agora().isoformat(), estudante_id),
                )
            return removido

    def listar_exclusoes_pendentes(self) -> list[str]:
        with self._conexao() as conn:
            return [row[0] for row in conn.execute("SELECT estudante_id FROM jornada_exclusoes_pendentes ORDER BY 1")]

    def retomar_exclusoes_pendentes(
        self, *, armazenamento: ArmazenamentoArquivos | None = None,
        repo_vetorial: RepositorioMateriaisPgvector | None = None, apagar: Callable[[str], object] | None = None,
    ) -> None:
        erros = []
        for estudante_id in self.listar_exclusoes_pendentes():
            try:
                if apagar is None:
                    self.apagar_conta_completa(estudante_id, armazenamento=armazenamento, repo_vetorial=repo_vetorial)
                else:
                    apagar(estudante_id)
            except Exception as erro:
                erros.append(erro)
        try:
            self.retomar_exclusoes_materiais_pendentes(repo_vetorial=repo_vetorial)
        except ExceptionGroup as grupo:
            erros.extend(grupo.exceptions)
        if erros:
            raise ExceptionGroup("Ainda há exclusões pendentes.", erros)

    def apagar_conta_completa(
        self, estudante_id: str, *, armazenamento: ArmazenamentoArquivos | None = None,
        repo_vetorial: RepositorioMateriaisPgvector | None = None,
        remover_paginas: Callable[[str], int] | None = None,
        repo_estudante: RepositorioEstudante | None = None,
        token_sessao: str | None = None, senha_validada: str | bytes | None = None,
        antes_da_limpeza: Callable[[], None] | None = None,
        idade_maxima: timedelta | None = None,
    ) -> DadosExcluidos:
        """Retira o acesso e mantém o registro de exclusão até todos os armazenamentos concluírem."""
        if not estudante_id:
            raise ValueError("Identificador do estudante obrigatório.")
        armazenamento = armazenamento if armazenamento is not None else ArmazenamentoArquivos()
        if repo_vetorial is None and settings.database_url.strip():
            repo_vetorial = repositorio_materiais.criar_repositorio_materiais()
        with self._transacao() as conn:
            if token_sessao is not None and not self._sessao_valida(conn, estudante_id, token_sessao):
                raise ContaIndisponivelError("Sessão inválida para exclusão.")
            if senha_validada is not None and self._exigir_conta(conn, estudante_id).senha_hash != senha_validada:
                raise ContaIndisponivelError("Credencial local indisponível.")
            if idade_maxima is not None:
                if self._exigir_conta(conn, estudante_id).senha_hash is not None:
                    raise ReautenticacaoNecessaria
                row = conn.execute(
                    "SELECT autenticado_em FROM jornada_sessoes WHERE estudante_id = ? AND token_hash = ?",
                    (estudante_id, _hash(token_sessao)) if token_sessao else (estudante_id, None),
                ).fetchone()
                instante = datetime.fromisoformat(row[0]) if row and row[0] else None
                if instante is None or not timedelta(0) <= self.agora() - instante <= idade_maxima:
                    raise ReautenticacaoGoogleNecessaria
            conn.execute("INSERT OR IGNORE INTO jornada_exclusoes_pendentes VALUES (?)", (estudante_id,))
            self._invalidar_autenticacao(conn, estudante_id, self.agora().isoformat())
        if antes_da_limpeza is not None:
            antes_da_limpeza()
        if remover_paginas is not None:
            remover_paginas(estudante_id)
        armazenamento.apagar_tudo_estudante(estudante_id)
        colecao = repo_vetorial.excluir_estudante(estudante_id) if repo_vetorial is not None else False
        chamadas = rastreio.expurgar_estudante(estudante_id)
        linhas = 0
        if repo_estudante is not None and (self.db_path == ":memory:" or self.db_path != getattr(repo_estudante, "db_path", None)):
            linhas = repo_estudante.excluir_estudante(estudante_id)
        with self._transacao() as conn:
            conn.execute("DELETE FROM jornada_contas WHERE estudante_id = ?", (estudante_id,))
            # Alguns registros históricos foram criados sem a FK do perfil.
            for tabela in (*TABELAS_DO_ESTUDANTE, "materiais_documento", "sessoes", "contas"):
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (tabela,)).fetchone():
                    removidas = conn.execute(f"DELETE FROM {tabela} WHERE estudante_id = ?", (estudante_id,)).rowcount
                    if tabela not in ("sessoes", "contas"):
                        linhas += removidas
            conn.execute("DELETE FROM jornada_exclusoes_pendentes WHERE estudante_id = ?", (estudante_id,))
        return DadosExcluidos(linhas, colecao, chamadas)
