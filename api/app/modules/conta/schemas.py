from __future__ import annotations

import re
from typing import Literal

from app.modules.agentes.contratos import Material
from app.modules.estudante.modelos import (
    CompromissoFixo, MetaEstudo, PerfilEstudante, PlanoConfirmado,
    RegistroCheckIn, RegistroHistoricoEstudo,
)

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _email(valor: str) -> str:
    valor = valor.strip().lower()
    if not _EMAIL.match(valor):
        raise ValueError("e-mail inválido")
    return valor


class CadastroIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    senha: str = Field(min_length=8, max_length=200)
    nome: str = Field(default="", max_length=120)
    consentimento: bool = Field(description="Aceite explícito do termo (RNF08). Sem ele não há cadastro.")
    termo_versao: str = Field(min_length=1, max_length=40)

    _norm = field_validator("email")(classmethod(lambda cls, v: _email(v)))


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    senha: str = Field(min_length=1, max_length=200)

    _norm = field_validator("email")(classmethod(lambda cls, v: _email(v)))


class SessaoOut(BaseModel):
    estudante_id: str
    token: str
    expira_em: str


class AtualizarPerfilIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nome: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    senha_atual: str | None = Field(default=None, min_length=1, max_length=200)
    nova_senha: str | None = Field(default=None, min_length=8, max_length=200)

    @field_validator("email")
    @classmethod
    def _validar_email(cls, v: str | None) -> str | None:
        return None if v is None else _email(v)

    @field_validator("nome")
    @classmethod
    def _validar_nome(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()

    @model_validator(mode="after")
    def _validar_troca_senha(self) -> AtualizarPerfilIn:
        if (self.senha_atual is None) != (self.nova_senha is None):
            raise ValueError("Para trocar a senha, informe senha_atual e nova_senha.")
        return self


class ContaOut(BaseModel):
    estudante_id: str
    email: str
    nome: str
    termo_versao: str
    consentido_em: str
    tem_senha: bool = True
    lgpd_pendente: bool = False
    consentimento_ativo: bool = True
    consentimento_revogado_em: str | None = None


class AceitarConsentimentoIn(BaseModel):
    termo_versao: str = Field(min_length=1, max_length=40)


class AgendaExportacaoOut(BaseModel):
    leitura_conectada: bool
    escrita_conectada: bool
    provedor_escrita: Literal["nenhum", "google_calendar", "calendarpit"]


class ExportacaoContaOut(BaseModel):
    conta: ContaOut
    perfil: PerfilEstudante | None
    materiais: list[Material]
    compromissos: list[CompromissoFixo]
    metas: list[MetaEstudo]
    checkins: list[RegistroCheckIn]
    historico_estudo: list[RegistroHistoricoEstudo]
    planos_confirmados: list[PlanoConfirmado]
    agenda: AgendaExportacaoOut


class TermoOut(BaseModel):
    versao: str
    texto: str


class ExclusaoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    senha: str | None = Field(default=None, min_length=1, max_length=200)


class ExclusaoOut(BaseModel):
    excluida: bool = True
    linhas_apagadas: int
    colecao_de_materiais_apagada: bool
    chamadas_de_llm_apagadas: int
