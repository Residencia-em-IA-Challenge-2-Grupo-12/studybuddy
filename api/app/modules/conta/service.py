"""Casos de uso de conta ([8.2]) e LGPD ([8.3]): cadastro com consentimento, login e exclusão de todos os dados.

Não conhece HTTP: sinaliza com as exceções abaixo, que o router traduz em status.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta

from app.core import convites, rastreio
from app.core.config import settings
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.fluxo.service import obter_status_agenda
from app.modules.jornada.service import RecursosExclusao, ServicoJornada

from . import seguranca
from .dominio import ContaIndisponivelError, ReautenticacaoNecessaria
from .repositorio import Conta, RepositorioContas, RepositorioContasJornada
from .schemas import AgendaExportacaoOut, ContaOut, ExportacaoContaOut
from .termo import TERMO_VERSAO

logger = logging.getLogger("studybuddy.conta")


class NaoConvidado(Exception):
    """E-mail fora de CADASTRO_CONVITES."""


class TermoNaoAceito(Exception):
    pass


class TermoDesatualizado(Exception):
    pass


class CredenciaisInvalidas(Exception):
    pass


class ContaSemSenha(Exception):
    pass


class ContaNaoEncontrada(Exception):
    pass


class SenhaAtualIncorreta(Exception):
    pass


class ConsentimentoRevogado(Exception):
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
    if not convites.email_convidado(email):
        raise NaoConvidado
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


def exigir_consentimento_ativo(contas: RepositorioContas, estudante_id: str) -> None:
    """Recusa operações de planejamento quando a conta existente revogou o consentimento LGPD."""
    conta = conta_do_estudante(contas, estudante_id)
    if conta is not None and not conta.consentimento_ativo:
        raise ConsentimentoRevogado


def atualizar_perfil(
    contas: RepositorioContas,
    estudante_id: str,
    *,
    nome: str | None = None,
    email: str | None = None,
    senha_atual: str | None = None,
    nova_senha: str | None = None,
) -> Conta:
    """Atualiza nome, e-mail e (opcionalmente) senha após conferir a senha atual."""
    achada = contas.por_id(estudante_id)
    if achada is None:
        raise ContaNaoEncontrada
    conta, guardado = achada
    novo_hash: str | None = None
    if nova_senha is not None:
        if guardado is None:
            raise ContaSemSenha
        if not senha_atual or not seguranca.conferir_senha(senha_atual, guardado, conta.senha_sal):
            raise SenhaAtualIncorreta
        novo_hash = seguranca.hash_senha(nova_senha)
    try:
        atualizada = contas.atualizar_perfil(
            estudante_id, nome=nome, email=email, senha_hash=novo_hash,
        )
    except ContaIndisponivelError:
        raise ContaNaoEncontrada from None
    logger.info("perfil atualizado", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return atualizada


def aceitar_consentimento(contas: RepositorioContas, estudante_id: str, versao: str) -> Conta:
    if versao != TERMO_VERSAO:
        raise TermoDesatualizado
    try:
        return contas.aceitar_consentimento(estudante_id, versao)
    except ContaIndisponivelError:
        raise ContaNaoEncontrada from None


def exportar_dados(
    contas: RepositorioContas, repo: RepositorioEstudante, jornada: ServicoJornada, estudante_id: str,
) -> ExportacaoContaOut:
    conta = conta_do_estudante(contas, estudante_id)
    if conta is None:
        raise ContaNaoEncontrada
    escrita = jornada.repositorio.obter_credencial_escrita(estudante_id)
    return ExportacaoContaOut(
        conta=ContaOut.model_validate(conta, from_attributes=True),
        perfil=repo.obter_perfil(estudante_id),
        materiais=repo.listar_materiais(estudante_id),
        compromissos=repo.listar_compromissos(estudante_id),
        metas=repo.listar_metas(estudante_id),
        checkins=repo.listar_checkins(estudante_id, limite=None),
        historico_estudo=repo.listar_historico_estudo(estudante_id),
        planos_confirmados=repo.listar_planos_confirmados(estudante_id),
        agenda=AgendaExportacaoOut(
            leitura_conectada=obter_status_agenda(repo, estudante_id).conectada,
            escrita_conectada=escrita is not None,
            provedor_escrita=escrita.provedor if escrita else "nenhum",
        ),
    )


def revogar_consentimento(contas: RepositorioContas, estudante_id: str) -> Conta:
    """Registra a revogação do consentimento LGPD da conta."""
    try:
        conta = contas.revogar_consentimento(estudante_id)
    except ContaIndisponivelError:
        raise ContaNaoEncontrada from None
    logger.info("consentimento revogado", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return conta


def excluir_conta(
    contas: RepositorioContas, jornada: ServicoJornada, recursos: RecursosExclusao, *,
    estudante_id: str, senha: str | None, token_sessao: str | None,
) -> ResultadoExclusao:
    """Reautentica a exclusão. No Postgres, a senha é conferida sob a mesma trava da exclusão."""
    achada = contas.por_id(estudante_id)
    if achada is None:
        raise ContaIndisponivelError("Conta indisponível.")
    conta, guardado = achada
    idade_maxima = None
    senha_validada = None
    if guardado is None:
        if senha is not None:
            raise ContaSemSenha
        idade_maxima = timedelta(minutes=settings.reautenticacao_exclusao_minutos)
    elif senha is None:
        raise ReautenticacaoNecessaria
    elif not contas.usa_postgres:
        if not seguranca.conferir_senha(senha, guardado, conta.senha_sal):
            raise ReautenticacaoNecessaria
        senha_validada = guardado

    if isinstance(contas, RepositorioContasJornada):
        dados = jornada.apagar_conta(
            estudante_id, recursos=recursos, token_sessao=token_sessao, senha=senha, senha_validada=senha_validada,
            idade_maxima=idade_maxima, exigir_conta_sem_senha=idade_maxima is not None,
        )
        resultado = ResultadoExclusao(dados.linhas, dados.colecao, dados.chamadas)
    else:
        if idade_maxima is not None:
            contas.exigir_sessao_recente(estudante_id, token_sessao, idade_maxima)
        linhas = recursos.repo_estudante.excluir_estudante(estudante_id) if recursos.repo_estudante else 0
        colecao = recursos.vetorial.excluir_estudante(estudante_id) if recursos.vetorial else False
        recursos.remover_paginas(estudante_id)
        chamadas = rastreio.expurgar_estudante(estudante_id)
        contas.excluir(estudante_id)
        resultado = ResultadoExclusao(linhas, colecao, chamadas)
    logger.info("conta excluída", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return resultado
