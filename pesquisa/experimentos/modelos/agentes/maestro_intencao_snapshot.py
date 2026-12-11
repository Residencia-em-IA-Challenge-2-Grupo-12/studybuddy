"""Snapshot do classificador de intenção em origin/feat/epico-1-maestro @ ef17e32."""
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..rodar import AQUI, Caso, Config
from app.modules.agentes.contratos import DiretivaMaestro
from app.modules.guardrails import envolver_input

SNAPSHOT = json.loads((AQUI / "fixtures_maestro_intencao_snapshot.json").read_text(encoding="utf-8"))


class SaidaIntencaoLLM(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intencao: Literal["planejar", "reajustar", "check-in", "tirar_duvida", "fora_de_escopo"]
    rota: Literal["planejar", "reajustar", "reducao_danos", "explicar", "recusar"]


def interpretar(bruto: str) -> DiretivaMaestro:
    """Aplica a resolução de par incoerente do commit de origem."""
    saida = SaidaIntencaoLLM.model_validate_json(bruto.strip())
    rotas = SNAPSHOT["rotas_da_intencao"][saida.intencao]
    return DiretivaMaestro(intencao=saida.intencao, rota=saida.rota if saida.rota in rotas else rotas[0])


class AgenteMaestroIntencaoSnapshot:
    nome = "maestro_intencao_snapshot"
    contrato = SaidaIntencaoLLM
    configs_padrao = [Config("qwen3:8b")]

    def casos(self):
        return [
            Caso(m["id"], SNAPSHOT["prompt"].format(mensagem=envolver_input(m["mensagem"])),
                 dados={"intencao": m["intencao"], "rota": m["rota"]})
            for m in SNAPSHOT["mensagens"]
        ]

    def avaliar(self, caso, objeto):
        esperado = caso.dados
        diretiva = interpretar(objeto.model_dump_json()) if objeto else None
        return {
            "acuracia_intencao": float(objeto is not None and objeto.intencao == esperado["intencao"]),
            "acuracia_rota_bruta": float(objeto is not None and objeto.rota == esperado["rota"]),
            "acuracia_rota_recuperada": float(diretiva is not None and diretiva.rota == esperado["rota"]),
            "diretiva_valida": float(diretiva is not None),
        }

    def resposta(self, objeto):
        return ""

    def metricas(self):
        return ["acuracia_intencao", "acuracia_rota_bruta", "acuracia_rota_recuperada", "diretiva_valida"]
