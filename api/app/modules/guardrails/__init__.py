"""Guardrails: barreiras que rodam antes do Maestro. Cada barreira devolve um `Veredito` ([0.1]).

A entrada única é `verificar_guardrails` ([4.8]), que encadeia injection, limite clínico, escopo e o gatekeeper.
"""

from .injection import Categoria, FRASE_BLOQUEIO, Veredito, avaliar, envolver_input
from .pipeline import MENSAGEM_INDISPONIVEL, PipelineGuardrails, verificar_guardrails

__all__ = [
    "Categoria", "FRASE_BLOQUEIO", "MENSAGEM_INDISPONIVEL", "PipelineGuardrails", "Veredito", "avaliar",
    "envolver_input", "verificar_guardrails",
]
