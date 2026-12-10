"""Sonda pareada. O gabarito só entra na pontuação, depois de cada predição."""
from time import perf_counter
from typing import Literal

from app.modules.agentes.triagem import decidir_base
from pydantic import BaseModel, ConfigDict


class RotaQA(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    base: Literal["artigos", "materiais"]
    tipo: Literal["plano", "explicacao"]


def avaliar(perguntas, provedor=None):
    linhas = []
    for p in perguntas:
        estrategias = ["decidir_base", "estruturado_nulo"]
        if provedor is not None:
            estrategias.append("estruturado_live")
        for nome in estrategias:
            inicio = perf_counter()
            bruto = erro = None
            rota = {}
            if nome == "decidir_base":
                rota = {"base": decidir_base(p.pergunta, possui_materiais=True)}
            elif nome == "estruturado_nulo":
                rota = RotaQA(base="artigos", tipo="explicacao").model_dump()
            else:
                try:
                    bruto = provedor.consultar(
                        RotaQA, "Escolha base (materiais do aluno ou artigos científicos) e tipo "
                        "(plano de ação ou explicação). O aluno possui materiais.",
                        {"pergunta": p.pergunta},
                    )
                    rota = RotaQA.model_validate_json(bruto).model_dump()
                except Exception as exc:
                    erro = type(exc).__name__
            ms = (perf_counter() - inicio) * 1000
            corrigida = rota or {"base": decidir_base(p.pergunta, True), "tipo": "explicacao"}
            linhas.append(dict(id=p.id, metodo=nome, pergunta=p.pergunta,
                               esperado={"base": p.base, "tipo": p.tipo}, bruto=bruto,
                               predicao=rota, aplicada=corrigida, erro=erro, latencia_ms=ms,
                               chamadas_llm=int(nome == "estruturado_live")))
    return linhas


def resumir(linhas):
    resumo = {}
    for nome in dict.fromkeys(l["metodo"] for l in linhas):
        grupo = [l for l in linhas if l["metodo"] == nome]
        def acuracia(campo, etapa):
            return sum(l[etapa].get(campo) == l["esperado"][campo] for l in grupo) / len(grupo)

        resumo[nome] = {
            "n": len(grupo),
            "acuracia_base_bruta": acuracia("base", "predicao"),
            "acuracia_base_recuperada": acuracia("base", "aplicada"),
            "acuracia_tipo_bruta": acuracia("tipo", "predicao") if nome != "decidir_base" else None,
            "acuracia_tipo_recuperada": acuracia("tipo", "aplicada") if nome != "decidir_base" else None,
            "media_chamadas_llm": sum(l["chamadas_llm"] for l in grupo) / len(grupo),
            "media_latencia_ms": sum(l["latencia_ms"] for l in grupo) / len(grupo),
        }
    return resumo
