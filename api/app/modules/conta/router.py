"""Rotas de conta ([8.2]) e LGPD ([8.3]). Só traduzem HTTP; os casos de uso ficam em `service.py`."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from app.dependencias import (
    get_estudante_id, get_repositorio_contas, get_repositorio_estudante, recursos_exclusao, servico_da_requisicao,
)
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.jornada.service import RecursosExclusao, ServicoJornada

from . import service
from .repositorio import EmailEmUso, RepositorioContas
from .schemas import (
    AceitarConsentimentoIn,
    AtualizarPerfilIn,
    ExportacaoContaOut,
    CadastroIn,
    ContaOut,
    ExclusaoIn,
    ExclusaoOut,
    LoginIn,
    SessaoOut,
    TermoOut,
)
from .sessao import token_do_header
from .termo import TERMO_TEXTO, TERMO_VERSAO

router = APIRouter(prefix="/conta", tags=["conta"])


def _conta_out(c) -> ContaOut:
    return ContaOut(
        estudante_id=c.estudante_id,
        email=c.email,
        nome=c.nome,
        termo_versao=c.termo_versao,
        consentido_em=c.consentido_em,
        consentimento_ativo=c.consentimento_ativo,
        consentimento_revogado_em=c.consentimento_revogado_em,
    )


@router.get("/termo", response_model=TermoOut)
def termo():
    """O que é guardado, para quê e por quanto tempo. O cadastro exige aceitar esta versão."""
    return TermoOut(versao=TERMO_VERSAO, texto=TERMO_TEXTO)


@router.post("/cadastro", response_model=SessaoOut, status_code=status.HTTP_201_CREATED)
def cadastrar(dados: CadastroIn, contas: RepositorioContas = Depends(get_repositorio_contas)):
    try:
        sessao = service.cadastrar(contas, email=dados.email, senha=dados.senha, nome=dados.nome,
                                   consentimento=dados.consentimento, termo_versao=dados.termo_versao)
    except service.TermoNaoAceito:
        raise HTTPException(422, detail="Sem o aceite do termo não há cadastro.") from None
    except service.TermoDesatualizado:
        raise HTTPException(409, detail=f"O termo mudou (versão atual {TERMO_VERSAO}). Leia e aceite de novo.") from None
    except EmailEmUso:
        raise HTTPException(409, detail="Este e-mail já tem conta. Entre com ele.") from None
    return SessaoOut(estudante_id=sessao.estudante_id, token=sessao.token, expira_em=sessao.expira_em)


@router.post("/login", response_model=SessaoOut)
def entrar(dados: LoginIn, contas: RepositorioContas = Depends(get_repositorio_contas)):
    try:
        sessao = service.entrar(contas, email=dados.email, senha=dados.senha)
    except service.CredenciaisInvalidas:
        raise HTTPException(401, detail="E-mail ou senha incorretos.", headers={"WWW-Authenticate": "Bearer"}) from None
    return SessaoOut(estudante_id=sessao.estudante_id, token=sessao.token, expira_em=sessao.expira_em)


@router.post("/sair", status_code=status.HTTP_204_NO_CONTENT)
def sair(authorization: str | None = Header(default=None), contas: RepositorioContas = Depends(get_repositorio_contas)):
    token = token_do_header(authorization)
    if token:
        contas.fechar_sessao(token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/eu", response_model=ContaOut)
def eu(estudante_id: str = Depends(get_estudante_id), contas: RepositorioContas = Depends(get_repositorio_contas)):
    conta = service.conta_do_estudante(contas, estudante_id)
    if conta is None:
        raise HTTPException(404, detail="Conta não encontrada.")
    return _conta_out(conta)


def _atualizar_perfil(dados: AtualizarPerfilIn, estudante_id: str, contas: RepositorioContas) -> ContaOut:
    try:
        conta = service.atualizar_perfil(
            contas,
            estudante_id,
            nome=dados.nome,
            email=dados.email,
            senha_atual=dados.senha_atual,
            nova_senha=dados.nova_senha,
        )
    except service.ContaNaoEncontrada:
        raise HTTPException(404, detail="Conta não encontrada.") from None
    except service.ContaSemSenha:
        raise HTTPException(403, detail="Esta conta não tem senha local para alterar.") from None
    except service.SenhaAtualIncorreta:
        raise HTTPException(403, detail="Senha atual incorreta.") from None
    except EmailEmUso:
        raise HTTPException(409, detail="Este e-mail já está em uso por outra conta.") from None
    return _conta_out(conta)


@router.put("/eu", response_model=ContaOut)
def atualizar_perfil_put(
    dados: AtualizarPerfilIn,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
):
    """Atualiza nome, e-mail e, opcionalmente, senha da conta autenticada ([19.0])."""
    return _atualizar_perfil(dados, estudante_id, contas)


@router.patch("/eu", response_model=ContaOut)
def atualizar_perfil_patch(
    dados: AtualizarPerfilIn,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
):
    """Atualiza parcialmente nome, e-mail e, opcionalmente, senha da conta autenticada ([19.0])."""
    return _atualizar_perfil(dados, estudante_id, contas)


@router.get("/exportacao", response_model=ExportacaoContaOut)
def exportar(
    response: Response,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    repo: RepositorioEstudante = Depends(get_repositorio_estudante),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
):
    try:
        dados = service.exportar_dados(contas, repo, jornada, estudante_id)
    except service.ContaNaoEncontrada:
        raise HTTPException(404, detail="Conta não encontrada.") from None
    response.headers["Cache-Control"] = "no-store"
    return dados


@router.post("/consentimento/aceitar", response_model=ContaOut)
def aceitar_consentimento(
    dados: AceitarConsentimentoIn,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
):
    try:
        return _conta_out(service.aceitar_consentimento(contas, estudante_id, dados.termo_versao))
    except service.ContaNaoEncontrada:
        raise HTTPException(404, detail="Conta não encontrada.") from None
    except service.TermoDesatualizado:
        raise HTTPException(409, detail="O termo mudou. Leia e aceite a versão atual.") from None


@router.post("/consentimento/revogar", response_model=ContaOut)
def revogar_consentimento(
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
):
    """Revoga o consentimento LGPD da conta e bloqueia novas gerações ou ajustes de plano ([19.0])."""
    try:
        conta = service.revogar_consentimento(contas, estudante_id)
    except service.ContaNaoEncontrada:
        raise HTTPException(404, detail="Conta não encontrada.") from None
    return _conta_out(conta)


@router.delete("", response_model=ExclusaoOut)
def excluir(
    dados: ExclusaoIn,
    estudante_id: str = Depends(get_estudante_id),
    contas: RepositorioContas = Depends(get_repositorio_contas),
    jornada: ServicoJornada = Depends(servico_da_requisicao),
    recursos: RecursosExclusao = Depends(recursos_exclusao),
    authorization: str | None = Header(default=None),
):
    """Exclui a conta e todos os dados do estudante ([8.3], RNF08): perfil, check-ins, materiais, compromissos,
    planos, credencial da agenda, a coleção vetorial dos materiais e as chamadas de LLM ligadas a ele."""
    try:
        r = service.excluir_conta(
            contas, jornada, recursos, estudante_id=estudante_id, senha=dados.senha,
            token_sessao=token_do_header(authorization),
        )
    except service.ContaSemSenha:
        raise HTTPException(403, detail="Esta conta não tem senha local. Entre com o Google para excluir a conta.") from None
    except service.ContaIndisponivelError:
        raise HTTPException(401, detail="Sessão inválida ou expirada.", headers={"WWW-Authenticate": "Bearer"}) from None
    except service.ReautenticacaoNecessaria:
        raise HTTPException(403, detail="Senha incorreta. A conta não foi excluída.") from None
    return ExclusaoOut(linhas_apagadas=r.linhas_apagadas, colecao_de_materiais_apagada=r.colecao_de_materiais_apagada,
                       chamadas_de_llm_apagadas=r.chamadas_de_llm_apagadas)
