from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class ContaOut(BaseModel):
    estudante_id: str
    email: str
    nome: str
    termo_versao: str
    consentido_em: str


class TermoOut(BaseModel):
    versao: str
    texto: str


class ExclusaoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    senha: str = Field(min_length=1, max_length=200, description="Confirma que é a dona da conta.")


class ExclusaoOut(BaseModel):
    excluida: bool = True
    linhas_apagadas: int
    colecao_de_materiais_apagada: bool
    chamadas_de_llm_apagadas: int
