from typing import Literal

from pydantic import BaseModel, Field

Pipeline = Literal["classico", "agentes"]
OrigemFonte = Literal["base_artigos", "material_estudante", "nenhuma"]

# Teto da pergunta: as maiores do gabarito têm ~150 caracteres. Uma pergunta enorme iria inteira para a
# busca e para os dois LLMs (Triagem e Planejador), e pode carregar instruções para o modelo.
MAX_PERGUNTA = 1000


class PerguntaIn(BaseModel):
    pergunta: str = Field(min_length=3, max_length=MAX_PERGUNTA, examples=["Trabalho 8 horas por dia. Como encaixo o estudo sem prejudicar o sono?"])
    # Opcional: sobrescreve o pipeline do ambiente (útil para comparar os dois no mesmo servidor)
    pipeline: Pipeline | None = None


class EventoOut(BaseModel):
    agente: str
    acao: str
    detalhe: str
    segundos: float


class ReferenciaOut(BaseModel):
    """Como mostrar uma fonte: `fonte` é o identificador citado no texto ([Fonte: <fonte>])."""
    fonte: str
    titulo: str | None = None
    autores: str | None = None
    ano: int | None = None
    revista: str | None = None
    doi: str | None = None
    url: str | None = None
    licenca: str | None = None
    trecho: str | None = None


class RespostaOut(BaseModel):
    pipeline: Pipeline
    pergunta: str
    resposta: str
    fontes: list[str]
    # Título, autores, ano, revista, DOI e URL de cada fonte, na ordem de `fontes` (vazio no índice antigo)
    referencias: list[ReferenciaOut] = []
    origem_fonte: OrigemFonte = "base_artigos"
    d1: float | None
    barrada_pelo_porteiro: bool  # só a rota de materiais do estudante recusa por distância
    # Porteiro rebaixado ([4.7]): a pergunta ficou longe da base de artigos (a resposta vem sem evidência)
    sem_evidencia: bool = False
    chamadas_llm: int
    # Só no pipeline multiagente: o diagnóstico da Triagem (problema, restrições, tipo de resposta, consultas)
    diagnostico: dict | None
    # O que o verificador de citações encontrou (None quando não houve geração)
    verificacao: dict | None
    # Resultado da barreira de prompt injection (None quando a barreira não rodou)
    veredito: dict | None = None
    latencia_s: float
    rastro: list[EventoOut]


class InfoOut(BaseModel):
    pipeline: Pipeline
    llm: str
    triagem: str | None
    embedding: str
    top_k: int
    porteiro_tau: float | None
    colecao: str | None = None
    versao_indice: str | None = None
