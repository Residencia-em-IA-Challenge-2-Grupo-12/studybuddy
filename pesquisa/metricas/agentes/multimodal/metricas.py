"""Fórmulas puras e determinísticas das métricas de extração multimodal e QA de material ([6.7]).

Definições formais, justificativas e fontes bibliográficas estão em `METRICAS.md`.
Não depende de nenhum outro agente (`Analysis`, `Validation`, `Communication`, `Research` ou `Maestro`).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from langchain_core.documents import Document

from .cenarios import CasoExtracao, CasoPerguntaMaterial

from app.modules.agentes.contratos import (
    Evidencia,
    JanelaExtraida,
    MaterialExtraido,
    ResultadoExtracao,
)
from app.modules.multimodal.verificador_evidencia import (
    evidencia_sustenta_data,
    normalizar_busca,
    trecho_existe_na_pagina,
)
from app.modules.rag.verificador import e_recusa, verificar as verificar_citacoes

CAMPOS_MATERIAL = ("disciplina", "titulo", "carga", "horas_estimadas", "dificuldade", "prazo")
GRUPOS_DEGRADADOS_LEGIVEIS = frozenset({"pdf_escaneado", "imagem_degradada"})
GRUPOS_LIMPOS = frozenset({"pdf_limpo", "imagem_nitida"})

_PADRAO_CITACAO_PDF = re.compile(
    r"\[\s*Fonte\s*:\s*([^\],;]+?\.(?:pdf|docx|pptx|txt|md))\s*,\s*p(?:[aá]g(?:ina)?|\.)?\s*(\d+)\s*\]",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Meta:
    chave: str
    nome: str
    alvo: str
    ok: Callable[[float], bool]
    fmt: str = "pct"  # pct | pp | ms | num


METAS_MULTIMODAL: tuple[Meta, ...] = (
    Meta("contrato_valido", "M1. Validade do contrato (ResultadoExtracao)", "100%", lambda v: v >= 1.0),
    Meta("precisao_campo", "M2. Precisão por campo", "≥ 85%", lambda v: v >= 0.85),
    Meta("recall_campo", "M2. Recall por campo", "≥ 80%", lambda v: v >= 0.80),
    Meta("f1_campo", "M2. F1 por campo", "≥ 82%", lambda v: v >= 0.82),
    Meta("anls_texto", "M3. ANLS de texto extraído (τ=0.5)", "≥ 85%", lambda v: v >= 0.85),
    Meta("datas_exatas", "M4. Datas exatas (prazos + janelas ISO)", "≥ 95%", lambda v: v >= 0.95),
    Meta("evidencia_valida", "M5. Evidência válida no documento", "≥ 95%", lambda v: v >= 0.95),
    Meta("taxa_alucinacao", "M6. Taxa de alucinação", "≤ 5%", lambda v: v <= 0.05),
    Meta("taxa_confirmacao", "M7. Taxa de confirmação (requer_confirmacao)", "10%–55%", lambda v: 0.10 <= v <= 0.55),
    Meta(
        "recall_confirmacao_incertos",
        "M7. Recall de confirmação em itens incertos",
        "≥ 90%",
        lambda v: v >= 0.90,
    ),
    Meta("queda_robustez", "M8. Queda de robustez (limpo → degradado)", "≤ 15 pp", lambda v: v <= 0.15, fmt="pp"),
    Meta("abstencao_ilegivel", "M8. Abstenção segura em ilegíveis", "100%", lambda v: v >= 1.0),
    Meta("latencia_p50_ms", "M10. Latência de extração p50", "–", lambda v: True, fmt="ms"),
    Meta("latencia_p95_ms", "M10. Latência de extração p95", "≤ 15000 ms", lambda v: v <= 15000.0, fmt="ms"),
)

METAS_PERGUNTAS_MATERIAL: tuple[Meta, ...] = (
    Meta("citacao_pagina_correta", "M9. Citação com arquivo e página exatos", "≥ 90%", lambda v: v >= 0.90),
    Meta("fidelidade_material", "M9. Fidelidade ao material recuperado", "≥ 90%", lambda v: v >= 0.90),
    Meta("recusa_fora_material", "M9. Recusa fora do material (porteiro)", "≥ 95%", lambda v: v >= 0.95),
)


def percentil(valores: Sequence[float], p: float) -> float:
    if not valores:
        return 0.0
    ordenados = sorted(valores)
    pos = (len(ordenados) - 1) * p / 100.0
    baixo, alto = math.floor(pos), math.ceil(pos)
    return ordenados[baixo] + (ordenados[alto] - ordenados[baixo]) * (pos - baixo)


def precisao_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precisao = tp / (tp + fp) if (tp + fp) > 0 else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) > 0 else (1.0 if fp == 0 else 0.0)
    f1 = (2 * precisao * recall / (precisao + recall)) if (precisao + recall) > 0 else 0.0
    return precisao, recall, f1


def distancia_levenshtein(a: str, b: str) -> int:
    """Distância de edição de Levenshtein (programação dinâmica O(min(|a|, |b|)) em memória)."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    if len(a) < len(b):
        a, b = b, a
    anterior = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        atual = [i]
        for j, ch_b in enumerate(b, start=1):
            custo = 0 if ch_a == ch_b else 1
            atual.append(min(anterior[j] + 1, atual[j - 1] + 1, anterior[j - 1] + custo))
        anterior = atual
    return anterior[-1]


def similaridade_anls(pred: str, gold: str, tau: float = 0.5) -> float:
    """ANLS (Biten et al. 2019; Mathew et al. 2021) após normalização de acentos/caixa/espaços."""
    p = normalizar_busca(pred)
    g = normalizar_busca(gold)
    if not p and not g:
        return 1.0
    if not p or not g:
        return 0.0
    sim = 1.0 - (distancia_levenshtein(p, g) / max(len(p), len(g)))
    return sim if sim >= tau else 0.0


def contrato_extracao_valido(res: ResultadoExtracao) -> bool:
    try:
        return ResultadoExtracao.model_validate_json(res.model_dump_json()) == res
    except ValueError:
        return False


def _texto_para_evidencia(ev: Evidencia, texto_fonte: dict[int, str], tipo_doc: str) -> str | None:
    if tipo_doc == "pdf" and ev.pagina is not None:
        return texto_fonte.get(ev.pagina)
    return "\n".join(t for t in texto_fonte.values() if t)


def evidencia_eh_valida(ev: Evidencia, texto_fonte: dict[int, str], tipo_doc: str) -> bool:
    alvo = _texto_para_evidencia(ev, texto_fonte, tipo_doc)
    if not alvo:
        return False
    return trecho_existe_na_pagina(ev.trecho, alvo)


def _similaridade_material(pred: MaterialExtraido, gold: MaterialExtraido) -> float:
    s_disc = similaridade_anls(pred.disciplina, gold.disciplina)
    s_tit = similaridade_anls(pred.titulo, gold.titulo)
    return 0.6 * s_disc + 0.4 * s_tit


def _parear_materiais(
    preditos: Sequence[MaterialExtraido],
    esperados: Sequence[MaterialExtraido],
    limiar: float = 0.5,
) -> tuple[list[tuple[MaterialExtraido, MaterialExtraido]], list[MaterialExtraido], list[MaterialExtraido]]:
    candidatos: list[tuple[float, int, int]] = []
    for i, p in enumerate(preditos):
        for j, g in enumerate(esperados):
            sim = _similaridade_material(p, g)
            if sim >= limiar:
                candidatos.append((sim, i, j))
    candidatos.sort(key=lambda x: x[0], reverse=True)

    usados_p: set[int] = set()
    usados_g: set[int] = set()
    pares: list[tuple[MaterialExtraido, MaterialExtraido]] = []
    for _, i, j in candidatos:
        if i not in usados_p and j not in usados_g:
            usados_p.add(i)
            usados_g.add(j)
            pares.append((preditos[i], esperados[j]))

    extras_p = [p for i, p in enumerate(preditos) if i not in usados_p]
    omitidos_g = [g for j, g in enumerate(esperados) if j not in usados_g]
    return pares, extras_p, omitidos_g


def _chave_janela(j: JanelaExtraida) -> tuple:
    return (j.janela.dia, j.janela.inicio, j.janela.fim, j.tipo)


def _campo_acertou(campo: str, pred: MaterialExtraido, gold: MaterialExtraido) -> bool:
    if campo == "disciplina":
        return similaridade_anls(pred.disciplina, gold.disciplina) >= 0.5
    if campo == "titulo":
        return similaridade_anls(pred.titulo, gold.titulo) >= 0.5
    if campo == "carga":
        return pred.carga == gold.carga
    if campo == "horas_estimadas":
        diff = abs(pred.horas_estimadas - gold.horas_estimadas)
        return diff <= 0.5 or (gold.horas_estimadas > 0 and diff / gold.horas_estimadas <= 0.25)
    if campo == "dificuldade":
        return abs(pred.dificuldade - gold.dificuldade) <= 1
    if campo == "prazo":
        return pred.prazo == gold.prazo
    return False


def avaliar_extracao_caso(
    predito: ResultadoExtracao,
    caso: CasoExtracao,
    *,
    latencia_ms: float = 0.0,
) -> dict:
    """Compara `predito` contra `caso.esperado` e `caso.texto_fonte`, retornando contadores brutos."""
    esperado = caso.esperado
    texto_fonte = caso.texto_fonte
    texto_completo = "\n".join(t for t in texto_fonte.values() if t)

    contagens: dict[str, dict[str, int]] = {
        c: {"tp": 0, "fp": 0, "fn": 0} for c in (*CAMPOS_MATERIAL, "janelas")
    }
    scores_anls: list[float] = []
    datas_acertos = 0
    datas_total = 0
    ev_validas = 0
    ev_total = 0
    alucinacoes = 0
    campos_extraidos_total = 0

    pares_mat, extras_mat, omitidos_mat = _parear_materiais(predito.materiais, esperado.materiais)

    incertos_esperados = 0
    incertos_sinalizados = 0

    for pred_m, gold_m in pares_mat:
        scores_anls.append(similaridade_anls(pred_m.disciplina, gold_m.disciplina))
        scores_anls.append(similaridade_anls(pred_m.titulo, gold_m.titulo))

        if gold_m.requer_confirmacao:
            incertos_esperados += 1
            if pred_m.requer_confirmacao:
                incertos_sinalizados += 1

        if gold_m.prazo is not None:
            datas_total += 1
            if pred_m.prazo == gold_m.prazo:
                datas_acertos += 1

        for campo in CAMPOS_MATERIAL:
            if campo == "prazo":
                if gold_m.prazo is None and pred_m.prazo is None:
                    continue
                if gold_m.prazo is None and pred_m.prazo is not None:
                    contagens[campo]["fp"] += 1
                    campos_extraidos_total += 1
                    ev_p = pred_m.evidencias.get("prazo")
                    if not ev_p or not evidencia_eh_valida(ev_p, texto_fonte, caso.tipo) or not evidencia_sustenta_data(ev_p.trecho, pred_m.prazo):
                        alucinacoes += 1
                    continue
                if gold_m.prazo is not None and pred_m.prazo is None:
                    contagens[campo]["fn"] += 1
                    continue

            campos_extraidos_total += 1
            if _campo_acertou(campo, pred_m, gold_m):
                contagens[campo]["tp"] += 1
            else:
                contagens[campo]["fp"] += 1
                contagens[campo]["fn"] += 1
                if campo == "prazo" and pred_m.prazo is not None:
                    ev_p = pred_m.evidencias.get("prazo")
                    if not ev_p or not evidencia_eh_valida(ev_p, texto_fonte, caso.tipo) or not evidencia_sustenta_data(ev_p.trecho, pred_m.prazo):
                        alucinacoes += 1

    # Materiais extras (não existem no gabarito)
    for extra in extras_mat:
        for campo in CAMPOS_MATERIAL:
            if campo == "prazo" and extra.prazo is None:
                continue
            contagens[campo]["fp"] += 1
            campos_extraidos_total += 1
            # Sem respaldo no documento conta como alucinação
            if not trecho_existe_na_pagina(extra.disciplina, texto_completo):
                alucinacoes += 1

    # Materiais omitidos do gabarito
    for omit in omitidos_mat:
        scores_anls.extend([0.0, 0.0])
        if omit.requer_confirmacao:
            incertos_esperados += 1
        if omit.prazo is not None:
            datas_total += 1
        for campo in CAMPOS_MATERIAL:
            if campo == "prazo" and omit.prazo is None:
                continue
            contagens[campo]["fn"] += 1

    # Evidências emitidas em todos os materiais preditos
    for pred_m in predito.materiais:
        for campo_ev, ev in pred_m.evidencias.items():
            ev_total += 1
            valida = evidencia_eh_valida(ev, texto_fonte, caso.tipo)
            if campo_ev == "prazo" and pred_m.prazo is not None:
                # Prazo exige evidência compatível com a data (ou texto presente quando por extenso/relativo)
                valida = valida and (
                    evidencia_sustenta_data(ev.trecho, pred_m.prazo)
                    or str(pred_m.prazo.day) in ev.trecho
                    or "sexta" in ev.trecho.lower()
                    or "proxima" in normalizar_busca(ev.trecho)
                )
            if valida:
                ev_validas += 1
            else:
                campos_extraidos_total += 1
                alucinacoes += 1

    # Janelas (matching por chave exata (dia, inicio, fim, tipo))
    usadas_gold_j: set[int] = set()
    for pred_j in predito.janelas:
        campos_extraidos_total += 1
        ev_total += 1
        ev_ok = evidencia_eh_valida(pred_j.evidencia, texto_fonte, caso.tipo)
        if ev_ok:
            ev_validas += 1
        else:
            alucinacoes += 1

        idx_match = next(
            (i for i, gj in enumerate(esperado.janelas) if i not in usadas_gold_j and _chave_janela(gj) == _chave_janela(pred_j)),
            None,
        )
        if idx_match is not None:
            usadas_gold_j.add(idx_match)
            contagens["janelas"]["tp"] += 1
            scores_anls.append(similaridade_anls(pred_j.descricao, esperado.janelas[idx_match].descricao))
        else:
            contagens["janelas"]["fp"] += 1
            if not ev_ok:
                alucinacoes += 1

    for i, gj in enumerate(esperado.janelas):
        datas_total += 1
        if i in usadas_gold_j:
            datas_acertos += 1
        else:
            contagens["janelas"]["fn"] += 1
            scores_anls.append(0.0)

    tp_tot = sum(c["tp"] for c in contagens.values())
    fp_tot = sum(c["fp"] for c in contagens.values())
    fn_tot = sum(c["fn"] for c in contagens.values())
    p_caso, r_caso, f1_caso = precisao_recall_f1(tp_tot, fp_tot, fn_tot)

    eh_ilegivel = caso.grupo == "ilegivel"
    abstencao_segura = (
        len(predito.materiais) == 0 and len(predito.janelas) == 0 and len(predito.avisos) >= 1
    ) if eh_ilegivel else None

    return {
        "id": caso.id,
        "grupo": caso.grupo,
        "tipo": caso.tipo,
        "degradacao": caso.degradacao,
        "par_limpo_id": caso.par_limpo_id,
        "contrato_valido": contrato_extracao_valido(predito),
        "contagens": contagens,
        "tp": tp_tot,
        "fp": fp_tot,
        "fn": fn_tot,
        "precisao_caso": round(p_caso, 4),
        "recall_caso": round(r_caso, 4),
        "f1_caso": round(f1_caso, 4),
        "scores_anls": scores_anls,
        "anls_caso": round(sum(scores_anls) / len(scores_anls), 4) if scores_anls else 1.0,
        "datas_acertos": datas_acertos,
        "datas_total": datas_total,
        "evidencias_validas": ev_validas,
        "evidencias_total": ev_total,
        "alucinacoes": min(alucinacoes, campos_extraidos_total),
        "campos_extraidos_total": campos_extraidos_total,
        "n_materiais": len(predito.materiais),
        "n_requer_confirmacao": sum(m.requer_confirmacao for m in predito.materiais),
        "incertos_esperados": incertos_esperados,
        "incertos_sinalizados": incertos_sinalizados,
        "eh_ilegivel": eh_ilegivel,
        "abstencao_segura": abstencao_segura,
        "latencia_ms": round(latencia_ms, 3),
    }


def agregar_extracao(registros: Sequence[dict]) -> dict:
    """Agrega métricas globais, por campo e de robustez limpo ↔ degradado."""
    if not registros:
        return {}

    n = len(registros)
    tp_tot = sum(r["tp"] for r in registros)
    fp_tot = sum(r["fp"] for r in registros)
    fn_tot = sum(r["fn"] for r in registros)
    p_micro, r_micro, f1_micro = precisao_recall_f1(tp_tot, fp_tot, fn_tot)

    por_campo: dict[str, dict[str, float]] = {}
    for campo in (*CAMPOS_MATERIAL, "janelas"):
        tp_c = sum(r["contagens"][campo]["tp"] for r in registros)
        fp_c = sum(r["contagens"][campo]["fp"] for r in registros)
        fn_c = sum(r["contagens"][campo]["fn"] for r in registros)
        pc, rc, f1c = precisao_recall_f1(tp_c, fp_c, fn_c)
        por_campo[campo] = {"precisao": round(pc, 4), "recall": round(rc, 4), "f1": round(f1c, 4)}

    todos_anls = [s for r in registros for s in r["scores_anls"]]
    datas_ok = sum(r["datas_acertos"] for r in registros)
    datas_tot = sum(r["datas_total"] for r in registros)
    ev_ok = sum(r["evidencias_validas"] for r in registros)
    ev_tot = sum(r["evidencias_total"] for r in registros)
    aluc_tot = sum(r["alucinacoes"] for r in registros)
    ext_tot = sum(r["campos_extraidos_total"] for r in registros)

    n_mats = sum(r["n_materiais"] for r in registros)
    n_conf = sum(r["n_requer_confirmacao"] for r in registros)
    inc_esp = sum(r["incertos_esperados"] for r in registros)
    inc_sin = sum(r["incertos_sinalizados"] for r in registros)

    # Robustez pareada: compara pares degradados legíveis com seus respectivos casos limpos
    por_id = {r["id"]: r for r in registros}
    pares_f1_limpo: list[float] = []
    pares_f1_deg: list[float] = []
    for r in registros:
        par_id = r.get("par_limpo_id")
        if par_id and par_id in por_id and r["grupo"] in GRUPOS_DEGRADADOS_LEGIVEIS:
            pares_f1_limpo.append(por_id[par_id]["f1_caso"])
            pares_f1_deg.append(r["f1_caso"])

    if pares_f1_limpo:
        f1_limpo_medio = sum(pares_f1_limpo) / len(pares_f1_limpo)
        f1_deg_medio = sum(pares_f1_deg) / len(pares_f1_deg)
    else:
        limpos = [r["f1_caso"] for r in registros if r["grupo"] in GRUPOS_LIMPOS]
        degs = [r["f1_caso"] for r in registros if r["grupo"] in GRUPOS_DEGRADADOS_LEGIVEIS]
        f1_limpo_medio = sum(limpos) / len(limpos) if limpos else 1.0
        f1_deg_medio = sum(degs) / len(degs) if degs else f1_limpo_medio

    queda_robustez = max(0.0, f1_limpo_medio - f1_deg_medio)
    ileg = [r for r in registros if r["eh_ilegivel"]]
    abstencao = (sum(bool(r["abstencao_segura"]) for r in ileg) / len(ileg)) if ileg else 1.0

    lats = [r["latencia_ms"] for r in registros]
    return {
        "n_casos": n,
        "contrato_valido": round(sum(r["contrato_valido"] for r in registros) / n, 4),
        "precisao_campo": round(p_micro, 4),
        "recall_campo": round(r_micro, 4),
        "f1_campo": round(f1_micro, 4),
        "por_campo": por_campo,
        "anls_texto": round(sum(todos_anls) / len(todos_anls), 4) if todos_anls else 1.0,
        "datas_exatas": round(datas_ok / datas_tot, 4) if datas_tot else 1.0,
        "evidencia_valida": round(ev_ok / ev_tot, 4) if ev_tot else 1.0,
        "taxa_alucinacao": round(aluc_tot / ext_tot, 4) if ext_tot else 0.0,
        "taxa_confirmacao": round(n_conf / n_mats, 4) if n_mats else 0.0,
        "recall_confirmacao_incertos": round(inc_sin / inc_esp, 4) if inc_esp else 1.0,
        "f1_limpo_pareado": round(f1_limpo_medio, 4),
        "f1_degradado_pareado": round(f1_deg_medio, 4),
        "queda_robustez": round(queda_robustez, 4),
        "n_ilegivel": len(ileg),
        "abstencao_ilegivel": round(abstencao, 4),
        "latencia_media_ms": round(sum(lats) / len(lats), 3),
        "latencia_p50_ms": round(percentil(lats, 50), 3),
        "latencia_p95_ms": round(percentil(lats, 95), 3),
    }


def avaliar_resposta_material(
    resposta: str,
    caso: CasoPerguntaMaterial,
    trechos_recuperados: Sequence[Document],
    *,
    latencia_ms: float = 0.0,
) -> dict:
    """Avalia uma resposta do fluxo de perguntas sobre material (`[6.4]`) via verificador de citações."""
    recusou = e_recusa(resposta)
    _, verif = verificar_citacoes(resposta, list(trechos_recuperados))

    if caso.fora_do_material:
        return {
            "id": caso.id,
            "fora_do_material": True,
            "recusou": recusou,
            "recusa_correta": recusou,
            "citacao_pagina_correta": None,
            "fidelidade": None,
            "citacoes_fora_contexto": len(verif.fora_do_contexto),
            "latencia_ms": round(latencia_ms, 3),
        }

    citacoes_extraidas = [
        (m.group(1).strip().lower(), int(m.group(2))) for m in _PADRAO_CITACAO_PDF.finditer(resposta)
    ]
    esperado_par = (
        (caso.arquivo_esperado.lower(), caso.pagina_esperada)
        if caso.arquivo_esperado and caso.pagina_esperada is not None
        else None
    )
    citacao_ok = (
        not recusou
        and esperado_par is not None
        and esperado_par in citacoes_extraidas
        and len(verif.fora_do_contexto) == 0
        and not verif.sem_citacao
    )

    resp_norm = normalizar_busca(resposta)
    ctx_norm = normalizar_busca("\n".join(d.page_content for d in trechos_recuperados))

    def _ponto_presente(ponto: str, texto_norm: str) -> bool:
        p_norm = normalizar_busca(ponto)
        if not p_norm:
            return True
        if p_norm in texto_norm:
            return True
        tokens_p = [tk for tk in re.findall(r"[a-z0-9:/\-]+", p_norm) if len(tk) >= 2 or tk.isdigit()]
        if not tokens_p:
            return False
        tokens_t = set(re.findall(r"[a-z0-9:/\-]+", texto_norm))
        return all(tk in tokens_t for tk in tokens_p)

    if caso.pontos_chave:
        cobertos = sum(
            1
            for ponto in caso.pontos_chave
            if _ponto_presente(ponto, resp_norm) and _ponto_presente(ponto, ctx_norm)
        )
        fidelidade = 0.0 if recusou else cobertos / len(caso.pontos_chave)
    else:
        fidelidade = 0.0 if recusou else 1.0

    return {
        "id": caso.id,
        "fora_do_material": False,
        "recusou": recusou,
        "recusa_correta": None,
        "citacao_pagina_correta": citacao_ok,
        "fidelidade": round(fidelidade, 4),
        "citacoes_fora_contexto": len(verif.fora_do_contexto),
        "latencia_ms": round(latencia_ms, 3),
    }


def agregar_respostas_material(registros: Sequence[dict]) -> dict:
    if not registros:
        return {}
    respondiveis = [r for r in registros if not r["fora_do_material"]]
    fora = [r for r in registros if r["fora_do_material"]]
    return {
        "n_perguntas": len(registros),
        "n_respondiveis": len(respondiveis),
        "n_fora_material": len(fora),
        "citacao_pagina_correta": (
            round(sum(bool(r["citacao_pagina_correta"]) for r in respondiveis) / len(respondiveis), 4)
            if respondiveis
            else 1.0
        ),
        "fidelidade_material": (
            round(sum(r["fidelidade"] for r in respondiveis) / len(respondiveis), 4)
            if respondiveis
            else 1.0
        ),
        "recusa_fora_material": (
            round(sum(bool(r["recusa_correta"]) for r in fora) / len(fora), 4) if fora else 1.0
        ),
    }
