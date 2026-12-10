"""Casos de uso de conta ([8.2]) e LGPD ([8.3]): cadastro com consentimento, login e exclusão de todos os dados.

Não conhece HTTP: sinaliza com as exceções abaixo, que o router traduz em status.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from app.core import rastreio
from app.core.config import settings
from app.modules.jornada.service import RecursosExclusao, ServicoJornada

from . import seguranca
from .dominio import ContaIndisponivelError
from .exclusao_pg import ReautenticacaoNecessaria
from .repositorio import Conta, RepositorioContas, RepositorioContasJornada
from .termo import TERMO_VERSAO

logger = logging.getLogger("studybuddy.conta")


class TermoNaoAceito(Exception):
    pass


class TermoDesatualizado(Exception):
    pass


class CredenciaisInvalidas(Exception):
    pass


class ContaSemSenha(Exception):
    pass


@dataclass(frozen=True)
class Sessao:
    estudante_id: str
    token: str
    expira_em: str


@dataclass(frozen=True)
class ResultadoExclusao:
    linhas_apagadas: int
    colecao_de_materiais_apagada: bool
    chamadas_de_llm_apagadas: int


def cadastrar(contas: RepositorioContas, *, email: str, senha: str, nome: str, consentimento: bool,
              termo_versao: str) -> Sessao:
    """Cria a conta (só com o aceite da versão atual do termo) e já abre a sessão. `EmailEmUso` se repetido."""
    if not consentimento:
        raise TermoNaoAceito
    if termo_versao != TERMO_VERSAO:
        raise TermoDesatualizado(TERMO_VERSAO)
    estudante_id = f"est_{uuid.uuid4().hex[:16]}"
    token, expira = contas.cadastrar_com_sessao(
        estudante_id=estudante_id, email=email, senha=senha, nome=nome,
        termo_versao=TERMO_VERSAO, horas=settings.sessao_horas,
    )
    logger.info("conta criada", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return Sessao(estudante_id, token, expira)


def entrar(contas: RepositorioContas, *, email: str, senha: str) -> Sessao:
    achada = contas.por_email(email)
    # mesma mensagem e mesmo custo (um scrypt) com e sem conta, para não revelar quais e-mails existem
    conta, guardado = achada if achada else (None, None)
    if not seguranca.conferir_senha(senha, guardado, conta.senha_sal if conta else None) or conta is None:
        raise CredenciaisInvalidas
    try:
        token, expira = contas.abrir_sessao(conta.estudante_id, settings.sessao_horas, senha_validada=guardado)
    except ContaIndisponivelError:
        raise CredenciaisInvalidas from None
    return Sessao(conta.estudante_id, token, expira)


def conta_do_estudante(contas: RepositorioContas, estudante_id: str) -> Conta | None:
    achada = contas.por_id(estudante_id)
    return None if achada is None else achada[0]


def excluir_conta(
    contas: RepositorioContas, jornada: ServicoJornada, recursos: RecursosExclusao, *,
    estudante_id: str, senha: str, token_sessao: str | None,
) -> ResultadoExclusao:
    """Reautentica a exclusão. No Postgres, a senha é conferida sob a mesma trava da exclusão."""
    achada = contas.por_id(estudante_id)
    if achada is not None and achada[1] is None:
        raise ContaSemSenha
    senha_validada = None
    if not contas.usa_postgres:
        if achada is None or not seguranca.conferir_senha(senha, achada[1], achada[0].senha_sal):
            raise ReautenticacaoNecessaria
        senha_validada = achada[1]

    if isinstance(contas, RepositorioContasJornada):
        dados = jornada.apagar_conta(
            estudante_id, recursos=recursos, token_sessao=token_sessao, senha=senha, senha_validada=senha_validada,
        )
        resultado = ResultadoExclusao(dados.linhas, dados.colecao, dados.chamadas)
    else:
        linhas = recursos.repo_estudante.excluir_estudante(estudante_id) if recursos.repo_estudante else 0
        colecao = recursos.vetorial.excluir_estudante(estudante_id) if recursos.vetorial else False
        recursos.remover_paginas(estudante_id)
        chamadas = rastreio.expurgar_estudante(estudante_id)
        contas.excluir(estudante_id)
        resultado = ResultadoExclusao(linhas, colecao, chamadas)
    logger.info("conta excluída", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return resultado
