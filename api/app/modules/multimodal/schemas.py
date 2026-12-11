"""Contratos HTTP das rotas multimodais (`/multimodal/*`)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.modules.agentes.contratos import (
    CampoCheckIn,
    DocumentoEnviado,
    Evidencia,
    JanelaExtraida,
    Material,
    Veredito,
)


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


class CheckInAudioOut(BaseModel):
    """Resultado revisável de `POST /multimodal/checkin-audio`, incluindo `veredito` de guardrail."""

    documento: DocumentoEnviado | None = None
    transcricao: str = ""
    energia: int | None = Field(default=None, ge=1, le=5)
    horas_sono: float | None = Field(default=None, ge=0.0, le=24.0)
    estresse: int | None = Field(default=None, ge=1, le=5)
    observacoes: str | None = None
    campos_faltantes: list[CampoCheckIn] = Field(default_factory=list)
    evidencias: dict[CampoCheckIn, Evidencia] = Field(default_factory=dict)
    requer_confirmacao: bool = True
    avisos: list[str] = Field(default_factory=list)
    veredito: Veredito


class TranscricaoOut(BaseModel):
    """Texto de `POST /multimodal/transcrever`. Bloqueada pelos guardrails, a fala não volta: só o `veredito`."""

    transcricao: str = ""
    veredito: Veredito


class DocumentoMetadadosOut(BaseModel):
    """Metadados de um documento enviado pelo estudante (`GET /multimodal/documentos/metadados`)."""

    documento_id: str
    nome_arquivo: str
    tipo: str
    sha256: str = ""
    criado_em: str | None = None
    trechos_indexados: int = Field(default=0, ge=0)
    materiais_vinculados: list[str] = Field(default_factory=list)
