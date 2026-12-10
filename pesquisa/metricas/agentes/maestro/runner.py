"""De pesquisa/: python -m metricas.agentes.maestro.runner"""
import argparse
import csv
import json
from pathlib import Path

from . import AQUI, metricas, roteamento_qa
from .arquiteturas import MaestroBehaviorTree, MaestroFSM, MaestroHibridoLLM, MaestroProceduralBaseline
from .cenarios import carregar
from .roteadores import RoteadorAdversarialSimulado, RoteadorNuloDeterministico, RoteadorProvedorLLM


def offline():
    return [MaestroProceduralBaseline(), MaestroFSM(), MaestroBehaviorTree(),
            MaestroHibridoLLM(RoteadorNuloDeterministico(), "M3-Null"),
            MaestroHibridoLLM(RoteadorAdversarialSimulado(), "M3-Adversarial")]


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
    destino = pasta / nome
    campos_json = []
    for chave, valor in rel.items():
        if isinstance(valor, list):
            linhas = (json.dumps(l, ensure_ascii=False, separators=(",", ":")) for l in valor)
            conteudo = "[\n" + ",\n".join(linhas) + "\n]"
        else:
            conteudo = json.dumps(valor, ensure_ascii=False, indent=2)
        campos_json.append(f'  "{chave}": {conteudo}')
    destino.with_suffix(".json").write_text("{\n" + ",\n".join(campos_json) + "\n}\n")
    resumo, qa = rel["resumo"], rel["resumo_qa"]
    with destino.with_suffix(".csv").open("w", newline="") as arq:
        campos = list(dict.fromkeys(k for dados in [*resumo.values(), *qa.values()] for k in dados))
        writer = csv.DictWriter(arq, fieldnames=["sonda", "metodo", *campos], lineterminator="\n")
        writer.writeheader()
        for sonda, grupo in (("plano", resumo), ("qa", qa)):
            for metodo, dados in grupo.items():
                writer.writerow({"sonda": sonda, "metodo": metodo, **dados})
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
    destino.with_suffix(".md").write_text("\n\n".join(secoes) + "\n")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--modo", choices=("offline", "live"), default="offline")
    p.add_argument("--perfil", choices=("ollama", "muse"))
    p.add_argument("--max-casos", type=int)
    p.add_argument("--sonda", choices=("plano", "qa"))
    p.add_argument("--saida", type=Path)
    args = p.parse_args(argv)
    if (args.modo == "live") != bool(args.perfil):
        p.error("--perfil acompanha --modo live")
    if args.max_casos is not None and args.max_casos < 1:
        p.error("--max-casos deve ser positivo")
    planos, perguntas = carregar()
    provedor = None
    pasta = args.saida or AQUI.parents[1] / "relatorios"
    nome = "maestro_comparativo"
    motores = offline()
    if args.modo == "live":
        provedor = RoteadorProvedorLLM(args.perfil)
        motores = [MaestroHibridoLLM(provedor, "M3-Live")]
        sonda = args.sonda or "plano"
        limite = args.max_casos or 3
        nome = f"maestro_live_{args.perfil}_{sonda}"
        pasta = args.saida or AQUI / "saidas_locais"
    else:
        sonda = args.sonda
        limite = args.max_casos
        if limite or sonda:
            nome += "_parcial"
            pasta = args.saida or AQUI / "saidas_locais"
    linhas, resumo = [], {}
    if sonda != "qa":
        for motor in motores:
            grupo = [metricas.registrar(motor.nome, c, motor.executar(c)) for c in planos[:limite]]
            linhas.extend(grupo)
            resumo[motor.nome] = metricas.resumir(grupo)
    qa = roteamento_qa.avaliar(perguntas[:limite], provedor) if sonda != "plano" else []
    rel = dict(modo=args.modo, perfil=args.perfil, resumo=resumo, resumo_qa=roteamento_qa.resumir(qa),
               casos=linhas, qa=qa)
    escrever(pasta, nome, rel)
    print((pasta / f"{nome}.md").read_text())
    return rel


if __name__ == "__main__":
    main()
