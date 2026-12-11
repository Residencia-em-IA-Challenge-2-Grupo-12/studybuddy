"""Persistência Postgres para contas, sessões, OAuth e escrita na agenda da Jornada."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import psycopg
from cryptography.exceptions import InvalidTag
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import SecretStr

from app.modules.conta.dominio import ContaIndisponivelError
from app.core.config import settings
from app.modules.agenda_escrita.contratos import ApprovalClaim, PassoEscrita, StatusClaim
from app.modules.agenda_escrita.write_gate import WriteGateError
from app.modules.estudante.modelos import CredencialAgenda, PerfilEstudante
from app.modules.estudante.repositorio_pg import decodificar_credencial_agenda

from .criptografia import CriptografiaCredenciais
from .repositorio import (
    ContaJornada, CredencialEscrita, EstadoOAuth, FinalidadeOAuth,
    LimiteEstadoOAuthError, SessaoAutenticada, SessaoJornada, VinculoGoogleError,
    _hash, _LIMITE_ESTADOS_POR_ORIGEM, _MAX_ESTADOS_GLOBAIS, _TRANSICOES_CLAIM,
)
from .travas_pg import definir_titular, travar_agenda, travar_conta

_SESSAO_VALIDA = "expira_em::timestamptz > %s AND revogada_em IS NULL"
_ENCERRAR_CLAIMS_ATIVOS = """
    UPDATE app.jornada_claims_escrita
    SET status = CASE
            WHEN EXISTS (
                SELECT 1 FROM jsonb_array_elements(passos_json) p
                WHERE p ->> 'status' = 'sincronizado'
            ) THEN 'falha_parcial'
            ELSE 'erro'
        END,
        atualizado_em = %s
    WHERE estudante_id = %s AND status IN ('pendente', 'enviado')
"""


def conflito_email(erro: UniqueViolation) -> bool:
    return erro.diag.constraint_name == "contas_email_key"


class RepositorioJornadaPostgres:
    def __init__(self, database_url: str, *, agora: Callable[[], datetime] = lambda: datetime.now(UTC)):
        self.db_path = database_url.strip()
        self._agora = agora
        self._cripto = CriptografiaCredenciais(postgres=True)

    def agora(self) -> datetime:
        return self._agora().astimezone(UTC)

    def conexao(self):
        return psycopg.connect(self.db_path, autocommit=True, row_factory=dict_row, connect_timeout=3)

    @contextmanager
    def leitura(self, estudante_id: str):
        with self.conexao() as conn, conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            definir_titular(conn, estudante_id)
            yield conn

    @contextmanager
    def escrita(self, estudante_id: str, *, exigir_lgpd: bool = False, token: str | None = None):
        with self.conexao() as conn, conn.transaction():
            if travar_conta(conn, estudante_id).fetchone() is None:
                raise ContaIndisponivelError("Conta indisponível.")
            conta = self._conta(conn, estudante_id=estudante_id)
            if exigir_lgpd and not conta.consentiu_lgpd:
                raise ContaIndisponivelError("Consentimento LGPD obrigatório.")
            if token is not None and self.sessao_na_conexao(conn, token, estudante_id) is None:
                raise ContaIndisponivelError("Sessão indisponível.")
            definir_titular(conn, estudante_id)
            yield conn, conta

    def trava_agenda(self, estudante_id: str):
        return travar_agenda(self.db_path, estudante_id)

    def avancar_estado(self, conn, estudante_id: str) -> None:
        conn.execute(
            """UPDATE app.contas SET versao_estado = versao_estado + 1, atualizado_em = %s
               WHERE estudante_id = %s""",
            (self.agora().isoformat(), estudante_id),
        )

    @staticmethod
    def _montar_conta(row) -> ContaJornada:
        dados = dict(row)
        dados.pop("autenticado_em", None)
        dados["lgpd_versao"] = dados.pop("termo_versao")
        dados["lgpd_aceito_em"] = dados.pop("consentido_em")
        return ContaJornada(**dados)

    @classmethod
    def _conta(cls, conn, *, estudante_id=None, email=None, google_sub=None) -> ContaJornada | None:
        if estudante_id is not None:
            coluna, valor = "estudante_id", estudante_id
        elif email is not None:
            coluna, valor = "email", email.strip().casefold()
        else:
            coluna, valor = "google_sub", google_sub
        row = conn.execute(f"SELECT * FROM app.contas WHERE {coluna} = %s AND deletando_em IS NULL", (valor,)).fetchone()
        return cls._montar_conta(row) if row else None

    def obter_conta(self, estudante_id: str) -> ContaJornada | None:
        with self.conexao() as conn:
            return self._conta(conn, estudante_id=estudante_id)

    def obter_conta_por_email(self, email: str) -> ContaJornada | None:
        with self.conexao() as conn:
            return self._conta(conn, email=email)

    @staticmethod
    def garantir_estudante(conn, estudante_id: str, nome: str, agora: str) -> None:
        perfil = PerfilEstudante(estudante_id=estudante_id, nome=nome)
        conn.execute(
            """INSERT INTO app.estudantes (
                   estudante_id, nome, cronotipo, sono_inicio, sono_fim, refeicao_cafe,
                   refeicao_almoco, refeicao_jantar, atualizado_em
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (estudante_id) DO NOTHING""",
            (estudante_id, nome, perfil.cronotipo, perfil.sono.inicio.isoformat(timespec="minutes"),
             perfil.sono.fim.isoformat(timespec="minutes"), perfil.refeicoes.cafe.isoformat(timespec="minutes"),
             perfil.refeicoes.almoco.isoformat(timespec="minutes"), perfil.refeicoes.jantar.isoformat(timespec="minutes"),
             agora),
        )

    def _inserir_conta(self, conn, estudante_id, nome, email, *, senha_sal, senha_hash, lgpd_versao) -> ContaJornada:
        if not lgpd_versao.strip():
            raise ValueError("Versão do termo LGPD obrigatória.")
        if not isinstance(senha_hash, str) or not senha_hash.startswith("scrypt$"):
            raise ValueError("Use o formato textual scrypt para a senha.")
        agora = self.agora().isoformat()
        row = conn.execute(
            """INSERT INTO app.contas (
                   estudante_id, nome, email, senha_sal, senha_hash, termo_versao, consentido_em, criado_em, atualizado_em
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
            (estudante_id, nome, email.strip().casefold(), senha_sal or None, senha_hash, lgpd_versao, agora, agora, agora),
        ).fetchone()
        definir_titular(conn, estudante_id)
        self.garantir_estudante(conn, estudante_id, nome, agora)
        return self._montar_conta(row)

    def criar_conta(self, estudante_id, nome, email, *, senha_sal, senha_hash, lgpd_versao) -> ContaJornada:
        with self.conexao() as conn, conn.transaction():
            return self._inserir_conta(
                conn, estudante_id, nome, email, senha_sal=senha_sal, senha_hash=senha_hash, lgpd_versao=lgpd_versao,
            )

    def cadastrar_com_sessao(self, estudante_id, nome, email, *, senha_sal, senha_hash, lgpd_versao, horas) -> SessaoJornada:
        with self.conexao() as conn, conn.transaction():
            conta = self._inserir_conta(
                conn, estudante_id, nome, email, senha_sal=senha_sal, senha_hash=senha_hash, lgpd_versao=lgpd_versao,
            )
            return self._criar_sessao(conn, conta, autenticada=True, horas=horas)

    def aceitar_lgpd(self, estudante_id: str, versao: str, *, token: str | None = None) -> ContaJornada:
        if not versao.strip():
            raise ValueError("Versão do termo LGPD obrigatória.")
        with self.escrita(estudante_id, token=token) as (conn, atual):
            if atual.consentiu_lgpd and atual.lgpd_versao == versao:
                return atual
            agora = self.agora().isoformat()
            row = conn.execute(
                """UPDATE app.contas SET termo_versao = %s, consentido_em = %s, lgpd_pendente = false,
                       consentimento_revogado_em = NULL, atualizado_em = %s, versao_estado = versao_estado + 1
                   WHERE estudante_id = %s RETURNING *""",
                (versao, agora, agora, estudante_id),
            ).fetchone()
            return self._montar_conta(row)

    def revogar_lgpd(self, estudante_id: str, *, token: str | None = None) -> ContaJornada:
        with self.escrita(estudante_id, token=token) as (conn, atual):
            agora = self.agora().isoformat()
            revogado_em = atual.consentimento_revogado_em or agora
            row = conn.execute(
                """UPDATE app.contas
                   SET lgpd_pendente = true, consentimento_revogado_em = %s,
                       atualizado_em = %s, versao_estado = versao_estado + 1
                   WHERE estudante_id = %s RETURNING *""",
                (revogado_em, agora, estudante_id),
            ).fetchone()
            return self._montar_conta(row)

    def atualizar_perfil(
        self,
        estudante_id: str,
        *,
        nome: str | None = None,
        email: str | None = None,
        senha_hash: str | None = None,
    ) -> ContaJornada:
        if senha_hash is not None and not senha_hash.startswith("scrypt$"):
            raise ValueError("Use o formato textual scrypt para a senha.")
        with self.escrita(estudante_id) as (conn, atual):
            novo_nome = atual.nome if nome is None else nome
            novo_email = atual.email if email is None else email.strip().casefold()
            verificado = False if novo_email != atual.email else atual.email_verificado
            novo_sal = atual.senha_sal if senha_hash is None else None
            novo_hash = atual.senha_hash if senha_hash is None else senha_hash
            agora = self.agora().isoformat()
            row = conn.execute(
                """UPDATE app.contas
                   SET nome = %s, email = %s, email_verificado = %s, senha_sal = %s, senha_hash = %s,
                       atualizado_em = %s, versao_estado = versao_estado + 1
                   WHERE estudante_id = %s RETURNING *""",
                (novo_nome, novo_email, verificado, novo_sal, novo_hash, agora, estudante_id),
            ).fetchone()
            if nome is not None:
                conn.execute(
                    "UPDATE app.estudantes SET nome = %s, atualizado_em = %s WHERE estudante_id = %s",
                    (novo_nome, agora, estudante_id),
                )
            return self._montar_conta(row)

    def _criar_sessao(self, conn, conta: ContaJornada, *, autenticada: bool, horas: float | None = None) -> SessaoJornada:
        token = secrets.token_urlsafe(32)
        agora = self.agora()
        expira_em = agora + timedelta(hours=settings.sessao_ttl_horas if horas is None else horas)
        conn.execute(
            """INSERT INTO app.sessoes (token_hash, estudante_id, criado_em, expira_em, autenticado_em)
               VALUES (%s, %s, %s, %s, %s)""",
            (_hash(token), conta.estudante_id, agora.isoformat(), expira_em.isoformat(),
             agora.isoformat() if autenticada else None),
        )
        return SessaoJornada(conta.estudante_id, SecretStr(token), expira_em, not conta.consentiu_lgpd)

    def criar_sessao(self, estudante_id, *, senha_validada=None, horas=None) -> SessaoJornada:
        with self.escrita(estudante_id) as (conn, conta):
            if senha_validada is not None and conta.senha_hash != senha_validada:
                raise ContaIndisponivelError("Credencial local indisponível.")
            sessao = self._criar_sessao(conn, conta, autenticada=senha_validada is not None, horas=horas)
            self.avancar_estado(conn, estudante_id)
            return sessao

    def sessao_na_conexao(self, conn, token: str, estudante_id: str | None = None) -> SessaoAutenticada | None:
        filtro = " AND s.estudante_id = %s" if estudante_id is not None else ""
        params = (_hash(token), self.agora()) + ((estudante_id,) if estudante_id is not None else ())
        row = conn.execute(
            f"""SELECT a.*, s.autenticado_em FROM app.contas a JOIN app.sessoes s USING (estudante_id)
                WHERE s.token_hash = %s AND a.deletando_em IS NULL AND {_SESSAO_VALIDA}{filtro}""", params,
        ).fetchone()
        if row is None:
            return None
        instante = row["autenticado_em"]
        return SessaoAutenticada(self._montar_conta(row), datetime.fromisoformat(instante) if instante else None)

    def resolver_sessao(self, token: str) -> SessaoAutenticada | None:
        with self.conexao() as conn:
            return self.sessao_na_conexao(conn, token)

    def autenticar_sessao(self, token: str, *, exigir_lgpd: bool = False) -> ContaJornada | None:
        sessao = self.resolver_sessao(token)
        if sessao and (not exigir_lgpd or sessao.conta.consentiu_lgpd):
            return sessao.conta
        return None

    def revogar_sessao(self, token: str) -> None:
        sessao = self.resolver_sessao(token)
        if sessao is None:
            return
        estudante_id = sessao.conta.estudante_id
        try:
            with self.escrita(estudante_id) as (conn, _):
                atualizado = conn.execute(
                    """UPDATE app.sessoes SET revogada_em = %s
                       WHERE estudante_id = %s AND token_hash = %s AND revogada_em IS NULL""",
                    (self.agora().isoformat(), estudante_id, _hash(token)),
                )
                if atualizado.rowcount:
                    self.avancar_estado(conn, estudante_id)
        except ContaIndisponivelError:
            return

    def assinar_estado_navegador(self, state: str, *, finalidade: str) -> str:
        return self._cripto.assinar_estado(state, finalidade=finalidade)

    def salvar_estado_oauth(
        self, state: str, estado: EstadoOAuth, *, cliente: str | None = None, token_sessao: str | None = None,
    ) -> None:
        estudante_id = estado.estudante_id
        state_hash = _hash(state)
        cf = self._cripto.cifrar(
            estado.code_verifier, estudante_id=estudante_id, finalidade=f"{estado.finalidade}:{state_hash}",
        )
        agora = self.agora()
        valores = (state_hash, cf, estado.redirect_uri, estado.escopos, agora, agora + timedelta(minutes=10))
        if estado.finalidade == "login_google":
            if estudante_id is not None:
                raise ValueError("Estado anônimo de login exige ausência de estudante.")
            origem = _hash(f"origem:{cliente or 'padrao'}")
            with self.conexao() as conn, conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('studybuddy:jornada-oauth-login', 0))")
                conn.execute("DELETE FROM app.jornada_oauth_login_estados WHERE expira_em <= %s", (agora,))
                limites = conn.execute(
                    """SELECT count(*) AS total, count(*) FILTER (WHERE origem_hash = %s) AS origem
                       FROM app.jornada_oauth_login_estados""", (origem,),
                ).fetchone()
                if limites["origem"] >= _LIMITE_ESTADOS_POR_ORIGEM:
                    raise LimiteEstadoOAuthError("Limite de autorizações OAuth atingido.")
                if limites["total"] >= _MAX_ESTADOS_GLOBAIS:
                    conn.execute(
                        """DELETE FROM app.jornada_oauth_login_estados WHERE state_hash IN (
                               SELECT state_hash FROM app.jornada_oauth_login_estados
                               ORDER BY expira_em, state_hash LIMIT %s
                           )""", (limites["total"] - _MAX_ESTADOS_GLOBAIS + 1,),
                    )
                conn.execute(
                    """INSERT INTO app.jornada_oauth_login_estados (
                           state_hash, code_verifier_enc, redirect_uri, escopos, criado_em, expira_em, origem_hash
                       ) VALUES (%s, %s, %s, %s, %s, %s, %s)""", valores + (origem,),
                )
            return

        if estudante_id is None:
            raise ValueError("O estado da agenda exige um estudante.")
        with self.escrita(estudante_id, exigir_lgpd=True, token=token_sessao) as (conn, _):
            conn.execute(
                "DELETE FROM app.jornada_oauth_agenda_estados WHERE estudante_id = %s AND expira_em <= %s",
                (estudante_id, agora),
            )
            ativos = conn.execute(
                """SELECT count(*) AS total FROM app.jornada_oauth_agenda_estados
                   WHERE estudante_id = %s AND finalidade = %s""", (estudante_id, estado.finalidade),
            ).fetchone()
            if ativos["total"] >= _LIMITE_ESTADOS_POR_ORIGEM:
                raise LimiteEstadoOAuthError("Limite de autorizações OAuth atingido.")
            conn.execute(
                """INSERT INTO app.jornada_oauth_agenda_estados (
                       state_hash, code_verifier_enc, redirect_uri, escopos, criado_em, expira_em, estudante_id, finalidade
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""", valores + (estudante_id, estado.finalidade),
            )
            self.avancar_estado(conn, estudante_id)

    def consumir_estado_oauth(
        self, state: str, finalidade: FinalidadeOAuth, *, estudante_id: str | None = None, token_sessao: str | None = None,
    ) -> EstadoOAuth | None:
        state_hash = _hash(state)
        agora = self.agora()

        def consumir(conn, tabela, filtro="", params=()):
            row = conn.execute(
                f"""UPDATE app.{tabela} SET consumido_em = %s
                    WHERE state_hash = %s AND expira_em > %s AND consumido_em IS NULL {filtro}
                    RETURNING code_verifier_enc, redirect_uri, escopos""", (agora, state_hash, agora, *params),
            ).fetchone()
            if row is None:
                return None
            verifier = self._cripto.decifrar(
                row["code_verifier_enc"], estudante_id=estudante_id, finalidade=f"{finalidade}:{state_hash}",
            )
            return EstadoOAuth(finalidade, estudante_id, verifier, row["redirect_uri"], row["escopos"])

        if finalidade == "login_google" and estudante_id is None:
            with self.conexao() as conn, conn.transaction():
                return consumir(conn, "jornada_oauth_login_estados")
        if finalidade == "login_google" or estudante_id is None:
            return None
        with self.escrita(estudante_id, exigir_lgpd=True, token=token_sessao) as (conn, _):
            estado = consumir(
                conn, "jornada_oauth_agenda_estados", "AND estudante_id = %s AND finalidade = %s",
                (estudante_id, finalidade),
            )
            if estado is not None:
                self.avancar_estado(conn, estudante_id)
            return estado

    def emitir_troca_google(self, *, sub: str, email: str, nome: str, email_verificado: bool) -> SecretStr:
        if email_verificado is not True:
            raise VinculoGoogleError("Identidade Google exige e-mail verificado.")
        email = email.strip().casefold()
        try:
            with self.conexao() as conn, conn.transaction():
                conta = self._conta(conn, google_sub=sub) or self._conta(conn, email=email)
                if conta is None:
                    agora = self.agora().isoformat()
                    row = conn.execute(
                        """INSERT INTO app.contas (
                               estudante_id, nome, email, google_sub, email_verificado, lgpd_pendente, criado_em, atualizado_em
                           ) VALUES (%s, %s, %s, %s, true, true, %s, %s) ON CONFLICT DO NOTHING RETURNING *""",
                        (secrets.token_hex(24), nome, email, sub, agora, agora),
                    ).fetchone()
                    if row is not None:
                        nova = self._montar_conta(row)
                        definir_titular(conn, nova.estudante_id)
                        self.garantir_estudante(conn, nova.estudante_id, nome, agora)
                        return self._emitir_troca(conn, nova)
                    conta = self._conta(conn, google_sub=sub) or self._conta(conn, email=email)
            if conta is None:
                raise VinculoGoogleError("Não foi possível vincular a identidade Google.")
            if conta.google_sub == sub:
                with self.escrita(conta.estudante_id) as (conn, atual):
                    if atual.google_sub != sub:
                        raise VinculoGoogleError("Não foi possível vincular a identidade Google.")
                    return self._emitir_troca(conn, atual)
            with self.trava_agenda(conta.estudante_id), self.escrita(conta.estudante_id) as (conn, atual):
                if atual.google_sub == sub:
                    return self._emitir_troca(conn, atual)
                if atual.google_sub is not None or atual.email != email:
                    raise VinculoGoogleError("Não foi possível vincular a identidade Google.")
                conn.execute(
                    "UPDATE app.contas SET google_sub = %s, email_verificado = true WHERE estudante_id = %s",
                    (sub, conta.estudante_id),
                )
                if not atual.email_verificado:
                    self._invalidar_autenticacao(conn, conta.estudante_id, nome)
                return self._emitir_troca(conn, self._conta(conn, estudante_id=conta.estudante_id))
        except (ContaIndisponivelError, WriteGateError):
            raise VinculoGoogleError("Não foi possível vincular a identidade Google.") from None
        except UniqueViolation as erro:
            if erro.diag.constraint_name != "ux_app_contas_google_sub":
                raise
            raise VinculoGoogleError("Não foi possível vincular a identidade Google.") from None

    def _invalidar_autenticacao(self, conn, estudante_id, nome):
        conn.execute(
            """UPDATE app.contas SET senha_hash = NULL, lgpd_pendente = true, termo_versao = NULL,
                   consentido_em = NULL, provedor_agenda = 'nenhum', nome = %s, revisao = revisao + 1
               WHERE estudante_id = %s""", (nome, estudante_id),
        )
        conn.execute("DELETE FROM app.sessoes WHERE estudante_id = %s", (estudante_id,))
        conn.execute("DELETE FROM app.jornada_oauth_trocas WHERE estudante_id = %s", (estudante_id,))
        conn.execute("DELETE FROM app.jornada_oauth_agenda_estados WHERE estudante_id = %s", (estudante_id,))
        conn.execute("DELETE FROM app.jornada_credenciais_escrita WHERE estudante_id = %s", (estudante_id,))
        conn.execute("DELETE FROM app.credenciais_agenda WHERE estudante_id = %s", (estudante_id,))
        conn.execute("UPDATE app.estudantes SET agenda_conectada = 0 WHERE estudante_id = %s", (estudante_id,))

    def _emitir_troca(self, conn, conta: ContaJornada) -> SecretStr:
        agora = self.agora()
        estudante_id = conta.estudante_id
        codigo = secrets.token_urlsafe(32)
        conn.execute(
            "DELETE FROM app.jornada_oauth_trocas WHERE estudante_id = %s AND expira_em <= %s",
            (estudante_id, agora),
        )
        conn.execute(
            """INSERT INTO app.jornada_oauth_trocas (codigo_hash, estudante_id, lgpd_pendente, expira_em)
               VALUES (%s, %s, %s, %s)""",
            (_hash(codigo), estudante_id, not conta.consentiu_lgpd, agora + timedelta(seconds=60)),
        )
        self.avancar_estado(conn, estudante_id)
        return SecretStr(codigo)

    def trocar_codigo_por_sessao(self, codigo: str) -> SessaoJornada | None:
        codigo_hash = _hash(codigo)
        with self.conexao() as conn:
            row = conn.execute(
                "SELECT estudante_id FROM app.jornada_oauth_trocas WHERE codigo_hash = %s", (codigo_hash,),
            ).fetchone()
        if row is None:
            return None
        estudante_id = row["estudante_id"]
        try:
            with self.escrita(estudante_id) as (conn, conta):
                agora = self.agora()
                row = conn.execute(
                    """UPDATE app.jornada_oauth_trocas SET consumido_em = %s
                       WHERE estudante_id = %s AND codigo_hash = %s AND expira_em > %s AND consumido_em IS NULL
                       RETURNING estudante_id""", (agora, estudante_id, codigo_hash, agora),
                ).fetchone()
                if row is None:
                    return None
                sessao = self._criar_sessao(conn, conta, autenticada=True)
                self.avancar_estado(conn, estudante_id)
                return sessao
        except ContaIndisponivelError:
            return None

    def _cifrar_token(self, credencial: CredencialEscrita, tipo: str, token: SecretStr | None) -> bytes | None:
        if token is None:
            return None
        return self._cripto.cifrar(
            token, estudante_id=credencial.estudante_id,
            finalidade=f"agenda_escrita:{credencial.provedor}:{credencial.calendar_id}:{tipo}",
        )

    def ler_credencial_escrita(self, conn, estudante_id: str) -> CredencialEscrita | None:
        row = conn.execute(
            "SELECT * FROM app.jornada_credenciais_escrita WHERE estudante_id = %s", (estudante_id,),
        ).fetchone()
        if row is None:
            return None
        finalidade = f"agenda_escrita:{row['provedor']}:{row['calendar_id']}"
        acesso = self._cripto.decifrar(row["access_token_enc"], estudante_id=estudante_id, finalidade=f"{finalidade}:access")
        refresh = row["refresh_token_enc"]
        return CredencialEscrita(
            estudante_id, row["provedor"], row["calendar_id"], acesso, row["escopo"],
            self._cripto.decifrar(refresh, estudante_id=estudante_id, finalidade=f"{finalidade}:refresh") if refresh else None,
            row["expira_em"],
        )

    def obter_credencial_escrita(self, estudante_id: str) -> CredencialEscrita | None:
        with self.leitura(estudante_id) as conn:
            conta = self._conta(conn, estudante_id=estudante_id)
            return self.ler_credencial_escrita(conn, estudante_id) if conta and conta.consentiu_lgpd else None

    def obter_credencial_somente_leitura(self, estudante_id: str) -> CredencialAgenda | None:
        with self.leitura(estudante_id) as conn:
            row = conn.execute(
                """SELECT c.* FROM app.credenciais_agenda c JOIN app.estudantes e USING (estudante_id)
                   WHERE c.estudante_id = %s AND e.agenda_conectada = 1""", (estudante_id,),
            ).fetchone()
            return decodificar_credencial_agenda(row) if row else None

    def salvar_credencial_escrita(self, credencial: CredencialEscrita, *, token_sessao: str | None = None) -> None:
        estudante_id = credencial.estudante_id
        access = self._cifrar_token(credencial, "access", credencial.access_token)
        refresh = self._cifrar_token(credencial, "refresh", credencial.refresh_token)
        with self.escrita(estudante_id, exigir_lgpd=True, token=token_sessao) as (conn, _):
            conn.execute(
                """INSERT INTO app.jornada_credenciais_escrita AS antiga
                   (estudante_id, provedor, calendar_id, access_token_enc, refresh_token_enc, escopo, expira_em, atualizado_em)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (estudante_id) DO UPDATE SET provedor = excluded.provedor,
                       calendar_id = excluded.calendar_id, access_token_enc = excluded.access_token_enc,
                       refresh_token_enc = CASE WHEN (antiga.provedor, antiga.calendar_id, antiga.escopo) =
                           (excluded.provedor, excluded.calendar_id, excluded.escopo)
                           THEN coalesce(excluded.refresh_token_enc, antiga.refresh_token_enc)
                           ELSE excluded.refresh_token_enc END,
                       escopo = excluded.escopo, expira_em = excluded.expira_em, atualizado_em = excluded.atualizado_em""",
                (estudante_id, credencial.provedor, credencial.calendar_id, access, refresh, credencial.escopo,
                 credencial.expira_em, self.agora()),
            )
            self._trocar_provedor(conn, estudante_id, credencial.provedor)

    def _trocar_provedor(self, conn, estudante_id, provedor):
        conn.execute(
            """UPDATE app.contas SET provedor_agenda = %s, atualizado_em = %s, revisao = revisao + 1,
                   versao_estado = versao_estado + 1 WHERE estudante_id = %s""",
            (provedor, self.agora().isoformat(), estudante_id),
        )

    def apagar_credencial_escrita(self, estudante_id: str, *, token_sessao: str | None = None) -> CredencialEscrita | None:
        with self.escrita(estudante_id, exigir_lgpd=True, token=token_sessao) as (conn, _):
            try:
                credencial = self.ler_credencial_escrita(conn, estudante_id)
            except (InvalidTag, ValueError):
                credencial = None
            apagada = conn.execute("DELETE FROM app.jornada_credenciais_escrita WHERE estudante_id = %s", (estudante_id,))
            estados = conn.execute("DELETE FROM app.jornada_oauth_agenda_estados WHERE estudante_id = %s", (estudante_id,))
            if apagada.rowcount:
                self._trocar_provedor(conn, estudante_id, "nenhum")
            elif estados.rowcount:
                self.avancar_estado(conn, estudante_id)
            return credencial

    def renovar_credencial_escrita(
        self, anterior: CredencialEscrita, nova: CredencialEscrita, *, token_sessao: str | None = None,
    ) -> bool:
        estudante_id = anterior.estudante_id
        with self.escrita(estudante_id, exigir_lgpd=True, token=token_sessao) as (conn, _):
            if self.ler_credencial_escrita(conn, estudante_id) != anterior:
                return False
            conn.execute(
                """UPDATE app.jornada_credenciais_escrita SET access_token_enc = %s,
                       refresh_token_enc = coalesce(%s, refresh_token_enc), escopo = %s, expira_em = %s, atualizado_em = %s
                   WHERE estudante_id = %s""",
                (self._cifrar_token(nova, "access", nova.access_token), self._cifrar_token(nova, "refresh", nova.refresh_token),
                 nova.escopo, nova.expira_em, self.agora(), estudante_id),
            )
            self.avancar_estado(conn, estudante_id)
            return True

    def ler_arquivo(self, estudante_id: str, arquivo_id: str) -> bytes | None:
        with self.leitura(estudante_id) as conn:
            row = conn.execute(
                "SELECT conteudo FROM app.jornada_arquivos WHERE estudante_id = %s AND arquivo_id = %s",
                (estudante_id, arquivo_id),
            ).fetchone()
            return row["conteudo"] if row is not None else None

    def encerrar_claims_abandonados_na_conexao(self, conn, estudante_id: str) -> int:
        return conn.execute(_ENCERRAR_CLAIMS_ATIVOS, (self.agora(), estudante_id)).rowcount

    def encerrar_claim_ativo(self, estudante_id: str, claim_id: str) -> StatusClaim | None:
        with self.escrita(estudante_id) as (conn, _):
            row = conn.execute(
                _ENCERRAR_CLAIMS_ATIVOS + "AND claim_id = %s RETURNING status",
                (self.agora(), estudante_id, claim_id),
            ).fetchone()
            if row is None:
                return None
            self.avancar_estado(conn, estudante_id)
            return row["status"]

    def inserir_claim(self, conn, claim: ApprovalClaim, versao_plano: int) -> None:
        if claim.status not in _TRANSICOES_CLAIM:
            raise ValueError("Estado inicial do claim inválido.")
        dados = claim.model_dump(mode="json")
        agora = self.agora()
        try:
            conn.execute(
                """INSERT INTO app.jornada_claims_escrita (
                       claim_id, estudante_id, plano_id, versao_plano, secao, provedor, status,
                       aprovacao_humana_explicita, revisao_entrada, digest_agenda, acoes_json, passos_json,
                       etag_verificado, criado_em, atualizado_em
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (claim.claim_id, claim.estudante_id, claim.plano_id, versao_plano, claim.secao, claim.provedor,
                 claim.status, claim.aprovacao_humana_explicita, claim.revisao_entrada, claim.digest_agenda,
                 Jsonb(dados["acoes"]), Jsonb(dados["passos"]), claim.etag_verificado, agora, agora),
            )
        except UniqueViolation as erro:
            # O erro sai da transação externa e reverte plano, confirmação e claim juntos.
            if erro.diag.constraint_name != "ux_jornada_claims_ativos":
                raise
            raise WriteGateError("Já há uma reivindicação ativa para este estudante.") from None

    def obter_claim(self, estudante_id: str, claim_id: str) -> ApprovalClaim | None:
        with self.leitura(estudante_id) as conn:
            row = conn.execute(
                """SELECT c.claim_id, c.estudante_id, plano_id, secao, provedor, status, aprovacao_humana_explicita,
                          revisao_entrada, digest_agenda, acoes_json AS acoes, passos_json AS passos, etag_verificado
                   FROM app.jornada_claims_escrita c JOIN app.contas a USING (estudante_id)
                   WHERE c.estudante_id = %s AND claim_id = %s AND NOT a.lgpd_pendente AND a.termo_versao IS NOT NULL""",
                (estudante_id, claim_id),
            ).fetchone()
        return ApprovalClaim.model_validate(row) if row else None

    def registrar_passo_claim(
        self, estudante_id: str, claim_id: str, passo: PassoEscrita | None, *,
        status_anterior: StatusClaim, status: StatusClaim, etag_verificado: bool,
    ) -> bool:
        if status not in _TRANSICOES_CLAIM.get(status_anterior, ()):
            raise ValueError("Transição do claim inválida.")
        acao_id = passo.acao_id if passo else None
        with self.escrita(estudante_id, exigir_lgpd=True) as (conn, _):
            atualizado = conn.execute(
                """UPDATE app.jornada_claims_escrita
                   SET passos_json = passos_json || %s, status = %s, etag_verificado = %s, atualizado_em = %s
                   WHERE estudante_id = %s AND claim_id = %s AND status = %s
                     AND ((%s::text IS NULL AND jsonb_array_length(acoes_json) = 0)
                          OR EXISTS (SELECT FROM jsonb_array_elements(acoes_json) acao WHERE acao ->> 'acao_id' = %s))""",
                (Jsonb([passo.model_dump(mode="json")] if passo else []), status, etag_verificado, self.agora(),
                 estudante_id, claim_id, status_anterior, acao_id, acao_id),
            )
            if atualizado.rowcount:
                self.avancar_estado(conn, estudante_id)
            return atualizado.rowcount == 1
