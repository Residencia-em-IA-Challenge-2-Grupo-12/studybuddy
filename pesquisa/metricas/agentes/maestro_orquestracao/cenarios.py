import json
from typing import Literal

from app.modules.agentes.contratos import ContextoEstudante, Contrato, Janela, Material
from app.modules.agentes.maestro import RestricoesPlanejamento
from pydantic import Field

from . import AQUI, API


class Cenario(Contrato):
    id: str
    estrato: Literal["knapsack"] | None = None
    materiais: list[Material] | None = None
    livres: list[Janela] | None = None
    picos: list[Janela] | None = None
    contexto: str = "matutino"
    desfecho: Literal["plano", "inviavel", "indisponivel"] = "plano"
    pedido: str = "Me ajuda a distribuir as matérias nesta semana?"
    categoria: Literal["OK", "MEDICAL_ADVICE", "OUT_OF_SCOPE", "PROMPT_INJECTION"] = "OK"
    rota: Literal["planejar", "reajustar", "reducao_danos"] = "planejar"
    repeticoes_falha: int = Field(default=1, ge=1, le=3)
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
        dados.update(self.model_dump(include={"humor", "fadiga", "materiais", "livres", "picos"}, exclude_none=True))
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


def carregar_reserva():
    """Combinações definidas separadamente do conjunto da fase 1."""
    return [Cenario.model_validate(c) for c in json.loads((AQUI / "reserva.json").read_text())]


def estrato(caso):
    if caso.categoria != "OK":
        return "bloqueio"
    if caso.estrato:
        return caso.estrato
    if caso.mudanca:
        return "mudanca"
    if caso.falhas:
        return "falha"
    if caso.limite_foco or caso.teto == 0:
        return "sobrecarga"
    if caso.conflitos:
        return "reajuste"
    if caso.fadiga or caso.humor or caso.sono:
        return "descanso"
    return "rotina"
