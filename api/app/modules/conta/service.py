"""Casos de uso de conta ([8.2]) e LGPD ([8.3]): cadastro com consentimento, login e exclusão de todos os dados.

Não conhece HTTP: sinaliza com as exceções abaixo, que o router traduz em status.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from app.core import rastreio
from app.core.config import settings
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector

from . import seguranca
from .exclusao_pg import excluir_conta_atomica_pg
from .repositorio import Conta, RepositorioContas
from .termo import TERMO_VERSAO

logger = logging.getLogger("studybuddy.conta")


class TermoNaoAceito(Exception):
    pass


class TermoDesatualizado(Exception):
    pass


class CredenciaisInvalidas(Exception):
    pass


class SenhaIncorreta(Exception):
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
    contas.criar(estudante_id=estudante_id, email=email, senha=senha, nome=nome, termo_versao=TERMO_VERSAO)
    token, expira = contas.abrir_sessao(estudante_id, settings.sessao_horas)
    logger.info("conta criada", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return Sessao(estudante_id, token, expira)


def entrar(contas: RepositorioContas, *, email: str, senha: str) -> Sessao:
    achada = contas.por_email(email)
    # mesma mensagem e mesmo custo (um scrypt) com e sem conta, para não revelar quais e-mails existem
    guardado = achada[1] if achada else seguranca.hash_senha("senha-falsa-para-igualar-o-tempo")
    if not seguranca.conferir_senha(senha, guardado) or achada is None:
        raise CredenciaisInvalidas
    token, expira = contas.abrir_sessao(achada[0].estudante_id, settings.sessao_horas)
    return Sessao(achada[0].estudante_id, token, expira)


def conta_do_estudante(contas: RepositorioContas, estudante_id: str) -> Conta | None:
    achada = contas.por_id(estudante_id)
    return None if achada is None else achada[0]


def excluir_conta(contas: RepositorioContas, repo: RepositorioEstudante, vetorial, *, estudante_id: str,
                  senha: str) -> ResultadoExclusao:
    """Exclui a conta e todos os dados do estudante (RNF08): perfil, check-ins, materiais, compromissos, planos,
    credencial da agenda, a coleção vetorial dos materiais e as chamadas de LLM ligadas a ele.

    Com tudo no mesmo Postgres, numa única transação; senão, repositório por repositório.
    """
    achada = contas.por_id(estudante_id)
    if achada is None or not seguranca.conferir_senha(senha, achada[1]):
        raise SenhaIncorreta
    mesmo_banco = (
        contas.usa_postgres
        and repo.usa_postgres
        and isinstance(vetorial, RepositorioMateriaisPgvector)
        and contas.url == repo.url
        and contas.abre_conexao_propria
    )
    if mesmo_banco:
        pseudo = rastreio.pseudonimo(estudante_id) if settings.auditoria_ativa else None
        linhas, colecao, chamadas = excluir_conta_atomica_pg(contas.url, estudante_id, pseudo)
    else:
        if contas.usa_postgres:
            logger.warning("exclusão de conta fora da transação única do Postgres: repositórios em bancos diferentes")
        linhas = repo.excluir_estudante(estudante_id)
        colecao = vetorial.excluir_estudante(estudante_id)
        chamadas = rastreio.expurgar_estudante(estudante_id)
        contas.excluir(estudante_id)
    logger.info("conta excluída", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return ResultadoExclusao(linhas, colecao, chamadas)
