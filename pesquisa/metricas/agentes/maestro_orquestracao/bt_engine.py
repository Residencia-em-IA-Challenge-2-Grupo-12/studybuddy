"""Árvore sem estado nos nós. Cada execução mantém cursores e tentativas no blackboard."""
from dataclasses import dataclass, field
from enum import Enum

from .fsm_engine import LimitePassos


class Status(str, Enum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    RUNNING = "RUNNING"


S = Status


@dataclass
class Blackboard:
    traco: list = field(default_factory=list)
    memoria: dict = field(default_factory=dict)
    tick: int = 0


class Node:
    def __init__(self, nome, *filhos):
        self.nome, self.filhos = nome, filhos

    def tick(self, bb):
        status = self.avaliar(bb)
        bb.traco.append({"tick": bb.tick, "no": self.nome, "status": status.value})
        return status

    def render(self, nivel=0):
        linhas = ["  " * nivel + self.nome]
        return "\n".join(linhas + [f.render(nivel + 1) for f in self.filhos])


class Action(Node):
    def __init__(self, nome, funcao):
        super().__init__(nome)
        self.funcao = funcao

    def avaliar(self, bb):
        return self.funcao(bb)


class Condition(Action):
    def avaliar(self, bb):
        return S.SUCCESS if self.funcao(bb) else S.FAILURE


class Sequence(Node):
    def avaliar(self, bb):
        for filho in self.filhos:
            status = filho.tick(bb)
            if status != S.SUCCESS:
                return status
        return S.SUCCESS


class Selector(Node):
    def avaliar(self, bb):
        for filho in self.filhos:
            status = filho.tick(bb)
            if status != S.FAILURE:
                return status
        return S.FAILURE


class Retry(Node):
    def __init__(self, nome, filho, tentativas):
        super().__init__(nome, filho)
        self.tentativas = tentativas

    def avaliar(self, bb):
        status = self.filhos[0].tick(bb)
        if status == S.FAILURE:
            n = bb.memoria.get(self, 0) + 1
            bb.memoria[self] = n
            if n < self.tentativas:
                return S.RUNNING
        if status != S.RUNNING:
            bb.memoria.pop(self, None)
        return status


class BudgetGuard(Node):
    def __init__(self, nome, filho, limite):
        super().__init__(nome, filho)
        self.limite = limite

    def avaliar(self, bb):
        if bb.tick >= self.limite:
            raise LimitePassos("BT")
        bb.tick += 1
        return self.filhos[0].tick(bb)
