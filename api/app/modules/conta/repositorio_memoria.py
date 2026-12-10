"""Contas e sessões em memória, com a mesma semântica do Postgres (e-mail único e expiração das sessões)."""

from __future__ import annotations

import threading
from datetime import timedelta

from . import seguranca
from .dominio import ContaIndisponivelError
from .repositorio import Conta, EmailEmUso, agora


class RepositorioContasMemoria:
    """Implementação em memória de `RepositorioContas`, segura entre threads."""

    usa_postgres = False

    def __init__(self) -> None:
        self._trava = threading.RLock()
        self._contas: dict[str, tuple[Conta, str]] = {}
        self._sessoes: dict[str, tuple[str, str]] = {}  # token_hash -> (estudante_id, expira_em)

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
            return self.abrir_sessao(estudante_id, horas)

    def por_email(self, email: str) -> tuple[Conta, str] | None:
        with self._trava:
            return next(((c, h) for c, h in self._contas.values() if c.email == email), None)

    def por_id(self, estudante_id: str) -> tuple[Conta, str] | None:
        with self._trava:
            return self._contas.get(estudante_id)

    def abrir_sessao(self, estudante_id: str, horas: float, *, senha_validada: str | bytes | None = None) -> tuple[str, str]:
        token = seguranca.novo_token()
        expira = (agora() + timedelta(hours=horas)).isoformat()
        with self._trava:
            atual = self._contas.get(estudante_id)
            if atual is None or (senha_validada is not None and atual[1] != senha_validada):
                raise ContaIndisponivelError("Credencial local indisponível.")
            corte = agora().isoformat()
            self._sessoes = {t: v for t, v in self._sessoes.items() if v[1] >= corte}
            self._sessoes[seguranca.hash_token(token)] = (estudante_id, expira)
        return token, expira

    def estudante_da_sessao(self, token: str) -> str | None:
        with self._trava:
            sessao = self._sessoes.get(seguranca.hash_token(token))
        if sessao is None or sessao[1] < agora().isoformat():
            return None
        return sessao[0]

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
