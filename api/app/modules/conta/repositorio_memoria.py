"""Contas e sessões em memória, com a mesma semântica do Postgres (e-mail único e expiração das sessões)."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import datetime, timedelta

from . import seguranca
from .dominio import ContaIndisponivelError, ReautenticacaoGoogleNecessaria
from .repositorio import Conta, EmailEmUso, agora


class RepositorioContasMemoria:
    """Implementação em memória de `RepositorioContas`, segura entre threads."""

    usa_postgres = False

    def __init__(self) -> None:
        self._trava = threading.RLock()
        self._contas: dict[str, tuple[Conta, str | None]] = {}
        self._sessoes: dict[str, tuple[str, str, datetime | None]] = {}

    def criar(self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str) -> Conta:
        momento = agora().isoformat()
        with self._trava:
            if estudante_id in self._contas or any(c.email == email for c, _ in self._contas.values()):
                raise EmailEmUso(email)
            conta = Conta(estudante_id, email, nome, termo_versao, momento, momento)
            self._contas[estudante_id] = (conta, seguranca.hash_senha(senha))
            return conta

    def cadastrar_com_sessao(
        self, *, estudante_id: str, email: str, senha: str, nome: str, termo_versao: str, horas: float,
    ) -> tuple[str, str]:
        with self._trava:
            self.criar(estudante_id=estudante_id, email=email, senha=senha, nome=nome, termo_versao=termo_versao)
            return self.abrir_sessao(estudante_id, horas, senha_validada=self._contas[estudante_id][1])

    def por_email(self, email: str) -> tuple[Conta, str | None] | None:
        with self._trava:
            return next(((c, h) for c, h in self._contas.values() if c.email == email), None)

    def por_id(self, estudante_id: str) -> tuple[Conta, str | None] | None:
        with self._trava:
            return self._contas.get(estudante_id)

    def abrir_sessao(self, estudante_id: str, horas: float, *, senha_validada: str | bytes | None = None,
                     autenticada: bool = False) -> tuple[str, str]:
        token = seguranca.novo_token()
        momento = agora()
        expira = (momento + timedelta(hours=horas)).isoformat()
        with self._trava:
            atual = self._contas.get(estudante_id)
            if atual is None or (senha_validada is not None and atual[1] != senha_validada):
                raise ContaIndisponivelError("Credencial local indisponível.")
            corte = agora().isoformat()
            self._sessoes = {t: v for t, v in self._sessoes.items() if v[1] >= corte}
            autenticado_em = momento if autenticada or senha_validada is not None else None
            self._sessoes[seguranca.hash_token(token)] = (estudante_id, expira, autenticado_em)
        return token, expira

    def estudante_da_sessao(self, token: str) -> str | None:
        with self._trava:
            sessao = self._sessoes.get(seguranca.hash_token(token))
        if sessao is None or sessao[1] < agora().isoformat():
            return None
        return sessao[0]

    def exigir_sessao_recente(self, estudante_id: str, token: str | None, idade_maxima: timedelta) -> None:
        with self._trava:
            sessao = self._sessoes.get(seguranca.hash_token(token)) if token else None
            momento = agora()
            if not (
                sessao and sessao[0] == estudante_id and sessao[1] > momento.isoformat()
                and sessao[2] is not None and timedelta(0) <= momento - sessao[2] <= idade_maxima
            ):
                raise ReautenticacaoGoogleNecessaria

    def fechar_sessao(self, token: str) -> None:
        with self._trava:
            self._sessoes.pop(seguranca.hash_token(token), None)

    def excluir(self, estudante_id: str) -> None:
        with self._trava:
            self._sessoes = {t: v for t, v in self._sessoes.items() if v[0] != estudante_id}
            self._contas.pop(estudante_id, None)

    def existe(self, estudante_id: str) -> bool:
        with self._trava:
            return estudante_id in self._contas or any(v[0] == estudante_id for v in self._sessoes.values())

    def atualizar_perfil(
        self,
        estudante_id: str,
        *,
        nome: str | None = None,
        email: str | None = None,
        senha_hash: str | None = None,
    ) -> Conta:
        with self._trava:
            atual = self._contas.get(estudante_id)
            if atual is None:
                raise ContaIndisponivelError("Conta indisponível.")
            conta_atual, hash_atual = atual
            novo_email = conta_atual.email if email is None else email.strip().casefold()
            if any(c.email == novo_email and eid != estudante_id for eid, (c, _) in self._contas.items()):
                raise EmailEmUso(novo_email)
            novo_nome = conta_atual.nome if nome is None else nome
            verificado = False if novo_email != conta_atual.email else conta_atual.email_verificado
            novo_sal = conta_atual.senha_sal if senha_hash is None else None
            novo_hash = hash_atual if senha_hash is None else senha_hash
            nova = Conta(
                estudante_id=conta_atual.estudante_id,
                email=novo_email,
                nome=novo_nome,
                termo_versao=conta_atual.termo_versao,
                consentido_em=conta_atual.consentido_em,
                criado_em=conta_atual.criado_em,
                senha_sal=novo_sal,
                google_sub=conta_atual.google_sub,
                email_verificado=verificado,
                deletando_em=conta_atual.deletando_em,
                consentimento_revogado_em=conta_atual.consentimento_revogado_em,
                lgpd_pendente=conta_atual.lgpd_pendente,
                tem_senha=novo_hash is not None,
            )
            self._contas[estudante_id] = (nova, novo_hash)
            return nova

    def aceitar_consentimento(self, estudante_id: str, versao: str) -> Conta:
        with self._trava:
            atual = self._contas.get(estudante_id)
            if atual is None:
                raise ContaIndisponivelError("Conta indisponível.")
            conta, senha_hash = atual
            if conta.consentimento_ativo and conta.termo_versao == versao:
                return conta
            nova = replace(
                conta, termo_versao=versao, consentido_em=agora().isoformat(),
                consentimento_revogado_em=None, lgpd_pendente=False,
            )
            self._contas[estudante_id] = nova, senha_hash
            return nova

    def revogar_consentimento(self, estudante_id: str) -> Conta:
        with self._trava:
            atual = self._contas.get(estudante_id)
            if atual is None:
                raise ContaIndisponivelError("Conta indisponível.")
            conta_atual, hash_atual = atual
            revogado_em = conta_atual.consentimento_revogado_em or agora().isoformat()
            nova = Conta(
                estudante_id=conta_atual.estudante_id,
                email=conta_atual.email,
                nome=conta_atual.nome,
                termo_versao=conta_atual.termo_versao,
                consentido_em=conta_atual.consentido_em,
                criado_em=conta_atual.criado_em,
                senha_sal=conta_atual.senha_sal,
                google_sub=conta_atual.google_sub,
                email_verificado=conta_atual.email_verificado,
                deletando_em=conta_atual.deletando_em,
                consentimento_revogado_em=revogado_em,
                lgpd_pendente=conta_atual.lgpd_pendente,
                tem_senha=hash_atual is not None,
            )
            self._contas[estudante_id] = (nova, hash_atual)
            return nova
