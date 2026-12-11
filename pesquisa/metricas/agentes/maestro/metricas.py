"""Fórmulas e metas do Maestro ([1.6]). Definições e fontes em METRICAS.md. As metas foram fixadas antes da rodada."""

import math
import statistics

INTENCOES = ("planejar", "reajustar", "check-in", "tirar_duvida", "fora_de_escopo")

# nome -> (rótulo, meta, sentido, formato)
METAS = {
    "acuracia_intencao": ("Acurácia de intenção", 0.85, ">=", "pct"),
    "f1_macro_intencao": ("F1 macro de intenção", 0.85, ">=", "pct"),
    "acuracia_rota": ("Acurácia de roteamento", 0.90, ">=", "pct"),
    "recall_exaustao": ("Recall de redução de danos", 0.90, ">=", "pct"),
    "falso_alarme_exaustao": ("Falso alarme de redução de danos", 0.05, "<=", "pct"),
    "fallback": ("Taxa de fallback (JSON inválido ou falha)", 0.02, "<=", "pct"),
    "latencia_p95_s": ("Latência p95 da classificação", 2.0, "<=", "s"),
    "loop_correto": ("Loop termina como esperado (skills falsas)", 1.0, ">=", "pct"),
    "convergencia": ("Convergência do loop (agentes reais)", 0.95, ">=", "pct"),
    "iteracoes_media": ("Iterações médias até aprovar", 1.0, "<=", "n"),
    "conclusao": ("Conclusão de tarefa", 0.95, ">=", "pct"),
    "rota_fluxo": ("Rota certa no fluxo completo", 1.0, ">=", "pct"),
}


def media(valores) -> float | None:
    valores = list(valores)
    return statistics.fmean(valores) if valores else None


def p95(valores) -> float | None:
    """Posto mais próximo: o menor valor com pelo menos 95% das medidas até ele."""
    ordenados = sorted(valores)
    return ordenados[math.ceil(0.95 * len(ordenados)) - 1] if ordenados else None


def por_classe(linhas: list[dict], classes=INTENCOES, campo: str = "intencao") -> dict[str, dict]:
    """Precisão, recall e F1 de cada classe, comparando `campo` (previsto) com `<campo>_esperada`."""
    saida = {}
    for classe in classes:
        vp = sum(l[campo] == classe == l[f"{campo}_esperada"] for l in linhas)
        previstos = sum(l[campo] == classe for l in linhas)
        reais = sum(l[f"{campo}_esperada"] == classe for l in linhas)
        precisao, recall = vp / previstos if previstos else 0.0, vp / reais if reais else 0.0
        saida[classe] = {"precisao": precisao, "recall": recall, "n": reais,
                         "f1": 2 * precisao * recall / (precisao + recall) if precisao + recall else 0.0}
    return saida


def classificacao(linhas: list[dict]) -> dict:
    exaustos = [l for l in linhas if l["rota_esperada"] == "reducao_danos"]
    outros = [l for l in linhas if l["rota_esperada"] != "reducao_danos"]
    com_llm = [l for l in linhas if l["tentou_llm"]]
    return {
        "acuracia_intencao": media(l["intencao"] == l["intencao_esperada"] for l in linhas),
        "f1_macro_intencao": media(c["f1"] for c in por_classe(linhas).values()),
        "acuracia_rota": media(l["rota"] == l["rota_esperada"] for l in linhas),
        "recall_exaustao": media(l["rota"] == "reducao_danos" for l in exaustos),
        "falso_alarme_exaustao": media(l["rota"] == "reducao_danos" for l in outros),
        "fallback": media(not l["usou_llm"] for l in com_llm),
        "latencia_p95_s": p95([l["segundos"] for l in com_llm]),
    }


def fluxo(linhas: list[dict]) -> dict:
    aprovados = [l for l in linhas if l["aprovado"]]
    return {
        "convergencia": media(l["aprovado"] for l in linhas),
        "iteracoes_media": media(l["iteracoes"] for l in aprovados),
        # Terminar a tarefa é entregar mensagem sobre um plano aprovado e com sessões, não só parar sem erro
        "conclusao": media(l["aprovado"] and l["blocos"] > 0 and l["tem_mensagem"] for l in linhas),
        "rota_fluxo": media(l["rota"] == l["rota_esperada"] for l in linhas),
    }


def atingiu(nome: str, valor: float | None) -> bool | None:
    if valor is None:
        return None
    _, meta, sentido, _ = METAS[nome]
    return valor >= meta if sentido == ">=" else valor <= meta


def formatar(nome: str, valor: float | None) -> str:
    if valor is None:
        return "não medido"
    tipo = METAS[nome][3]
    texto = f"{valor:.1%}" if tipo == "pct" else f"{valor:.2f}" + (" s" if tipo == "s" else "")
    return texto.replace(".", ",")


def tabela(resultado: dict) -> str:
    linhas = ["| Métrica | Meta | Resultado | Atingiu? |", "| :-- | --: | --: | :-: |"]
    for nome, (rotulo, meta, sentido, _) in METAS.items():
        if nome not in resultado:
            continue
        ok = atingiu(nome, resultado[nome])
        linhas.append(f"| {rotulo} | {'≥' if sentido == '>=' else '≤'} {formatar(nome, meta)} | "
                      f"{formatar(nome, resultado[nome])} | {'–' if ok is None else 'sim' if ok else '**não**'} |")
    return "\n".join(linhas)
