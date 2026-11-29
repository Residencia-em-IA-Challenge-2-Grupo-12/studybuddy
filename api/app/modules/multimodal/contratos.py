"""Contratos Pydantic da extração multimodal ([6.1]).

Define o esquema estruturado de saída para extração de compromissos acadêmicos
(disciplina, tipo, prazo, horário e evidência textual) a partir de PDFs
escaneados, PDFs híbridos e imagens.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TipoEventoEstudo = Literal[
    "prova",
    "trabalho",
    "entrega",
    "seminario",
    "aula",
    "leitura",
    "monitoria",
    "outro",
]


class ItemExtraido(BaseModel):
    model_config = ConfigDict(extra="forbid")

    disciplina: str = Field(
        min_length=1,
        description="Nome da disciplina ou matéria conforme consta no documento.",
    )
    tipo: TipoEventoEstudo = Field(
        description="Tipo do compromisso acadêmico (prova, trabalho, entrega, seminario, aula, leitura, monitoria ou outro).",
    )
    prazo: str | None = Field(
        default=None,
        description="Data exata no formato ISO YYYY-MM-DD (ex.: 2026-12-10), ou null se não constar.",
    )
    horario: str | None = Field(
        default=None,
        description="Horário no formato HH:MM ou faixa HH:MM-HH:MM (ex.: 19:00-21:00), ou null se não constar.",
    )
    evidencia: str = Field(
        min_length=1,
        description="Trecho literal curto copiado do documento que comprova os campos extraídos.",
    )


class ExtracaoDocumento(BaseModel):
    model_config = ConfigDict(extra="forbid")

    itens: list[ItemExtraido] = Field(
        description="Lista de compromissos, prazos, avaliações, aulas ou entregas identificados no documento.",
    )
    observacoes: str | None = Field(
        default=None,
        description="Observações breves sobre trechos ilegíveis ou ressalvas do documento, se houver.",
    )
