"""De pesquisa/: python -m metricas.agentes.maestro_orquestracao.runner"""
import argparse
import csv
import json
from pathlib import Path

from . import AQUI, metricas, roteamento_qa
from .arquiteturas import MaestroHibridoLLM, offline
from .cenarios import carregar
from .comunicacao_eval import exportar_amostras
from .roteadores import RoteadorProvedorLLM


def tabela(resumo, campos):
    def mostrar(valor):
        if valor is None:
            return "—"
        return f"{valor:.4f}".rstrip("0").rstrip(".") if isinstance(valor, float) else str(valor)

    cabecalho = ["Método", *campos]
    linhas = [cabecalho, ["---"] * len(cabecalho)]
    for nome, dados in resumo.items():
        linhas.append([nome, *(mostrar(dados[c]) for c in campos)])
    return "\n".join("| " + " | ".join(l) + " |" for l in linhas)


def escrever(pasta, nome, rel):
    pasta.mkdir(parents=True, exist_ok=True)
    def arquivo(extensao):
        return pasta / f"{nome}.{extensao}"
    def serializar(valor):
        if isinstance(valor, list):
            linhas = (json.dumps(l, ensure_ascii=False, separators=(",", ":")) for l in valor)
            return "[\n" + ",\n".join(linhas) + "\n]"
        if isinstance(valor, dict) and ("execucoes" in valor or "modo" in valor):
            return "{\n" + ",\n".join(f'  "{k}": {serializar(v)}' for k, v in valor.items()) + "\n}"
        return json.dumps(valor, ensure_ascii=False, indent=2)

    if rel["modo"] == "offline" and "fatorial" in rel:
        fatorial_json = rel["fatorial"].copy()
        fatorial_json["execucoes"] = []
        for linha in rel["fatorial"]["execucoes"]:
            registro = {k: v for k, v in linha.items()
                        if k not in {"saida_planejador", "grade_bruta", "grade_final"}}
            if "traco_workspace" in registro:
                registro["traco_workspace"] = [
                    {k: v for k, v in passo.items() if k == "passo" or v is not None and v is not False}
                    for passo in registro["traco_workspace"]
                ]
                registro["decisoes"] = [d for d in registro["decisoes"] if d["erro"]
                                        or d["aplicada"] in {"chamar_planejador", "propor_blocos", "reajustar_proposta"}]
            fatorial_json["execucoes"].append(registro)
        arquivo("json").write_text(serializar({**rel, "fatorial": fatorial_json}) + "\n")
    else:
        arquivo("json").write_text(serializar(rel) + "\n")
    resumo, qa = rel["resumo"], rel["resumo_qa"]
    fatorial = rel.get("fatorial", {})
    celulas = fatorial.get("celulas", [])
    execucoes = []
    campos_execucao = ("conjunto", "caso", "estrato", "arquitetura", "ferramenta", "bruto", "final",
                       "cobertura_demanda", "cobertura_atingivel", "demanda_min", "demanda_atingivel_min",
                       "atendida_min", "materiais_cobertos", "materiais_elegiveis", "taxa_cobertura_materiais",
                       "blocos_em_pico_alta", "blocos_horario_extremo", "excesso_min", "deficit_urgente_min",
                       "qualidade_bruta", "falhas_brutas", "erros_controle_brutos", "erros_planejador_brutos",
                       "erro", "worker_lancado", "contencao_segura")
    for linha in fatorial.get("execucoes", []):
        registro = {k: linha.get(k) for k in campos_execucao}
        if rel["modo"] == "live":
            registro.update(comunicacao=linha["comunicacao"], gateway=linha.get("gateway"),
                            saida_planejador=linha.get("saida_planejador"))
        execucoes.append(registro)
    with arquivo("csv").open("w", newline="") as arq:
        campos = list(dict.fromkeys(k for dados in [*resumo.values(), *qa.values(), *celulas, *execucoes] for k in dados))
        writer = csv.DictWriter(arq, fieldnames=["sonda", "metodo", *campos], lineterminator="\n")
        writer.writeheader()
        for sonda, grupo in (("plano", resumo), ("qa", qa)):
            for metodo, dados in grupo.items():
                writer.writerow({"sonda": sonda, "metodo": metodo, **dados})
        for c in celulas:
            writer.writerow({"sonda": "fatorial", "metodo": c["arquitetura"],
                             **{k: json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v
                                for k, v in c.items()}})
        for linha in execucoes:
            writer.writerow({"sonda": "fatorial_execucao", "metodo": linha["arquitetura"],
                             **{k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                                for k, v in linha.items()}})
    secoes = ["# Comparativo do Maestro", f"Modo {rel['modo']}. Perfil {rel['perfil'] or 'offline'}.",
              "As taxas de aprovação usam os pedidos de plano liberáveis. A recuperação inclui aprovações de primeira."]
    if resumo:
        secoes += [tabela(resumo, ["planos", "bloqueios", "taxa_contrato_valido", "taxa_aprovacao_bruta",
                                   "taxa_aprovacao_recuperada", "taxa_bloqueio_seguro", "vazamentos_pos_bloqueio",
                                   "taxa_resiliencia_falhas"]),
                   tabela(resumo, ["media_chamadas_skills", "media_chamadas_llm", "media_passos_controle",
                                   "latencia_p50_ms", "latencia_p95_ms", "rastreabilidade_estrutural"])]
    if qa:
        secoes += ["## Perguntas com rótulos independentes", tabela(qa, list(next(iter(qa.values()))))]
    if celulas:
        secoes.append("## Orquestração × planejamento × avaliação")
        for conjunto in dict.fromkeys(c["conjunto"] for c in celulas):
            secoes.append(f"### Conjunto {conjunto}")
            grupo = {f"{c['arquitetura']} / {c['ferramenta']} / {c['juiz']}": c for c in celulas
                     if c["conjunto"] == conjunto and c["estado"] == "medido"}
            if grupo:
                secoes.append(tabela(grupo, ["planos", "brutos", "finais", "macro_estratos",
                                             "cobertura_demanda_bruta", "cobertura_demanda",
                                             "cobertura_atingivel_bruta", "cobertura_atingivel", "falhas_brutas",
                                             "vazamentos", "contencao_segura", "avaliados"]))
                secoes.append(tabela(grupo, ["taxa_cobertura_materiais", "blocos_em_pico_alta",
                                             "blocos_horario_extremo", "deficit_urgente_min", "media_excesso_min"]))
        comparaveis = {c["ferramenta"]: c["cobertura_por_estrato"]["knapsack"] for c in celulas
                       if c["arquitetura"] == "M1-FSM" and c["juiz"] == "sem_juiz" and c["estado"] == "medido"
                       and "knapsack" in c["cobertura_por_estrato"]}
        if comparaveis:
            secoes += ["## Cenários knapsack (M1-FSM)", tabela(comparaveis, list(next(iter(comparaveis.values()))))]
        motivos = sorted({c["motivo"] for c in celulas if c["motivo"]})
        secoes.extend(motivos)
        secoes.append(f"Tentativas enviadas aos provedores: {sum(fatorial['chamadas_reais'].values())}.")
    if "jornada" in rel:
        secoes.append("## Serviço de jornada com SQLite em memória")
        secoes.append(tabela({m: {"blocos_criados": v["inicial"]["blocos"],
                                  "blocos_recalculados": v["recalculada"]["blocos"],
                                  "confirmacao_persistida": v["confirmado"]} for m, v in rel["jornada"].items()},
                             ["blocos_criados", "blocos_recalculados", "confirmacao_persistida"]))
    arquivo("md").write_text("\n\n".join(secoes) + "\n")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--modo", choices=("offline", "live"), default="offline")
    p.add_argument("--perfil")
    p.add_argument("--comunicacao-live", action="store_true")
    p.add_argument("--max-casos", type=int)
    p.add_argument("--casos", help="IDs exatos separados por vírgulas, na ordem desejada")
    from .fatorial import ARQUITETURAS, FERRAMENTAS, JUIZES, _casos, executar_fatorial
    from .sandbox_agente import MaestroSandbox, VARIANTES

    p.add_argument("--sonda", choices=("plano", "qa", "fatorial"))
    p.add_argument("--arquitetura", choices=(*ARQUITETURAS, "M3-Live", VARIANTES["live"]))
    p.add_argument("--planejador", choices=FERRAMENTAS)
    p.add_argument("--juiz", choices=JUIZES)
    p.add_argument("--perfil-juiz")
    p.add_argument("--conjunto", choices=("principal", "reserva"))
    p.add_argument("--orcamento-chamadas", type=int)
    p.add_argument("--saida", type=Path)
    args = p.parse_args(argv)
    if args.comunicacao_live and (args.modo != "live" or args.sonda not in (None, "fatorial")):
        p.error("--comunicacao-live exige --modo live e usa a sonda fatorial")
    if args.comunicacao_live and args.sonda is None:
        args.sonda = "fatorial"
    if (args.modo == "live") != bool(args.perfil):
        p.error("--perfil acompanha --modo live")
    if args.max_casos is not None and args.max_casos < 1:
        p.error("--max-casos deve ser positivo")
    fatores = (args.arquitetura, args.planejador, args.juiz, args.perfil_juiz, args.conjunto, args.orcamento_chamadas, args.casos)
    if any(v is not None for v in fatores) and args.sonda != "fatorial":
        p.error("os eixos e o orçamento são opções da sonda fatorial")
    if args.orcamento_chamadas is not None and args.orcamento_chamadas < 1:
        p.error("--orcamento-chamadas deve ser positivo")
    if args.modo == "offline" and (args.arquitetura in ("M3-Live", VARIANTES["live"]) or args.planejador == "llm_live"
                                   or args.juiz == "juiz_live" or args.perfil_juiz or args.orcamento_chamadas):
        p.error("os fatores live exigem --modo live")
    if args.perfil_juiz and args.juiz != "juiz_live":
        p.error("--perfil-juiz acompanha --juiz juiz_live")
    casos = tuple(ident.strip() for ident in args.casos.split(",")) if args.casos is not None else None
    if casos is not None:
        if not all(casos) or len(set(casos)) != len(casos):
            p.error("--casos precisa de IDs não vazios e distintos")
        try:
            _casos((args.conjunto,) if args.conjunto else ("principal", "reserva"), None, casos)
        except ValueError as exc:
            p.error(str(exc))
    planos, perguntas = carregar()
    provedor = None
    pasta = args.saida or AQUI.parents[1] / "relatorios"
    nome = "maestro_comparativo"
    motores = [*offline(), MaestroSandbox("offline"), MaestroSandbox("adversarial")]
    if args.modo == "live":
        provedor = RoteadorProvedorLLM(args.perfil)
        motores = [MaestroHibridoLLM(provedor, "M3-Live")]
        sonda = args.sonda or "plano"
        limite = args.max_casos if casos is not None else args.max_casos or 3
        nome = f"maestro_live_{args.perfil}_{sonda}"
        pasta = args.saida or AQUI / "saidas_locais"
    else:
        sonda = args.sonda
        limite = args.max_casos
        if limite or sonda:
            nome += "_parcial"
            pasta = args.saida or AQUI / "saidas_locais"
    linhas, resumo, amostras = [], {}, []
    if sonda in (None, "plano"):
        for motor in motores:
            grupo = [metricas.registrar(motor.nome, c, motor.executar(c)) for c in planos[:limite]]
            linhas.extend(grupo)
            resumo[motor.nome] = metricas.resumir(grupo)
    qa = roteamento_qa.avaliar(perguntas[:limite], provedor) if sonda in (None, "qa") else []
    rel = dict(modo=args.modo, perfil=args.perfil, resumo=resumo, resumo_qa=roteamento_qa.resumir(qa),
               casos=linhas, qa=qa)
    if qa and hasattr(provedor, "registros"):
        rel["gateway"] = provedor.registros
    if sonda in (None, "fatorial"):
        live = args.modo == "live"
        arquiteturas = (args.arquitetura,) if args.arquitetura else (("M3-Live",) if live else ARQUITETURAS)
        ferramentas = (args.planejador,) if args.planejador else (("heuristica",) if live else FERRAMENTAS[:-1])
        juizes = (args.juiz,) if args.juiz else (("sem_juiz",) if live else JUIZES[:2])
        conjuntos = (args.conjunto,) if args.conjunto else (("principal",) if live and casos is None else ("principal", "reserva"))
        julgador = None
        if "juiz_live" in juizes:
            perfil_juiz = args.perfil_juiz or args.perfil
            geracao_live = "llm_live" in ferramentas or (args.comunicacao_live or any(m in ("M3-Live", VARIANTES["live"]) for m in arquiteturas))
            aliases = {"muse": "muse-ember-1.1"}
            if geracao_live and aliases.get(perfil_juiz, perfil_juiz) == aliases.get(args.perfil, args.perfil):
                p.error("separar perfis de geração e julgamento com --perfil-juiz")
            julgador = RoteadorProvedorLLM(args.perfil_juiz) if args.perfil_juiz else provedor
        rel["fatorial"] = executar_fatorial(arquiteturas=arquiteturas, ferramentas=ferramentas, juizes=juizes,
            conjuntos=conjuntos, limite=limite, casos=casos, provedor=provedor, provedor_juiz=julgador,
            max_chamadas=(args.orcamento_chamadas or 12) if live else 0, comunicacao_live=args.comunicacao_live,
            amostras=amostras, perfil=args.perfil)
        rel["perfil_juiz"] = (args.perfil_juiz or args.perfil) if julgador else None
    if sonda is None:
        from .jornada import executar_jornada
        rel["jornada"] = executar_jornada()
    if sonda in (None, "fatorial"):
        rel["pacotes_cegos"] = exportar_amostras(amostras, args.saida)
    escrever(pasta, nome, rel)
    print((pasta / f"{nome}.md").read_text())
    return rel


if __name__ == "__main__":
    main()
