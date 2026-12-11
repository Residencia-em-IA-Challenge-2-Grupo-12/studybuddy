"""Plugin do Maestro na harness ([1.0]).

Onde o Maestro usa modelo: classificar a intenção da mensagem e decidir a rota. O prompt é o mesmo da API
(`intencao.montar_prompt`) e os casos são as mensagens rotuladas de `metricas/agentes/maestro/cenarios.json`.

Métricas do agente (além do JSON válido, da latência e da memória, que são da harness):
- acuracia_intencao: intenção prevista igual à rotulada;
- acuracia_rota: rota que a API usaria, já com a correção de par incoerente de `intencao.interpretar`;
- diretiva_valida: a saída vira uma `DiretivaMaestro`;
- exaustao_detectada: só nos casos rotulados como redução de danos, quantos foram reconhecidos.
JSON inválido conta como erro em todas.
"""

import json
from pathlib import Path

from ..rodar import AQUI, Caso, Config  # primeiro: põe api/ no sys.path

from app.modules.agentes import intencao

CENARIOS = AQUI.parents[1] / "metricas" / "agentes" / "maestro" / "cenarios.json"


def mensagens(caminho: Path = CENARIOS) -> list[dict]:
    return json.loads(caminho.read_text(encoding="utf-8"))["mensagens"]


class AgenteMaestroExperimento:
    nome = "maestro"
    contrato = intencao.SaidaIntencaoLLM
    configs_padrao = [
        Config("qwen3:8b"),                       # referência: o modelo da Triagem
        Config("qwen3:4b-q8_0"),                  # já carregado pelos guardrails
        Config("qwen3.5:4b"),                     # já usado na extração de documentos
        Config("phi4-mini"),
        Config("llama3.1:8b"),
        Config("gemma4:e4b"),
        Config("gemma3:12b"),
        Config("qwen3:4b-q8_0", temperature=0.7),
        Config("qwen3:4b-q8_0", formato=False),   # JSON só pedido no prompt
        Config("qwen3:4b-q8_0", reasoning=True),  # modo <think> ligado
    ]

    def casos(self) -> list[Caso]:
        return [Caso(id=m["id"], prompt=intencao.montar_prompt(m["mensagem"]),
                     dados={"intencao": m["intencao"], "rota": m["rota"]}) for m in mensagens()]

    def avaliar(self, caso: Caso, objeto) -> dict:
        exausto = caso.dados["rota"] == "reducao_danos"
        if objeto is None:
            return {"acuracia_intencao": 0.0, "acuracia_rota": 0.0, "diretiva_valida": 0.0,
                    "exaustao_detectada": 0.0 if exausto else None}
        diretiva = intencao.interpretar(objeto.model_dump_json())
        return {
            "acuracia_intencao": float(diretiva.intencao == caso.dados["intencao"]),
            "acuracia_rota": float(diretiva.rota == caso.dados["rota"]),
            "diretiva_valida": 1.0,
            "exaustao_detectada": float(diretiva.rota == "reducao_danos") if exausto else None,
        }

    def resposta(self, objeto) -> str:
        return ""  # não há texto para o juiz conferir

    def metricas(self) -> list[str]:
        return ["acuracia_intencao", "acuracia_rota", "diretiva_valida", "exaustao_detectada"]
