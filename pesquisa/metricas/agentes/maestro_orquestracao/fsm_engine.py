"""O controlador avança apenas por arestas declaradas e consome um passo por aresta."""
from enum import Enum, auto


class EstadoMaestro(Enum):
    GUARDA = auto()
    RESEARCH = auto()
    CONTEXTO_LOCAL = auto()
    DIRETIVA = auto()
    PROPOSTA = auto()
    VALIDACAO = auto()
    REPETIR_VALIDACAO = auto()
    REVISAO = auto()
    REAJUSTE = auto()
    DEGRADACAO_CONTROLADA = auto()
    JUSTIFICAR = auto()
    TECNICA_PADRAO = auto()
    COMUNICAR = auto()
    MENSAGEM_PADRAO = auto()
    FIM = auto()


E = EstadoMaestro
TRANSICOES = {
    (E.GUARDA, "liberado"): E.RESEARCH,
    (E.GUARDA, "bloqueado"): E.FIM,
    (E.RESEARCH, "ok"): E.DIRETIVA,
    (E.RESEARCH, "falha"): E.CONTEXTO_LOCAL,
    (E.CONTEXTO_LOCAL, "ok"): E.DIRETIVA,
    (E.DIRETIVA, "ok"): E.PROPOSTA,
    (E.PROPOSTA, "ok"): E.VALIDACAO,
    (E.VALIDACAO, "contexto_alterado"): E.DIRETIVA,
    (E.REPETIR_VALIDACAO, "contexto_alterado"): E.DIRETIVA,
    (E.VALIDACAO, "falha"): E.REPETIR_VALIDACAO,
    (E.REPETIR_VALIDACAO, "aprovado"): E.JUSTIFICAR,
    (E.REPETIR_VALIDACAO, "reprovado"): E.REVISAO,
    (E.VALIDACAO, "aprovado"): E.JUSTIFICAR,
    (E.VALIDACAO, "reprovado"): E.REVISAO,
    (E.REVISAO, "reajustar"): E.REAJUSTE,
    (E.REVISAO, "reduzir"): E.DEGRADACAO_CONTROLADA,
    (E.REVISAO, "encerrar"): E.MENSAGEM_PADRAO,
    (E.REAJUSTE, "ok"): E.VALIDACAO,
    (E.DEGRADACAO_CONTROLADA, "ok"): E.PROPOSTA,
    (E.JUSTIFICAR, "ok"): E.COMUNICAR,
    (E.JUSTIFICAR, "falha"): E.TECNICA_PADRAO,
    (E.TECNICA_PADRAO, "ok"): E.COMUNICAR,
    (E.COMUNICAR, "ok"): E.FIM,
    (E.COMUNICAR, "falha"): E.MENSAGEM_PADRAO,
    (E.MENSAGEM_PADRAO, "ok"): E.FIM,
}


class LimitePassos(RuntimeError):
    pass


def percorrer(despachar, traco, limite, *, inicio=E.GUARDA):
    estado = inicio
    for _ in range(limite):
        evento = despachar(estado)
        destino = TRANSICOES[estado, evento]
        traco.append({"origem": estado.name, "evento": evento, "destino": destino.name})
        if destino is E.FIM:
            return
        estado = destino
    raise LimitePassos("FSM")
