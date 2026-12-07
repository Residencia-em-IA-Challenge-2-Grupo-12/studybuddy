"""Contratos HTTP das rotas multimodais (`/multimodal/extrair` e `/multimodal/confirmar`)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.agentes.contratos import DocumentoEnviado, JanelaExtraida, Material


class ConfirmarExtracaoIn(BaseModel):
    """Payload de confirmação do estudante após revisão (`POST /multimodal/confirmar`)."""

    model_config = ConfigDict(extra="forbid")

    documento: DocumentoEnviado
    materiais: list[Material] = Field(default_factory=list)
    janelas: list[JanelaExtraida] = Field(default_factory=list)


class ConfirmarExtracaoOut(BaseModel):
    """Resumo da persistência no acervo do estudante e na coleção vetorial isolada."""

    documento_id: str
    materiais_salvos: int = Field(ge=0)
    prazos_salvos: int = Field(ge=0)
    compromissos_salvos: int = Field(ge=0)
    colecao_vetorial: str
    trechos_indexados: int = Field(ge=0)
    tempo_processamento_s: float = Field(ge=0.0)
    materiais: list[Material]
    janelas: list[JanelaExtraida] = Field(default_factory=list)
