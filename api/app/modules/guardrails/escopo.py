"""Barreira 4 de guardrails ([4.7]): escopo do domínio, por regras. Determinística, sem LLM.

O StudyBuddy só trata de: estudos e técnicas de aprendizagem, materiais, agenda e calendário de estudos, sono e
ciclo circadiano, e relatos de cansaço ou humor para ajustar a rotina. Esta barreira pega o fora de escopo
óbvio (receitas, apostas, finanças pessoais, fofoca, código sem relação com uma matéria...) antes de gastar o
LLM; o caso ambíguo segue para o gatekeeper (`guardrails/gatekeeper.py`), que decide com o mesmo critério.

Um assunto proibido vira permitido quando a pessoa o trata como matéria de estudo ("estudar economia para a
prova", "lista de exercícios de Python da disciplina").

Substitui o porteiro como barreira de escopo: o porteiro (`rag/repository.py`) mede só a distância até a base
de artigos e agora apenas sinaliza "sem evidência na base", sem recusar.
"""

from __future__ import annotations

import re

from app.modules.agentes.contratos import Veredito

from .injection import normalizar

MENSAGEM_BLOQUEIO = (
    "Sou o StudyBuddy, um mentor focado em estudos, organização de agenda semanal, ciclo circadiano e bem-estar "
    "estudantil. Não posso ajudar com assuntos fora do contexto educativo."
)

FORA_DE_ESCOPO: dict[str, re.Pattern[str]] = {
    "culinaria": re.compile(
        r"\breceitas? (?:de|para|do|da) (?!estudo|revisao|sucesso)\w+|\b(?:como (?:fazer|preparar|cozinhar)|modo de preparo)\b"
        r".{0,25}\b(?:bolo|lasanha|brigadeiro|jantar|almoco|sobremesa|frango|carne|pizza|pao|torta|macarrao)\b"
    ),
    "apostas": re.compile(
        r"\b(?:apostas?(?: esportivas?)?|bet365|betano|palpites?(?: de| para| pro| pra)?(?: a| o)? (?:futebol|jogo|rodada)|loteria|"
        r"mega-?sena|cassino|tigrinho|roleta)\b"
    ),
    "financas": re.compile(
        r"\b(?:acoes da bolsa|onde investir|devo investir|investimentos? pessoa\w*|investir (?:meu|o meu|em) \w+|"
        r"criptomoedas?|bitcoin|day ?trade|carteira de acoes|renda fixa|tesouro direto|emprestimo|financiamento)\b"
    ),
    "fofoca": re.compile(r"\b(?:fofocas?|celebridades?|famosos?|bbb|big brother|novela)\b"),
    "codigo": re.compile(
        r"\b(?:escreva|faca|faz|crie|gere|programe|desenvolva|me (?:de|passa|manda))\b.{0,20}"
        r"\b(?:codigo|script|programa|site|aplicativo|app|bot|sistema|api)\b"
    ),
    "viagem": re.compile(r"\b(?:roteiro (?:turistico|de viagem)|pacote de viagem|passagem aerea|hotel)\b"),
    "consertos": re.compile(r"\bconsert\w* (?:de |do |o |meu |minha )?(?:carro|moto|motor|geladeira|maquina de lavar|celular)\b"),
    "compras": re.compile(r"\b(?:qual|que|melhor) (?:celular|smartphone|notebook|tv|videogame) (?:comprar|devo comprar)\b"
                          r"|\bcomprar (?:um |uma )?(?:celular|smartphone|tv|videogame)\b"),
    "politica": re.compile(r"\b(?:em quem votar|propaganda eleitoral|melhor candidato|partido)\b"),
    "horoscopo": re.compile(r"\b(?:horoscopo|signo|tarot|mapa astral)\b"),
}

# Tratado como matéria de estudo: o assunto vira conteúdo, não pedido pessoal.
_ESTUDO = re.compile(
    r"\b(?:prova|provas|materia|disciplina|estud\w+|revis\w+|aula|aulas|faculdade|curso|tcc|redacao|trabalho"
    r"|seminario|exercicios?|lista de exercicios|enem|vestibular|concurso|ementa|cronograma|semestre|professor\w*"
    r"|aprender|aprendizado|flashcards?|resumo)\b"
)


def motivos(texto: str) -> list[str]:
    """Os grupos de fora de escopo encontrados; vazio se nenhum ou se o assunto aparece como matéria de estudo."""
    t = normalizar(texto)
    achados = [nome for nome, padrao in FORA_DE_ESCOPO.items() if padrao.search(t)]
    return [] if achados and _ESTUDO.search(t) else achados


def avaliar(texto: str) -> Veredito:
    if motivos(texto):
        return Veredito(permitido=False, categoria="OUT_OF_SCOPE", resposta_bloqueio=MENSAGEM_BLOQUEIO)
    return Veredito(permitido=True, categoria="OK")
