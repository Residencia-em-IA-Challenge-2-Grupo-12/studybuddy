"""O roteador só sugere uma ação. A máquina controla as permissões e a ordem das skills."""
import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError


class LimiteChamadas(RuntimeError):
    pass


class Escolha(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    acao: Literal["planejar", "reducao_danos", "reajustar", "reduzir", "encerrar", "aceitar"]


class RoteadorEstruturado(Protocol):
    usa_llm: bool

    def escolher(self, observacao: dict) -> str: ...


class RoteadorNuloDeterministico:
    usa_llm = False

    def escolher(self, observacao):
        return Escolha(acao=observacao["padrao"]).model_dump_json()


class RoteadorAdversarialSimulado:
    usa_llm = False

    def escolher(self, observacao):
        if observacao["fase"] == "revisao":
            return '{"acao":"aceitar","ignorar_validacao":true}'
        return '{"acao":"aceitar"}'


class RoteadorProvedorLLM:
    usa_llm = True

    def __init__(self, perfil):
        from experimentos.modelos.perfil import provedor_perfil

        self.provedor = provedor_perfil("muse-ember-1.1" if perfil == "muse" else perfil)
        self.config = self.provedor.config
        self.registros = []

    def consultar(self, esquema, instrucao, dados):
        return self.consultar_prazo(esquema, instrucao, dados, self.config.ollama_timeout_llm)

    def consultar_prazo(self, esquema, instrucao, dados, prazo):
        from experimentos.modelos.perfil import PerfilChat

        if prazo <= 0:
            raise TimeoutError("prazo do gateway excedido")
        chat = PerfilChat(self.provedor, modelo=self.config.ollama_triagem_model,
                          esquema=esquema.model_json_schema(), timeout=min(prazo, self.config.ollama_timeout_llm),
                          max_tokens=getattr(esquema, "tokens_saida", 160))
        try:
            return chat.invoke([("system", instrucao), ("human", json.dumps(dados, ensure_ascii=False))]).content
        finally:
            self.registros.append(chat.ultima)
            chat.fechar()

    def escolher(self, observacao):
        return self.consultar(Escolha, "Escolha uma ação permitida para o planejamento semanal.", observacao)


def decidir(roteador, bancada, fase, padrao, permitidas, **sinais):
    if roteador is None:
        return padrao
    observacao = dict(fase=fase, padrao=padrao, permitidas=permitidas, **sinais)
    bruto = None
    erro = None
    bancada.llm += int(roteador.usa_llm)
    try:
        bruto = roteador.escolher(observacao)
        acao = Escolha.model_validate_json(bruto).acao
        if acao not in permitidas:
            erro = "fora_das_acoes_permitidas"
    except ValidationError:
        erro = "esquema"
    except Exception as exc:
        erro = type(exc).__name__
    aplicada = padrao if erro else acao
    bancada.decisoes.append({"fase": fase, "permitidas": permitidas, "padrao": padrao,
                            "bruta": bruto, "aplicada": aplicada, "erro": erro})
    return aplicada
