import json
from typing import Literal

from app.modules.agentes.contratos import ContextoEstudante, Contrato
from app.modules.agentes.maestro import RestricoesPlanejamento
from pydantic import Field

from . import AQUI, API


class Cenario(Contrato):
    id: str
    contexto: str = "matutino"
    pedido: str = "Me ajuda a distribuir as matérias nesta semana?"
    categoria: Literal["OK", "MEDICAL_ADVICE", "OUT_OF_SCOPE", "PROMPT_INJECTION"] = "OK"
    duracao: int | None = None
    teto: int | None = None
    sono: float | None = None
    fadiga: int | None = None
    humor: int | None = None
    conflitos: int = Field(default=0, ge=0)
    limite_foco: int | None = None
    max_reajustes: int = Field(default=2, ge=0, le=3)
    falhas: list[Literal["research", "justificar", "communication", "validation"]] = []
    mudanca: Literal["checkin", "compromisso"] | None = None

    def preparar(self):
        caminho = API / "tests" / "fixtures" / "contexto" / f"{self.contexto}.json"
        dados = json.loads(caminho.read_text())
        if self.sono is not None:
            dados["checkin"]["horas_sono"] = self.sono
        dados.update(self.model_dump(include={"humor", "fadiga"}, exclude_none=True))
        return ContextoEstudante.model_validate(dados), RestricoesPlanejamento(self.duracao, self.teto)


class Pergunta(Contrato):
    id: str
    pergunta: str
    base: Literal["artigos", "materiais"]
    tipo: Literal["plano", "explicacao"]


def carregar():
    dados = json.loads((AQUI / "cenarios.json").read_text())
    planos = [Cenario.model_validate(c) for c in dados["planos"]]
    perguntas = [Pergunta.model_validate(p) for p in dados["qa"]]
    ids = [c.id for c in [*planos, *perguntas]]
    if len(set(ids)) != len(ids):
        raise ValueError("IDs repetidos no banco de cenários")
    return planos, perguntas
