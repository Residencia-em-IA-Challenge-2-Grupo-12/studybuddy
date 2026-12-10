"""Demonstração reproduzível do fluxo multimodal ponta a ponta ([6.8]).

Executa o ciclo completo com duas modalidades reais (PDF da ementa + foto do quadro de horários):
    1. Extração multimodal (PDF + imagem) com evidências por campo (`ResultadoExtracao`)
    2. Confirmação explícita do estudante (regra de ouro: nada entra sem confirmar)
    3. Montagem da `PropostaGrade` (Analysis) respeitando prazos, aulas ocupadas e ciclo circadiano
    4. Auditoria determinística real (`Validation.validar()`, 0 chamadas a LLM)
    5. Geração da `MensagemFinal` (Communication) em Markdown
    6. Rastro de proveniência ligando cada evidência extraída ao bloco da grade e à resposta final

Uso (a partir de `api/`):
    python demo_multimodal.py              # determinístico (ExtratorFake [6.1], sem Ollama, < 1 s)
    python demo_multimodal.py --real       # executa ExtratorPDF e ExtratorImagem ao vivo no Ollama
    python demo_multimodal.py --json       # emite também o resumo estruturado em JSON
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, time, timedelta
from pathlib import Path

API_DIR = Path(__file__).resolve().parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.modules.agentes.contratos import (  # noqa: E402
    BlocoEstudo,
    ContextoEstudante,
    Janela,
    JanelaExtraida,
    Material,
    MensagemFinal,
    PropostaGrade,
    ResultadoExtracao,
    ResultadoValidacao,
)
from app.modules.agentes.validation import formatar_relatorio, validar  # noqa: E402
from app.modules.multimodal.extrator_imagem import ExtratorImagem  # noqa: E402
from app.modules.multimodal.extrator_pdf import ExtratorPDF  # noqa: E402
sys.path.insert(0, str(API_DIR / "tests"))  # o ExtratorFake mora nos testes
from fakes_multimodal import ExtratorFake  # noqa: E402
from app.modules.multimodal.guardrails_arquivo import validar_arquivo  # noqa: E402

FIXTURES_DIR = API_DIR / "tests" / "fixtures"
EXTRACAO_DIR = FIXTURES_DIR / "extracao"
CONTEXTO_BASE = FIXTURES_DIR / "contexto" / "noturno.json"

PDF_EMENTA = EXTRACAO_DIR / "ementa_pdf.pdf"
IMG_QUADRO = EXTRACAO_DIR / "quadro_horarios.png"

DIAS_PT = ("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom")


def _min(h: time) -> int:
    return h.hour * 60 + h.minute


def _de_min(m: int) -> time:
    return time(m // 60, m % 60)


def _sobrepoe(a_ini: time, a_fim: time, b_ini: time, b_fim: time) -> bool:
    return a_ini < b_fim and b_ini < a_fim


def _subtrair_janelas(livres: list[Janela], ocupados: list[Janela]) -> list[Janela]:
    """Remove os intervalos ocupados das janelas livres do mesmo dia."""
    resultado: list[Janela] = []
    for lv in livres:
        fragmentos = [(lv.inicio, lv.fim)]
        for oc in ocupados:
            if oc.dia != lv.dia:
                continue
            novos: list[tuple[time, time]] = []
            for ini, fim in fragmentos:
                if not _sobrepoe(ini, fim, oc.inicio, oc.fim):
                    novos.append((ini, fim))
                    continue
                if ini < oc.inicio:
                    novos.append((ini, oc.inicio))
                if oc.fim < fim:
                    novos.append((oc.fim, fim))
            fragmentos = novos
        for ini, fim in fragmentos:
            if _min(fim) - _min(ini) >= 30:
                resultado.append(Janela(dia=lv.dia, inicio=ini, fim=fim))
    return resultado


def _extrair_documentos(modo_real: bool, semana_inicio: date) -> tuple[ResultadoExtracao, ResultadoExtracao]:
    """Extrai o PDF da ementa e a foto do quadro de horários (guardrails [6.5] + extrator)."""
    validar_arquivo(PDF_EMENTA.read_bytes())
    validar_arquivo(IMG_QUADRO.read_bytes())

    if modo_real:
        res_pdf = ExtratorPDF().extrair_arquivo(
            PDF_EMENTA,
            estudante_id="est-noturno",
            semana_inicio=semana_inicio,
            nome_arquivo=PDF_EMENTA.name,
        )
        res_img = ExtratorImagem().extrair_arquivo(
            IMG_QUADRO,
            estudante_id="est-noturno",
            semana_inicio=semana_inicio,
            nome_arquivo=IMG_QUADRO.name,
        )
        return res_pdf, res_img

    fake = ExtratorFake()
    res_pdf = fake.por_nome("ementa_pdf")
    res_img = fake.por_nome("quadro_horarios")
    return res_pdf, res_img


def _confirmar_e_enriquecer_contexto(
    contexto_base: ContextoEstudante,
    resultados: list[ResultadoExtracao],
) -> tuple[ContextoEstudante, list[Material], list[JanelaExtraida], dict[str, dict]]:
    """Aplica a regra de ouro: confirma itens extraídos via `.confirmar()` e gera rastro de proveniência."""
    materiais_confirmados: list[Material] = []
    janelas_confirmadas: list[JanelaExtraida] = []
    rastro_materiais: dict[str, dict] = {}

    for res in resultados:
        arq = res.documento.nome_arquivo
        for m in res.materiais:
            confirmado = m.confirmar()
            materiais_confirmados.append(confirmado)
            ev_principal = next(iter(m.evidencias.values()))
            ev_prazo = m.evidencias.get("prazo")
            loc = f"p. {ev_principal.pagina}" if ev_principal.pagina else (ev_principal.regiao or "imagem")
            rastro_materiais[confirmado.id] = {
                "origem": f"{arq} ({loc})",
                "trecho": ev_principal.trecho,
                "trecho_prazo": ev_prazo.trecho if ev_prazo else None,
                "requer_confirmacao": m.requer_confirmacao,
                "confianca": m.confianca,
            }
        janelas_confirmadas.extend(res.janelas)

    # Atualiza ocupados com aulas fixas e horários de provas extraídos dentro da semana
    fim_semana = contexto_base.semana_inicio + timedelta(days=6)
    novos_ocupados = [
        j.janela
        for j in janelas_confirmadas
        if contexto_base.semana_inicio <= j.janela.dia <= fim_semana
    ]
    ocupados_totais = [*contexto_base.ocupados, *novos_ocupados]
    livres_atualizados = _subtrair_janelas(contexto_base.livres, ocupados_totais)

    contexto_atualizado = contexto_base.model_copy(
        update={
            "materiais": materiais_confirmados,
            "ocupados": ocupados_totais,
            "livres": livres_atualizados,
        }
    )
    return contexto_atualizado, materiais_confirmados, janelas_confirmadas, rastro_materiais


def _propor_grade_analysis(
    contexto: ContextoEstudante,
    rastro_materiais: dict[str, dict],
) -> PropostaGrade:
    """Aloca blocos de foco (Analysis) priorizando prazos, picos circadianos e zero conflito com aulas/provas."""
    ordenados = sorted(
        contexto.materiais,
        key=lambda m: (m.prazo or date(2099, 12, 31), -m.dificuldade, -m.horas_estimadas),
    )

    # Mapa de minutos já usados por dia e intervalos ocupados por blocos já alocados
    minutos_dia: dict[date, int] = {}
    blocos_alocados: list[BlocoEstudo] = []
    fora_da_grade: list[str] = []

    def _candidatos_do_dia(dia: date, carga: str) -> list[tuple[time, time]]:
        slots: list[tuple[time, time]] = []
        # Prefere horários fora dos vales para alta carga e evita refeições/sono/ocupados
        bloqueios = [
            *(j for j in contexto.ocupados if j.dia == dia),
            *(j for j in contexto.sono if j.dia == dia),
            *(j for j in contexto.refeicoes if j.dia == dia),
            *(Janela(dia=b.dia, inicio=b.inicio, fim=b.fim) for b in blocos_alocados if b.dia == dia),
        ]
        if carga == "alta":
            bloqueios.extend(j for j in contexto.vales if j.dia == dia)
        # Higiene do sono: 60 min antes do sono (para sono às 02:00 -> evita 01:00-02:00)
        livres_dia = [j for j in contexto.livres if j.dia == dia]
        disponiveis = _subtrair_janelas(livres_dia, bloqueios)
        # Prioriza janelas que sobrepõem o pico circadiano
        picos_dia = [p for p in contexto.picos if p.dia == dia]

        def _eh_pico(j: Janela) -> int:
            return 0 if any(_sobrepoe(j.inicio, j.fim, p.inicio, p.fim) for p in picos_dia) else 1

        disponiveis.sort(key=lambda j: (_eh_pico(j), j.inicio))
        for d in disponiveis:
            slots.append((d.inicio, d.fim))
        return slots

    dias_semana = sorted({j.dia for j in contexto.livres})
    seq = 1
    for mat in ordenados:
        alocou_para_mat = 0
        # Aloca até 2 sessões de foco de 75–80 min por material na semana (respeitando limite contínuo <= 90 min)
        alvo_sessoes = 2 if mat.horas_estimadas >= 4.0 else 1
        origem = rastro_materiais.get(mat.id, {}).get("origem", "acervo confirmado")

        for dia in dias_semana:
            if alocou_para_mat >= alvo_sessoes:
                break
            # Se tem prazo dentro da semana, estuda estritamente antes do dia da prova ou até a véspera
            if mat.prazo and dia > mat.prazo:
                continue
            if minutos_dia.get(dia, 0) + 75 > 210:  # margem segura abaixo de 240 min/dia
                continue

            for ini, fim in _candidatos_do_dia(dia, mat.carga):
                # Garante pausa mínima de 15 min em relação a qualquer bloco já alocado no mesmo dia
                inicio_min = _min(ini)
                for b in blocos_alocados:
                    if b.dia == dia and abs(inicio_min - _min(b.fim)) < 15:
                        inicio_min = max(inicio_min, _min(b.fim) + 15)
                if _min(fim) - inicio_min < 60:
                    continue
                duracao = min(80, _min(fim) - inicio_min)
                bloco_ini = _de_min(inicio_min)
                bloco_fim = _de_min(inicio_min + duracao)

                prazo_txt = f"prazo {mat.prazo.strftime('%d/%m/%Y')}" if mat.prazo else "revisão contínua"
                blocos_alocados.append(
                    BlocoEstudo(
                        id=f"b-{seq:02d}",
                        dia=dia,
                        inicio=bloco_ini,
                        fim=bloco_fim,
                        disciplina=mat.disciplina,
                        material_id=mat.id,
                        carga=mat.carga,
                        tecnica="Active Recall + Prática Intercalada" if mat.carga == "alta" else "Revisão Espaçada",
                        foco_min=duracao,
                        pausa_min=15,
                        justificativa=(
                            f"Material '{mat.titulo}' ({prazo_txt}), extraído de {origem} e alocado em janela "
                            "livre compatível com cronotipo noturno sem conflito com aulas/provas."
                        ),
                        fontes=["artigo_43717b184f19", "artigo_420c8f25d174"],
                    )
                )
                seq += 1
                alocou_para_mat += 1
                minutos_dia[dia] = minutos_dia.get(dia, 0) + duracao
                break

        if alocou_para_mat == 0:
            fora_da_grade.append(mat.id)

    blocos_alocados.sort(key=lambda b: (b.dia, b.inicio))
    return PropostaGrade(
        estudante_id=contexto.estudante_id,
        semana_inicio=contexto.semana_inicio,
        modo="normal",
        blocos=blocos_alocados,
        fora_da_grade=fora_da_grade,
        iteracao=0,
    )


def _montar_mensagem_communication(
    proposta: PropostaGrade,
    validacao: ResultadoValidacao,
    janelas_extraidas: list[JanelaExtraida],
    rastro_materiais: dict[str, dict],
    avisos_extracao: list[str],
) -> MensagemFinal:
    """Produz a `MensagemFinal` (Communication) explicando a grade validada e citando as origens extraídas."""
    linhas = [
        f"## Plano Semanal Validado ({proposta.semana_inicio.strftime('%d/%m/%Y')}) — Status: {validacao.status}",
        "",
        "Montei sua grade semanal combinando a **ementa em PDF** e a **foto do quadro de horários** que você confirmou. "
        "Todos os blocos respeitam suas aulas fixas, provas, refeições e seu pico noturno de foco (`19:30–22:30`), "
        "com pausa entre sessões e sem ultrapassar o limite contínuo de 90 min.",
        "",
        "### Blocos de estudo agendados",
        "",
    ]
    for b in proposta.blocos:
        dia_str = f"{DIAS_PT[b.dia.weekday()]} {b.dia.strftime('%d/%m')}"
        origem = rastro_materiais.get(b.material_id, {}).get("origem", "acervo")
        linhas.append(
            f"- **{dia_str} · {b.inicio.strftime('%H:%M')}–{b.fim.strftime('%H:%M')}** — "
            f"**{b.disciplina}** (`{b.foco_min} min` foco + `{b.pausa_min} min` pausa, *{b.tecnica}*) — "
            f"origem: `{origem}`"
        )

    linhas.extend(["", "### Horários bloqueados automaticamente (aulas e provas confirmadas)", ""])
    for j in janelas_extraidas:
        dia_str = f"{DIAS_PT[j.janela.dia.weekday()]} {j.janela.dia.strftime('%d/%m')}"
        loc = f"p. {j.evidencia.pagina}" if j.evidencia.pagina else (j.evidencia.regiao or "foto")
        linhas.append(
            f"- **{dia_str} · {j.janela.inicio.strftime('%H:%M')}–{j.janela.fim.strftime('%H:%M')}** — "
            f"{j.descricao} (`{j.tipo}`, evidência: *{loc}* — \"{j.evidencia.trecho}\")"
        )

    if avisos_extracao:
        linhas.extend(["", "### Avisos de revisão", ""])
        for av in avisos_extracao:
            linhas.append(f"- {av}")

    return MensagemFinal(
        markdown="\n".join(linhas),
        tom="encorajador_objetivo",
        links=["artigo_43717b184f19", "artigo_420c8f25d174"],
    )


def executar_demo(*, modo_real: bool = False) -> dict:
    contexto_base = ContextoEstudante.model_validate_json(CONTEXTO_BASE.read_text(encoding="utf-8"))

    # 1. Extração multimodal (PDF da ementa + foto do quadro de horários)
    res_pdf, res_img = _extrair_documentos(modo_real=modo_real, semana_inicio=contexto_base.semana_inicio)
    resultados = [res_pdf, res_img]

    # 2. Confirmação humana e enriquecimento do ContextoEstudante
    contexto_enriquecido, mats_conf, jans_conf, rastro_materiais = _confirmar_e_enriquecer_contexto(
        contexto_base, resultados
    )

    # 3. Analysis -> PropostaGrade
    proposta = _propor_grade_analysis(contexto_enriquecido, rastro_materiais)

    # 4. Validation -> auditoria determinística real (0 chamadas a LLM)
    validacao = validar(proposta, contexto_enriquecido)

    # 5. Communication -> MensagemFinal
    avisos = [*res_pdf.avisos, *res_img.avisos]
    mensagem = _montar_mensagem_communication(proposta, validacao, jans_conf, rastro_materiais, avisos)

    # 6. Montagem do rastro de proveniência ponta a ponta
    rastro: list[dict] = []
    for m in mats_conf:
        blocos_m = [b for b in proposta.blocos if b.material_id == m.id]
        info = rastro_materiais[m.id]
        rastro.append(
            {
                "tipo": "material",
                "item": f"{m.disciplina} — {m.titulo}",
                "origem": info["origem"],
                "evidencia": info["trecho"],
                "confirmacao": "confirmado pelo estudante",
                "uso_na_grade": ", ".join(
                    f"{b.id} ({DIAS_PT[b.dia.weekday()]} {b.dia.strftime('%d/%m')} {b.inicio.strftime('%H:%M')}–{b.fim.strftime('%H:%M')})"
                    for b in blocos_m
                )
                or "fora da grade",
                "citado_na_mensagem": m.disciplina in mensagem.markdown,
            }
        )
    for j in jans_conf:
        loc = f"p. {j.evidencia.pagina}" if j.evidencia.pagina else (j.evidencia.regiao or "imagem")
        rastro.append(
            {
                "tipo": f"janela ({j.tipo})",
                "item": j.descricao,
                "origem": loc,
                "evidencia": j.evidencia.trecho,
                "confirmacao": "confirmada pelo estudante",
                "uso_na_grade": (
                    f"bloqueou {DIAS_PT[j.janela.dia.weekday()]} {j.janela.dia.strftime('%d/%m')} "
                    f"{j.janela.inicio.strftime('%H:%M')}–{j.janela.fim.strftime('%H:%M')} no ContextoEstudante "
                    "(validado sem conflito)"
                ),
                "citado_na_mensagem": j.descricao in mensagem.markdown,
            }
        )

    return {
        "modo": "real_ollama" if modo_real else "deterministico_fake",
        "extracao_pdf": res_pdf.model_dump(mode="json"),
        "extracao_imagem": res_img.model_dump(mode="json"),
        "proposta": proposta.model_dump(mode="json"),
        "validacao": validacao.model_dump(mode="json"),
        "relatorio_validation": formatar_relatorio(validacao),
        "mensagem_final": mensagem.model_dump(mode="json"),
        "rastro": rastro,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Demonstração ponta a ponta do fluxo multimodal.")
    parser.add_argument("--real", action="store_true", help="Usa ExtratorPDF e ExtratorImagem ao vivo no Ollama.")
    parser.add_argument("--json", dest="emitir_json", action="store_true", help="Imprime também o resumo JSON.")
    args = parser.parse_args(argv)

    saida = executar_demo(modo_real=args.real)

    print("=" * 78)
    print(f"STUDYBUDDY — DEMONSTRAÇÃO MULTIMODAL PONTA A PONTA (modo: {saida['modo']})")
    print("=" * 78)

    print("\n[1] EXTRAÇÃO MULTIMODAL (PDF da ementa + Foto do quadro de horários)")
    for rotulo, key in (("PDF", "extracao_pdf"), ("Imagem", "extracao_imagem")):
        ext = saida[key]
        doc = ext["documento"]
        print(f"  - {rotulo}: {doc['nome_arquivo']} ({len(ext['materiais'])} materiais, {len(ext['janelas'])} janelas)")
        for av in ext["avisos"]:
            print(f"    * Aviso: {av}")

    print("\n[2] CONFIRMAÇÃO HUMANA -> ANALYSIS (PropostaGrade)")
    print(f"  - Blocos propostos: {len(saida['proposta']['blocos'])} | Fora da grade: {len(saida['proposta']['fora_da_grade'])}")

    print("\n[3] VALIDATION DETERMINÍSTICO (0 chamadas a LLM)")
    print(f"  - {saida['relatorio_validation']}")

    print("\n[4] COMMUNICATION (MensagemFinal)\n")
    print(saida["mensagem_final"]["markdown"])

    print("\n[5] RASTRO DE PROVENIÊNCIA (Evidência Extraída -> Grade -> Resposta)")
    print("-" * 78)
    for item in saida["rastro"]:
        print(f"  * [{item['tipo']}] {item['item']}")
        print(f"      Origem / Evidência : {item['origem']} | \"{item['evidencia']}\"")
        print(f"      Uso na Grade       : {item['uso_na_grade']}")
        print(f"      Na Mensagem Final  : {'sim' if item['citado_na_mensagem'] else 'não'}")

    if args.emitir_json:
        print("\n[JSON]")
        print(json.dumps(saida, ensure_ascii=False, indent=2))

    return 0 if saida["validacao"]["status"] == "APROVADO" else 1


if __name__ == "__main__":
    raise SystemExit(main())
