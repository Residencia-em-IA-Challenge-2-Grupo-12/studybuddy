"""Rotas de conta ([8.2]) e LGPD ([8.3]): cadastro com consentimento, login, sessão, termo e exclusão."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status

from app.core import rastreio
from app.core.config import settings
from app.modules.jornada.dependencias import servico_da_requisicao
from app.modules.jornada.exclusao import recursos_exclusao
from app.modules.jornada.repositorio import ContaIndisponivelError

from . import seguranca
from .exclusao_pg import ReautenticacaoNecessaria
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
from .sessao import contas_da_requisicao, get_estudante_id, token_do_header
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
def cadastrar(dados: CadastroIn, contas: RepositorioContas = Depends(contas_da_requisicao)):
    if not dados.consentimento:
        raise HTTPException(422, detail="Sem o aceite do termo não há cadastro.")
    if dados.termo_versao != TERMO_VERSAO:
        raise HTTPException(409, detail=f"O termo mudou (versão atual {TERMO_VERSAO}). Leia e aceite de novo.")
    estudante_id = f"est_{uuid.uuid4().hex[:16]}"
    try:
        token, expira = contas.cadastrar_com_sessao(
            estudante_id=estudante_id, email=dados.email, senha=dados.senha, nome=dados.nome,
            termo_versao=TERMO_VERSAO, horas=settings.sessao_horas,
        )
    except EmailEmUso:
        raise HTTPException(409, detail="Este e-mail já tem conta. Entre com ele.") from None
    logger.info("conta criada", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return SessaoOut(estudante_id=estudante_id, token=token, expira_em=expira)


@router.post("/login", response_model=SessaoOut)
def entrar(dados: LoginIn, contas: RepositorioContas = Depends(contas_da_requisicao)):
    achada = contas.por_email(dados.email)
    conta, guardado = achada if achada else (None, None)
    if seguranca.conferir_senha(dados.senha, guardado, conta.senha_sal if conta else None) and conta:
        try:
            token, expira = contas.abrir_sessao(conta.estudante_id, settings.sessao_horas, senha_validada=guardado)
            return SessaoOut(estudante_id=conta.estudante_id, token=token, expira_em=expira)
        except ContaIndisponivelError:
            pass
    raise HTTPException(401, detail="E-mail ou senha incorretos.", headers={"WWW-Authenticate": "Bearer"})


@router.post("/sair", status_code=status.HTTP_204_NO_CONTENT)
def sair(authorization: str | None = Header(default=None), contas: RepositorioContas = Depends(contas_da_requisicao)):
    token = token_do_header(authorization)
    if token:
        contas.fechar_sessao(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/eu", response_model=ContaOut)
def eu(estudante_id: str = Depends(get_estudante_id), contas: RepositorioContas = Depends(contas_da_requisicao)):
    achada = contas.por_id(estudante_id)
    if achada is None:
        raise HTTPException(404, detail="Conta não encontrada.")
    return _conta_out(achada[0])


@router.delete("", response_model=ExclusaoOut)
def excluir(
    dados: ExclusaoIn,
    request: Request,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(contas_da_requisicao),
    authorization: str | None = Header(default=None),
):
    """Exclui a conta e todos os dados do estudante ([8.3], RNF08): perfil, check-ins, materiais, compromissos,
    planos, credencial da agenda, a coleção vetorial dos materiais e as chamadas de LLM ligadas a ele."""
    achada = contas.por_id(estudante_id)
    if achada is not None and achada[1] is None:
        raise HTTPException(403, detail="Esta conta não tem senha local. Entre com o Google para excluir a conta.")
    servico = servico_da_requisicao(request)
    token_sessao = token_do_header(authorization)
    try:
        if contas.usa_postgres:
            dados_excluidos = servico.apagar_conta(
                estudante_id, recursos=recursos_exclusao(request), token_sessao=token_sessao, senha=dados.senha,
            )
        else:
            if achada is None or not seguranca.conferir_senha(dados.senha, achada[1], achada[0].senha_sal):
                raise ReautenticacaoNecessaria
            dados_excluidos = servico.apagar_conta(
                estudante_id, recursos=recursos_exclusao(request), token_sessao=token_sessao, senha_validada=achada[1],
            )
    except ReautenticacaoNecessaria:
        raise HTTPException(403, detail="Senha incorreta. A conta não foi excluída.") from None
    except ContaIndisponivelError:
        raise HTTPException(
            401, detail="Sessão inválida ou expirada.", headers={"WWW-Authenticate": "Bearer"},
        ) from None
    logger.info("conta excluída", extra={"estudante": rastreio.pseudonimo(estudante_id)})
    return ExclusaoOut(
        linhas_apagadas=dados_excluidos.linhas, colecao_de_materiais_apagada=dados_excluidos.colecao,
        chamadas_de_llm_apagadas=dados_excluidos.chamadas,
    )
