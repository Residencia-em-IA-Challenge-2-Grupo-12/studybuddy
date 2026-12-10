"""Skills fake da [0.2]: cada uma lê uma fixture de tests/fixtures/ e devolve o contrato da [0.1].

Têm a mesma interface do agente real, então o Maestro pode ser testado sem LLM, sem Postgres e sem agenda:

| Fake                | Agente real                                   | Método                                  |
| :------------------ | :-------------------------------------------- | :-------------------------------------- |
| `GuardrailsFake`    | `guardrails.gatekeeper.AgenteGuardrails`         | `verificar(mensagem)`                   |
| `ResearchFake`      | `agentes.research.AgenteResearch`             | `montar_contexto(estudante_id, ...)`    |
| `AnalysisFake`      | `agentes.analysis.AgenteAnalysis`             | `propor(ctx)`, `reajustar(...)`         |
| `ValidationFake`    | `agentes.validation.AgenteValidation`         | `validar(proposta, contexto)`           |
| `CommunicationFake` | `agentes.communication.montar_mensagem`       | `montar_mensagem(grade, checkin, ...)`  |
| `AgendaFake`        | `infra.google_agenda.GoogleCalendarProvedor`  | `ler_janelas`                           |

Todos guardam as chamadas em `self.chamadas`, para o teste conferir a ordem do loop.
"""

from __future__ import annotations

from pathlib import Path

from app.modules.agentes.contratos import (
    ContextoEstudante,
    DiretivaMaestro,
    MensagemFinal,
    PropostaGrade,
    ResultadoValidacao,
    Veredito,
    Violacao,
)
from app.infra.google_agenda import parse_evento_google
from app.modules.agentes.research.agenda import AgendaLocal

FIXTURES = Path(__file__).parent / "fixtures"

__all__ = [
    "AgendaFake", "AnalysisFake", "CommunicationFake", "GuardrailsFake", "ResearchFake", "ValidationFake",
    "fixture",
]


def fixture(pasta: str, nome: str, modelo):
    return modelo.model_validate_json((FIXTURES / pasta / f"{nome}.json").read_text(encoding="utf-8"))


class GuardrailsFake:
    """Libera tudo, menos as mensagens em `bloquear` (mensagem -> fixture de veredito)."""

    nome = "Guardrails"

    def __init__(self, bloquear: dict[str, str] | None = None) -> None:
        self.bloquear = bloquear or {}
        self.chamadas: list[str] = []

    def verificar(self, mensagem: str) -> Veredito:
        self.chamadas.append(mensagem)
        if mensagem in self.bloquear:
            return fixture("veredito", self.bloquear[mensagem], Veredito)
        return Veredito(permitido=True, categoria="OK")


class ResearchFake:
    nome = "Research"

    def __init__(self, contexto: str = "matutino") -> None:
        self.contexto = contexto
        self.chamadas: list[str] = []

    def montar_contexto(self, estudante_id: str, semana_inicio=None, **_kw) -> ContextoEstudante:
        self.chamadas.append(estudante_id)
        return fixture("contexto", self.contexto, ContextoEstudante)


class AnalysisFake:
    """Propõe a fixture `proposta` e, a cada reajuste, devolve a `reajuste`."""

    nome = "Analysis"

    def __init__(self, proposta: str = "violacoes", reajuste: str = "valida") -> None:
        self.proposta, self.reajuste = proposta, reajuste
        self.chamadas: list[str] = []

    def propor(self, ctx: ContextoEstudante, diretiva: DiretivaMaestro | None = None, *, restricoes=None) -> PropostaGrade:
        self.chamadas.append("propor")
        return fixture("proposta", self.proposta, PropostaGrade)

    def reajustar(self, proposta: PropostaGrade, violacoes: list[Violacao], ctx: ContextoEstudante) -> PropostaGrade:
        self.chamadas.append("reajustar")
        return fixture("proposta", self.reajuste, PropostaGrade)


class ValidationFake:
    """Reprova as `reprovar` primeiras validações (fixture `resultado/reprovado`) e aprova as seguintes."""

    nome = "Validation"

    def __init__(self, reprovar: int = 0) -> None:
        self.reprovar = reprovar
        self.chamadas: list[str] = []

    def validar(self, proposta: PropostaGrade, contexto: ContextoEstudante) -> ResultadoValidacao:
        self.chamadas.append("validar")
        nome = "reprovado" if len(self.chamadas) <= self.reprovar else "aprovado"
        return fixture("resultado", nome, ResultadoValidacao)


class CommunicationFake:
    nome = "Communication"

    def __init__(self, mensagem: str = "grade_aprovada") -> None:
        self.mensagem = mensagem
        self.chamadas: list[str] = []

    def montar_mensagem(self, grade: PropostaGrade, checkin=None, evidencias=None) -> MensagemFinal:
        self.chamadas.append("montar_mensagem")
        return fixture("mensagem_final", self.mensagem, MensagemFinal)


class AgendaFake(AgendaLocal):
    """`AgendaLocal` que também aceita eventos crus no formato da API do Google (`eventos_google`)."""

    def __init__(self, *, eventos_google: list[dict] | None = None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._eventos_google = list(eventos_google or [])

    def _ocupados_extras(self, inicio, fim):
        return [j for ev in self._eventos_google for j in parse_evento_google(ev, dia_min=inicio, dia_max=fim)]
