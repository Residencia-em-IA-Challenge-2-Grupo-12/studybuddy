"""Conversa com memória ([1.1]): liga a sessão, o classificador de intenção e o assistente."""

from __future__ import annotations

import logging
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime, timezone

from app.core.config import settings
from app.modules.agentes.contratos import Material
from app.modules.agentes.intencao import classificar
from app.modules.assistente.schemas import EventoOut, RespostaOut
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.rag.resultado import Evento

from .agendador import hoje_no_fuso
from .notificacoes import Notificacao, RepositorioNotificacoes
from .sessao import RepositorioSessao, Sessao

logger = logging.getLogger("studybuddy.maestro")

# Continuação curta da conversa: só faz sentido junto com a pergunta anterior
_CONTINUACAO = re.compile(
    r"^(e |mas |entao |e se |tambem |por que\?*$|porque\?*$|como assim|explica melhor|explique melhor|"
    r"me da um exemplo|exemplo|continua|continue|pode detalhar|detalha|resume|resuma|qual deles|qual delas)|"
    r"\b(isso|disso|nisso|essa tecnica|esse metodo|essa ideia|ele|ela|deles|delas|anterior)\b"
)
_MAX_CONTINUACAO = 12  # palavras; pergunta longa já traz o próprio contexto

_SOBRE_CADASTRO = re.compile(
    r"\b(quais|que|liste|lista|mostre|quantos)\b.*\b(materiais|material|disciplinas?)\b.*"
    r"\b(cadastr\w*|tenho|registr\w*|adicion\w*)\b|"
    r"\bqual\b.*\b(material|materiais|disciplina|prazo|prova)\b.*\b(vence|primeiro|mais proxim\w*)\b|"
    r"\bmeus (proximos )?prazos\b"
)


def _normalizar(texto: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode().split())


def com_contexto(pergunta: str, anterior: str | None) -> str:
    """Junta a pergunta anterior quando a nova é uma continuação ("e à noite?", "me dá um exemplo disso")."""
    t = _normalizar(pergunta)
    if not anterior or len(t.split()) > _MAX_CONTINUACAO or not _CONTINUACAO.search(t):
        return pergunta
    return f"{anterior.strip()}\n{pergunta.strip()}"


def _sobre_o_cadastro(pergunta: str, materiais: list[Material], hoje: date) -> str | None:
    """Pergunta sobre o que o estudante cadastrou: a resposta está no banco, não na base de artigos nem no LLM."""
    if not _SOBRE_CADASTRO.search(_normalizar(pergunta)):
        return None
    if not materiais:
        return "Você ainda não cadastrou nenhum material. Dá para cadastrar ou enviar um documento em Materiais."
    ordenados = sorted(materiais, key=lambda m: (m.prazo is None, m.prazo or date.max, m.titulo))
    linhas = [f"Você tem {len(materiais)} {'material cadastrado' if len(materiais) == 1 else 'materiais cadastrados'}:", ""]
    for m in ordenados:
        prazo = "sem prazo" if m.prazo is None else f"prazo {m.prazo:%d/%m/%Y}" + (" (vencido)" if m.prazo < hoje else "")
        linhas.append(f"- **{m.titulo}** ({m.disciplina}): {prazo}")
    proximo = next((m for m in ordenados if m.prazo and m.prazo >= hoje), None)
    if proximo:
        linhas += ["", f"O que vence primeiro é **{proximo.titulo}**, em {proximo.prazo:%d/%m/%Y}."]
    return "\n".join(linhas)


def _abrir(sessoes: RepositorioSessao, estudante_id: str, sessao_id: str | None) -> Sessao:
    # Id desconhecido (apagado ou de outro estudante) abre uma conversa nova em vez de falhar
    return (sessoes.obter(estudante_id, sessao_id) if sessao_id else None) or sessoes.criar(estudante_id)


def conversar(
    sessoes: RepositorioSessao, repo: RepositorioEstudante, estudante_id: str, pergunta: str, *,
    sessao_id: str | None, pipeline: str, responder: Callable[[str], RespostaOut],
) -> RespostaOut:
    sessao = _abrir(sessoes, estudante_id, sessao_id)
    inicio = time.perf_counter()
    cadastro = _sobre_o_cadastro(pergunta, repo.listar_materiais(estudante_id), date.today())
    if cadastro is not None:
        duracao = round(time.perf_counter() - inicio, 4)
        resposta = RespostaOut(
            pipeline=pipeline, pergunta=pergunta, resposta=cadastro, fontes=[], origem_fonte="cadastro_estudante",
            d1=None, barrada_pelo_porteiro=False, chamadas_llm=0, diagnostico=None, verificacao=None, latencia_s=duracao,
            rastro=[EventoOut(**asdict(Evento("Maestro", "consultou o cadastro do estudante", "sem LLM", duracao)))],
        )
    else:
        anterior = next((m.texto for m in reversed(sessao.mensagens) if m.papel == "estudante"), None)
        texto = com_contexto(pergunta, anterior)
        resposta = responder(texto)
        resposta.pergunta = pergunta
        if texto != pergunta:
            resposta.rastro.insert(0, EventoOut(agente="Maestro", acao="retomou a conversa",
                                                detalhe="juntou a pergunta anterior", segundos=0.0))
    resposta.sessao_id = sessao.sessao_id

    if resposta.veredito is not None and not resposta.veredito.get("permitido", True):
        return resposta  # mensagem bloqueada (ódio, injection, crise de saúde) não fica guardada

    if cadastro is None:
        comeco = time.perf_counter()
        saida = classificar(pergunta)
        duracao = round(time.perf_counter() - comeco, 4)
        resposta.diretiva = saida.diretiva
        resposta.chamadas_llm += saida.usou_llm
        resposta.latencia_s = round(resposta.latencia_s + duracao, 2)
        resposta.rastro.append(EventoOut(
            agente="Maestro", acao=f"entendeu: {saida.diretiva.intencao} → {saida.diretiva.rota}",
            detalhe="pelo modelo" if saida.usou_llm else f"pelas regras ({saida.motivo_fallback})", segundos=duracao))

    sessoes.registrar_turno(estudante_id, sessao.sessao_id, pergunta, resposta.resposta,
                            resposta.model_dump(mode="json"), resposta.diretiva)
    return resposta


def registrar_plano(sessoes: RepositorioSessao, estudante_id: str, plano) -> None:
    """Guarda na conversa corrente o que o loop decidiu. Falhar aqui não pode tirar o plano do estudante."""
    if plano.diretiva is None:
        return
    try:
        sessao = sessoes.mais_recente(estudante_id) or sessoes.criar(estudante_id)
        sessoes.registrar_plano(estudante_id, sessao.sessao_id, plano.diretiva,
                                plano.proposta if plano.aprovado else None, plano.iteracoes)
    except Exception:
        logger.exception("não foi possível guardar o plano na sessão")


def notificacoes_pendentes(
    repo: RepositorioNotificacoes, estudante_id: str, agora: datetime | None = None,
) -> list[Notificacao]:
    """Só as de hoje no fuso do estudante: um check-in matinal de ontem não serve mais."""
    return repo.pendentes(estudante_id, hoje_no_fuso(repo.fuso(estudante_id), agora or datetime.now(timezone.utc)))


def pipeline_padrao(pedido: str | None) -> str:
    return pedido or settings.pipeline
