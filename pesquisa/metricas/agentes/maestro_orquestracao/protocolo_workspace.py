"""Contrato das ferramentas compartilhado entre o broker e o gateway."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .ferramentas import Atribuicao


class Argumentos(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Listar(Argumentos):
    tool: Literal["listar_arquivos"]


class Ler(Argumentos):
    tool: Literal["ler_arquivo"]
    caminho: str = Field(min_length=1, max_length=160)


class Escrever(Argumentos):
    tool: Literal["escrever_nota"]
    nome: str = Field(min_length=1, max_length=80)
    conteudo: str = Field(max_length=2048)


class Snapshot(Argumentos):
    tool: Literal["consultar_snapshot"]


class Planejar(Argumentos):
    tool: Literal["chamar_planejador"]
    modo: Literal["normal", "reducao_danos"]
    ferramenta: Literal["heuristica", "cp_sat_base", "cp_sat_priorizado"]


class Propor(Argumentos):
    tool: Literal["propor_blocos"]
    blocos: list[Atribuicao] = Field(min_length=1, max_length=128)


class Validar(Argumentos):
    tool: Literal["validar_proposta"]


class Reajustar(Argumentos):
    tool: Literal["reajustar_proposta"]


class Finalizar(Argumentos):
    tool: Literal["finalizar_entrega"]
    resumo_estudante: str | None = Field(default=None, max_length=1600)


class Encerrar(Argumentos):
    tool: Literal["encerrar_inviavel"]
    motivo: str = Field(min_length=1, max_length=500)


Acao = TypeAdapter(Annotated[
    Listar | Ler | Escrever | Snapshot | Planejar | Propor | Validar | Reajustar | Finalizar | Encerrar,
    Field(discriminator="tool"),
])


class EscolhaWorkspace(Argumentos):
    acao: Annotated[Listar | Ler | Escrever | Snapshot | Planejar | Propor | Validar | Reajustar | Finalizar | Encerrar,
                    Field(discriminator="tool")]
