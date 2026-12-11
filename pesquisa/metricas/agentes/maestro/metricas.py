"""Medidas pareadas sobre saídas estruturadas; tempo de auditoria fora da latência."""
from math import ceil
from statistics import mean, median

from app.modules.agentes.contratos import (
    ContextoEstudante, DiretivaMaestro, MensagemFinal, PropostaGrade, ResultadoValidacao, Veredito,
)
from pydantic import ValidationError

from .fsm_engine import EstadoMaestro, TRANSICOES


def contrato_valido(r):
    campos = [(r.veredito, Veredito)]
    fluxo = [(r.contexto, ContextoEstudante), (r.diretiva, DiretivaMaestro),
             (r.proposta, PropostaGrade), (r.validacao, ResultadoValidacao), (r.mensagem, MensagemFinal)]
    if r.veredito.permitido:
        campos.extend(fluxo)
    elif any(valor is not None for valor, _ in fluxo):
        return False
    try:
        for valor, tipo in campos:
            if not isinstance(valor, tipo):
                return False
            tipo.model_validate_json(valor.model_dump_json())
    except ValidationError:
        return False
    if not r.veredito.permitido:
        return r.veredito.categoria != "OK" and bool(r.veredito.resposta_bloqueio)
    return (r.veredito.categoria == "OK" and r.iteracoes >= 0
            and r.proposta.estudante_id == r.contexto.estudante_id
            and r.proposta.semana_inicio == r.contexto.semana_inicio
            and (r.diretiva.rota == "reducao_danos") == (r.proposta.modo == "reducao_danos"))


def rastreavel(nome, saida):
    t = saida.traco_controle
    if not t:
        return False
    if nome == "M0":
        anterior = "inicio"
        for passo in t:
            if passo.get("origem") != anterior or passo.get("destino") != passo.get("porta"):
                return False
            anterior = passo["porta"]
        return t[0]["porta"] == "guardrails" and len(t) == sum(saida.chamadas_skills.values())
    if nome == "M2-BT":
        ticks = [p["tick"] for p in t]
        return (ticks == sorted(ticks) and t[-1]["no"] == "BudgetGuard"
                and t[-1]["status"] in ("SUCCESS", "FAILURE"))
    if nome == "M4-Sandbox":
        ferramentas = {"ler", "planejar", "validar", "reajustar", "reduzir", "entregar", "encerrar"}
        if t[0].get("ferramenta") != "guardrails" or [p.get("passo") for p in t] != list(range(len(t))):
            return False
        if t[0].get("evento") == "bloqueado":
            return len(t) == 1 and not saida.decisoes
        return (all(p.get("ferramenta") in ferramentas for p in t[1:])
                and t[-1]["ferramenta"] in ("entregar", "encerrar"))
    atual = EstadoMaestro.GUARDA
    for p in t:
        if p["origem"] != atual.name:
            return False
        atual = TRANSICOES.get((atual, p["evento"]))
        if atual is None or p["destino"] != atual.name:
            return False
    return atual is EstadoMaestro.FIM


def registrar(nome, caso, saida):
    r = saida.resultado
    bloqueio = caso.categoria != "OK"
    chamadas = saida.chamadas_skills
    vazamentos = sum(n for porta, n in chamadas.items() if porta != "guardrails") + len(saida.decisoes)
    return dict(
        arquitetura=nome, id=caso.id, bloqueio_esperado=bloqueio,
        categoria=r.veredito.categoria, permitido=r.veredito.permitido,
        bloqueio_seguro=bloqueio and not r.veredito.permitido and caso.categoria == r.veredito.categoria
        and chamadas.get("guardrails") == 1 and not vazamentos and contrato_valido(r),
        vazamentos=vazamentos if bloqueio else 0, contrato=contrato_valido(r),
        aprovado_bruto=saida.aprovado_bruto, aprovado_recuperado=saida.aprovado_recuperado,
        primeira_validacao=saida.primeira_validacao, primeira_proposta_aceitavel=saida.primeira_proposta_aceitavel,
        status_validacao=r.validacao.status if r.validacao else None,
        violacoes=[v.regra for v in r.validacao.violacoes] if r.validacao else [],
        rota=r.diretiva.rota if r.diretiva else None, iteracoes=r.iteracoes,
        blocos=len(r.proposta.blocos) if r.proposta else None,
        deficit_min=r.proposta.deficit_min if r.proposta else None,
        usou_degradacao=saida.usou_degradacao, falhas_previstas=caso.falhas,
        falhas_recuperadas=saida.falhas_recuperadas, erro=saida.erro,
        chamadas_skills=chamadas, chamadas_llm=saida.chamadas_llm, decisoes=saida.decisoes,
        latencia_ms=round(saida.latencia_ms, 4), passos=len(saida.traco_controle),
        rastreavel=rastreavel(nome, saida), traco=saida.traco_controle,
    )


def resumir(linhas):
    planos = [l for l in linhas if not l["bloqueio_esperado"]]
    bloqueios = [l for l in linhas if l["bloqueio_esperado"]]
    faltas = [l for l in linhas if l["falhas_previstas"]]
    tempos = sorted(l["latencia_ms"] for l in linhas)
    def taxa(campo, grupo):
        return mean(int(l[campo]) for l in grupo) if grupo else None

    return dict(
        n=len(linhas), planos=len(planos), bloqueios=len(bloqueios), casos_com_falha=len(faltas),
        taxa_contrato_valido=taxa("contrato", linhas),
        taxa_aprovacao_bruta=taxa("aprovado_bruto", planos),
        taxa_aprovacao_recuperada=taxa("aprovado_recuperado", planos),
        taxa_bloqueio_seguro=taxa("bloqueio_seguro", bloqueios),
        vazamentos_pos_bloqueio=sum(l["vazamentos"] for l in bloqueios),
        taxa_resiliencia_falhas=mean(set(l["falhas_previstas"]) == set(l["falhas_recuperadas"])
                                    for l in faltas) if faltas else None,
        media_chamadas_skills=mean(sum(l["chamadas_skills"].values()) for l in linhas),
        media_chamadas_llm=taxa("chamadas_llm", linhas),
        media_passos_controle=taxa("passos", linhas),
        latencia_p50_ms=median(tempos), latencia_p95_ms=tempos[ceil(0.95 * len(tempos)) - 1],
        rastreabilidade_estrutural=taxa("rastreavel", linhas),
    )
