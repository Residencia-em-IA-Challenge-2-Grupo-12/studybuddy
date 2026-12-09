"""Rotas de conta ([8.2]) e LGPD ([8.3]): cadastro com consentimento, login, sessão, termo e exclusão."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from app.core import rastreio
from app.core.config import settings
from app.modules.agentes.research.banco import RepositorioEstudante
from app.modules.fluxo.router import get_repositorio
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector
from app.modules.multimodal.router import get_repositorio_vetorial

from . import seguranca
from .exclusao_pg import excluir_conta_atomica_pg
from .repositorio import EmailEmUso, RepositorioContas
from .schemas import (
    CadastroIn,
    ContaOut,
    ExclusaoIn,
    ExclusaoOut,
    LoginIn,
    SessaoOut,
    TermoOut,
)
from .sessao import get_estudante_id, get_repositorio_contas, token_do_header
from .termo import TERMO_TEXTO, TERMO_VERSAO

logger = logging.getLogger("studybuddy.conta")
router = APIRouter(prefix="/conta", tags=["conta"])


def _conta_out(c) -> ContaOut:
    return ContaOut(estudante_id=c.estudante_id, email=c.email, nome=c.nome, termo_versao=c.termo_versao,
                    consentido_em=c.consentido_em)


@router.get("/termo", response_model=TermoOut)
def termo():
    """O que é guardado, para quê e por quanto tempo. O cadastro exige aceitar esta versão."""
    return TermoOut(versao=TERMO_VERSAO, texto=TERMO_TEXTO)


@router.post("/cadastro", response_model=SessaoOut, status_code=status.HTTP_201_CREATED)
def cadastrar(dados: CadastroIn, contas: RepositorioContas = Depends(get_repositorio_contas)):
    if not dados.consentimento:
        raise HTTPException(422, detail="Sem o aceite do termo não há cadastro.")
    if dados.termo_versao != TERMO_VERSAO:
        raise HTTPException(409, detail=f"O termo mudou (versão atual {TERMO_VERSAO}). Leia e aceite de novo.")
    estudante_id = f"est_{uuid.uuid4().hex[:16]}"
    try:
        contas.criar(estudante_id=estudante_id, email=dados.email, senha=dados.senha, nome=dados.nome,
                     termo_versao=TERMO_VERSAO)
    except EmailEmUso:
        raise HTTPException(409, detail="Este e-mail já tem conta. Entre com ele.") from None
    token, expira = contas.abrir_sessao(estudante_id, settings.sessao_horas)
    logger.info("conta criada", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return SessaoOut(estudante_id=estudante_id, token=token, expira_em=expira)


@router.post("/login", response_model=SessaoOut)
def entrar(dados: LoginIn, contas: RepositorioContas = Depends(get_repositorio_contas)):
    achada = contas.por_email(dados.email)
    # mesma mensagem e mesmo custo (um scrypt) com e sem conta, para não revelar quais e-mails existem
    guardado = achada[1] if achada else seguranca.hash_senha("senha-falsa-para-igualar-o-tempo")
    if not seguranca.conferir_senha(dados.senha, guardado) or achada is None:
        raise HTTPException(401, detail="E-mail ou senha incorretos.", headers={"WWW-Authenticate": "Bearer"})
    conta = achada[0]
    token, expira = contas.abrir_sessao(conta.estudante_id, settings.sessao_horas)
    return SessaoOut(estudante_id=conta.estudante_id, token=token, expira_em=expira)


@router.post("/sair", status_code=status.HTTP_204_NO_CONTENT)
def sair(authorization: str | None = Header(default=None), contas: RepositorioContas = Depends(get_repositorio_contas)):
    token = token_do_header(authorization)
    if token:
        contas.fechar_sessao(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/eu", response_model=ContaOut)
def eu(estudante_id: str = Depends(get_estudante_id), contas: RepositorioContas = Depends(get_repositorio_contas)):
    achada = contas.por_id(estudante_id)
    if achada is None:
        raise HTTPException(404, detail="Conta não encontrada.")
    return _conta_out(achada[0])


@router.delete("", response_model=ExclusaoOut)
def excluir(
    dados: ExclusaoIn,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    repo: RepositorioEstudante = Depends(get_repositorio),
    vetorial: RepositorioMateriaisPgvector = Depends(get_repositorio_vetorial),
):
    """Exclui a conta e todos os dados do estudante ([8.3], RNF08): perfil, check-ins, materiais, compromissos,
    planos, credencial da agenda, a coleção vetorial dos materiais e as chamadas de LLM ligadas a ele."""
    achada = contas.por_id(estudante_id)
    if achada is None or not seguranca.conferir_senha(dados.senha, achada[1]):
        raise HTTPException(403, detail="Senha incorreta. A conta não foi excluída.")
    if (
        contas.usa_postgres
        and repo.usa_postgres
        and isinstance(vetorial, RepositorioMateriaisPgvector)
        and contas.db_path == repo.db_path
        and contas.abre_conexao_propria
    ):
        pseudo = rastreio.pseudonimo(estudante_id) if settings.auditoria_ativa else None
        linhas, colecao, chamadas = excluir_conta_atomica_pg(contas.db_path, estudante_id, pseudo)
    else:
        if contas.usa_postgres:
            logger.warning("exclusão de conta fora da transação única do Postgres: repositórios em bancos diferentes")
        linhas = repo.excluir_estudante(estudante_id)
        colecao = vetorial.excluir_estudante(estudante_id)
        chamadas = rastreio.expurgar_estudante(estudante_id)
        contas.excluir(estudante_id)
    logger.info("conta excluída", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return ExclusaoOut(linhas_apagadas=linhas, colecao_de_materiais_apagada=colecao, chamadas_de_llm_apagadas=chamadas)
