"""O roteador só sugere uma ação. A máquina controla as permissões e a ordem das skills."""
import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError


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
        from app.core.config import Settings, carregar_perfis
        from app.infra.llm import ProvedorLLM

        nome = {"ollama": "ollama", "muse": "muse-ember-1.1"}[perfil]
        config = Settings(llm_perfil=nome, llm_provedor=carregar_perfis()[nome]["provedor"])
        self.provedor = ProvedorLLM(config)
        self.config = config
        self.modelos = {}

    def consultar(self, esquema, instrucao, dados):
        if esquema not in self.modelos:
            self.modelos[esquema] = self.provedor.chat(
                self.config.ollama_triagem_model, formato=esquema.model_json_schema(),
                timeout=self.config.ollama_timeout_llm, max_tokens=getattr(esquema, "tokens_saida", 160),
            )
        resposta = self.modelos[esquema].invoke([
            ("system", instrucao), ("human", json.dumps(dados, ensure_ascii=False))
        ])
        return resposta.content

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
