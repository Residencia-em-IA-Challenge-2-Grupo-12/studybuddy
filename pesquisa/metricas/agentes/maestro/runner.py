"""Runner das métricas do Maestro ([1.6] e [1.7]). Roda a partir de pesquisa/:

    python -m metricas.agentes.maestro.runner                     # regras e skills falsas: sem Ollama e sem banco
    python -m metricas.agentes.maestro.runner --llm               # + classificador com o modelo de OLLAMA_MAESTRO_MODEL
    python -m metricas.agentes.maestro.runner --llm --completo    # + fluxo real e comparação com Triagem + Planejador

`--completo` precisa do Ollama e de DATABASE_URL com o índice de artigos publicado.
Saídas em metricas/relatorios/: maestro_<nome>.csv (uma linha por mensagem), .json (tudo) e .md (tabelas).
"""

import argparse
import csv
import json
import time
from collections import Counter
from pathlib import Path

from .cenarios import SEMANA, carregar  # primeiro: põe api/ no sys.path

from fakes import (  # noqa: E402
    AnalysisFake, CommunicationFake, GuardrailsFake, ResearchFake, ValidationFake, fixture,
)

from app.core import modelos_llm  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.modules.agentes import intencao  # noqa: E402
from app.modules.agentes.contratos import ContextoEstudante  # noqa: E402
from app.modules.agentes.maestro import Maestro, maestro_padrao  # noqa: E402

from . import metricas as mt  # noqa: E402

RELATORIOS = Path(__file__).resolve().parents[2] / "relatorios"


class Contador:
    """Fica na frente da porta de modelos e conta as chamadas por papel."""

    def __init__(self, implementacao) -> None:
        self._impl = implementacao
        self.chamadas: Counter = Counter()

    def __getattr__(self, papel):
        fabrica = getattr(self._impl, papel)
        if papel == "moderacao_usa_prompt":
            return fabrica

        def criar(*args, **kw):
            modelo, contador = fabrica(*args, **kw), self.chamadas

            class Proxy:
                def invoke(self, *a, **k):
                    contador[papel] += 1
                    return modelo.invoke(*a, **k)

                def __getattr__(self, nome):
                    return getattr(modelo, nome)

            return Proxy()

        return criar


def avaliar_mensagens(mensagens: list[dict], usar_llm: bool) -> list[dict]:
    settings.maestro_intencao_llm = usar_llm
    if usar_llm:
        intencao.classificar("aquecimento")  # carregar o modelo não conta na latência
    linhas = []
    for m in mensagens:
        inicio = time.perf_counter()
        saida = intencao.classificar(m["mensagem"])
        linhas.append({
            "id": m["id"], "mensagem": m["mensagem"], "intencao_esperada": m["intencao"], "rota_esperada": m["rota"],
            "intencao": saida.diretiva.intencao, "rota": saida.diretiva.rota, "tentou_llm": usar_llm,
            "usou_llm": saida.usou_llm, "motivo_fallback": saida.motivo_fallback if usar_llm else "",
            "segundos": round(time.perf_counter() - inicio, 3),
        })
    return linhas


def avaliar_loop(cenarios: list[dict]) -> list[dict]:
    """O loop do Maestro com skills falsas: só a lógica de repetir, parar e nunca entregar plano reprovado."""
    linhas = []
    for c in cenarios:
        maestro = Maestro(guardrails=GuardrailsFake(), research=ResearchFake(), analysis=AnalysisFake(),
                          validation=ValidationFake(reprovar=c["reprovar"]), communication=CommunicationFake(),
                          justificar=False, max_reajustes=3)
        r = maestro.planejar("est-metricas", SEMANA)
        certo = (r.aprovado, r.iteracoes) == (c["aprovado"], c["iteracoes"])
        certo = certo and bool(maestro.communication.chamadas) == c["aprovado"]
        linhas.append({"id": c["id"], "aprovado": r.aprovado, "iteracoes": r.iteracoes, "certo": certo})
    return linhas


class _Contexto:
    """Research trocado pela fixture do cenário: o contexto é igual para qualquer modelo."""

    nome = "Research"

    def __init__(self, contexto: str) -> None:
        self._contexto = contexto

    def montar_contexto(self, *_, **__) -> ContextoEstudante:
        return fixture("contexto", self._contexto, ContextoEstudante)


def avaliar_fluxo(cenarios: list[dict], usar_llm: bool) -> list[dict]:
    """Analysis e Validation reais; com `usar_llm`, também justificativa e Communication."""
    contador = Contador(modelos_llm._impl()) if usar_llm else None
    original = modelos_llm._implementacao
    if contador:
        modelos_llm.registrar(contador)
    try:
        linhas = []
        for c in cenarios:
            antes = Counter(contador.chamadas) if contador else Counter()
            maestro = maestro_padrao(research=_Contexto(c["contexto"]), usar_llm=usar_llm)
            inicio = time.perf_counter()
            r = maestro.planejar("est-metricas", SEMANA, escalas=c["escalas"] or None)
            linhas.append({
                "id": c["id"], "contexto": c["contexto"], "rota_esperada": c["rota"], "rota": r.diretiva.rota,
                "aprovado": r.aprovado, "iteracoes": r.iteracoes, "blocos": len(r.proposta.blocos),
                "tem_mensagem": bool(r.mensagem and r.mensagem.markdown.strip()),
                "segundos": round(time.perf_counter() - inicio, 2),
                "chamadas_llm": dict(contador.chamadas - antes) if contador else {},
                "rastro": [{"agente": e.agente, "acao": e.acao, "segundos": round(e.segundos, 2)} for e in r.rastro],
            })
            if usar_llm:
                print(f"  fluxo {c['id']}: {linhas[-1]['segundos']}s {linhas[-1]['chamadas_llm']}", flush=True)
        return linhas
    finally:
        modelos_llm.registrar(original)


def comparar_pipelines(mensagens: list[dict], ids: list[str]) -> list[dict]:
    """Os mesmos pedidos de plano no pipeline anterior (Triagem + Planejador) e no fluxo do Maestro."""
    from app.modules.agentes import orquestrador
    from app.modules.agentes.maestro import GuardrailsReal

    por_id, linhas = {m["id"]: m["mensagem"] for m in mensagens}, []
    for indice, mid in enumerate(ids):
        pedido = por_id[mid]
        for nome in ("triagem_planejador", "maestro") if indice % 2 == 0 else ("maestro", "triagem_planejador"):
            contador, original = Contador(modelos_llm._impl()), modelos_llm._implementacao
            modelos_llm.registrar(contador)
            try:
                inicio = time.perf_counter()
                if nome == "maestro":
                    r = maestro_padrao(research=_Contexto("matutino")).planejar("est-metricas", SEMANA, pedido=pedido)
                    entregou, conferido, citadas = bool(r.mensagem), r.aprovado, None
                else:
                    GuardrailsReal().verificar(pedido)  # a API também passa pelos guardrails antes deste pipeline
                    r = orquestrador.responder(pedido)
                    entregou, conferido = bool(r.resposta.strip()), False  # texto livre: nada confere horário nem sono
                    citadas = len((r.verificacao or {}).get("citadas", []))
                linhas.append({"id": mid, "pipeline": nome, "segundos": round(time.perf_counter() - inicio, 2),
                               "chamadas_llm": sum(contador.chamadas.values()), "entregou": entregou,
                               "grade_validada": conferido, "citadas": citadas})
            finally:
                modelos_llm.registrar(original)
            print(f"  {mid} {nome}: {linhas[-1]['segundos']}s", flush=True)
    return linhas


def montar_md(d: dict) -> str:
    md = [f"# Métricas do Maestro: {d['nome']}", "",
          f"Gerado por `{d['comando']}`. Classificador: {d['classificador']}. "
          f"{len(d['mensagens'])} mensagens, {len(d['loop'])} cenários de loop, {len(d['fluxo'])} de fluxo.", "",
          mt.tabela(d["resumo"]), "", "## Intenção por classe", "",
          "| Classe | n | Precisão | Recall | F1 |", "| :-- | --: | --: | --: | --: |"]
    for classe, v in d["por_classe"].items():
        md.append(f"| {classe} | {v['n']} | {v['precisao']:.0%} | {v['recall']:.0%} | {v['f1']:.0%} |")
    erros = [l for l in d["mensagens"] if (l["intencao"], l["rota"]) != (l["intencao_esperada"], l["rota_esperada"])]
    md += ["", f"## Mensagens classificadas errado ({len(erros)})", ""]
    if erros:
        md += ["| id | Mensagem | Esperado | Previsto |", "| :-- | :-- | :-- | :-- |"]
        md += [f"| {l['id']} | {l['mensagem']} | {l['intencao_esperada']} → {l['rota_esperada']} | "
               f"{l['intencao']} → {l['rota']} |" for l in erros]
    md += ["", "## Fluxo por cenário", "",
           "| id | Contexto | Rota | Aprovado | Iterações | Blocos | Segundos | Chamadas ao LLM |",
           "| :-- | :-- | :-- | :-: | --: | --: | --: | --: |"]
    for l in d["fluxo"]:
        md.append(f"| {l['id']} | {l['contexto']} | {l['rota']} | {'sim' if l['aprovado'] else '**não**'} | "
                  f"{l['iteracoes']} | {l['blocos']} | {l['segundos']} | {sum(l['chamadas_llm'].values())} |")
    if d["comparacao"]:
        md += ["", "## Pipeline anterior x Maestro", "",
               "| Pipeline | Pedidos | Latência média (s) | p95 (s) | Chamadas ao LLM | Entregou resposta | Grade validada |",
               "| :-- | --: | --: | --: | --: | --: | --: |"]
        for nome in ("triagem_planejador", "maestro"):
            ls = [l for l in d["comparacao"] if l["pipeline"] == nome]
            md.append(f"| {nome} | {len(ls)} | {mt.media(l['segundos'] for l in ls):.1f} | "
                      f"{mt.p95([l['segundos'] for l in ls]):.1f} | {mt.media(l['chamadas_llm'] for l in ls):.1f} | "
                      f"{mt.media(l['entregou'] for l in ls):.0%} | {mt.media(l['grade_validada'] for l in ls):.0%} |")
    return "\n".join(md) + "\n"


def rodar(usar_llm: bool = False, completo: bool = False, nome: str | None = None) -> dict:
    dados = carregar()
    if usar_llm or completo:
        from app.infra import llm  # noqa: F401  registra o Ollama na porta
        from app.modules.rag import repository  # noqa: F401  registra a busca
    mensagens = avaliar_mensagens(dados["mensagens"], usar_llm)
    loop, fluxo = avaliar_loop(dados["loop"]), avaliar_fluxo(dados["fluxo"], completo)
    comparacao = comparar_pipelines(dados["mensagens"], dados["pedidos_comparacao"]) if completo else []
    comando = "python -m metricas.agentes.maestro.runner" + " --llm" * usar_llm + " --completo" * completo
    return {
        "nome": nome or ("completo" if completo else "llm" if usar_llm else "deterministico"), "comando": comando,
        "classificador": settings.ollama_maestro_model if usar_llm else "regras (sem LLM)",
        "resumo": {**mt.classificacao(mensagens), "loop_correto": mt.media(l["certo"] for l in loop), **mt.fluxo(fluxo)},
        "por_classe": mt.por_classe(mensagens), "mensagens": mensagens, "loop": loop, "fluxo": fluxo,
        "comparacao": comparacao,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--llm", action="store_true", help="classifica com o modelo local")
    p.add_argument("--completo", action="store_true", help="fluxo com os agentes reais e comparação de pipelines")
    p.add_argument("--nome", help="sufixo dos arquivos de saída")
    a = p.parse_args()
    d = rodar(a.llm, a.completo, a.nome)
    base = RELATORIOS / f"maestro_{d['nome']}"
    with base.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(d["mensagens"][0]))
        w.writeheader()
        w.writerows(d["mensagens"])
    base.with_suffix(".json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    base.with_suffix(".md").write_text(montar_md(d), encoding="utf-8")
    print(mt.tabela(d["resumo"]), f"\n\n{base}.md")


if __name__ == "__main__":
    main()
