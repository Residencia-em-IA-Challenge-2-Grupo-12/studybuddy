"""Analysis Agent ([3.x]) sobre as fixtures. Sem LLM: rodam no CI."""

from datetime import date, time
from pathlib import Path

import pytest

from app.modules.agentes.analysis import AgenteAnalysis
from app.modules.agentes.analysis import invariantes as inv
from app.modules.agentes.analysis.janelas import subtrair, unir
from app.modules.agentes.contratos import ContextoEstudante, PropostaGrade
from app.modules.agentes.maestro import RestricoesPlanejamento

FIXTURES = Path(__file__).parent / "fixtures"
CONTEXTOS = sorted(p.stem for p in (FIXTURES / "contexto").glob("*.json"))


def contexto(nome: str) -> ContextoEstudante:
    return ContextoEstudante.model_validate_json((FIXTURES / "contexto" / f"{nome}.json").read_text(encoding="utf-8"))


def proposta(nome: str) -> PropostaGrade:
    return PropostaGrade.model_validate_json((FIXTURES / "proposta" / f"{nome}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- intervalos
def test_unir_e_subtrair():
    assert unir([(60, 120), (0, 30), (100, 200)]) == [(0, 30), (60, 200)]
    assert subtrair([(0, 600)], [(60, 120), (300, 400)]) == [(0, 60), (120, 300), (400, 600)]
    assert subtrair([(0, 60)], [(0, 60)]) == []


# ---------------------------------------------------------------- [3.1] critérios de aceite
@pytest.mark.parametrize("nome", CONTEXTOS)
def test_proposta_respeita_as_regras(nome):
    ctx = contexto(nome)
    p = AgenteAnalysis().propor(ctx)
    assert p.blocos, "toda fixture tem tempo livre: a grade não pode sair vazia"
    assert inv.todas(p, ctx) == {}  # sem alta carga em vale, nada fora dos livres, nada após prazo, sem sobreposição


@pytest.mark.parametrize("nome", CONTEXTOS)
def test_proposta_valida_no_contrato(nome):
    p = AgenteAnalysis().propor(contexto(nome))
    assert PropostaGrade.model_validate_json(p.model_dump_json()) == p


def test_alta_carga_prefere_o_pico():
    ctx = contexto("matutino")
    picos = {(j.dia, j.inicio, j.fim) for j in ctx.picos}
    alta = [b for b in AgenteAnalysis().propor(ctx).blocos if b.carga == "alta"]
    no_pico = [b for b in alta if any(d == b.dia and i <= b.inicio and b.fim <= f for d, i, f in picos)]
    assert len(no_pico) / len(alta) >= 0.8


def test_baixa_carga_vai_para_o_vale():
    ctx = contexto("matutino")
    baixa = [b for b in AgenteAnalysis().propor(ctx).blocos if b.carga == "baixa"]
    assert all(time(13) <= b.inicio < time(15) for b in baixa)  # vale pós-almoço da fixture


def test_materia_se_espalha_pela_semana():
    calc = [b for b in AgenteAnalysis().propor(contexto("matutino")).blocos if b.material_id == "calc-01"]
    assert len({b.dia for b in calc}) >= 3


def test_deterministico():
    ctx = contexto("vespertino")
    assert AgenteAnalysis().propor(ctx) == AgenteAnalysis().propor(ctx)


def test_sem_espaco_vai_para_fora_da_grade():
    ctx = contexto("agenda_cheia")
    ctx.materiais[0].horas_estimadas = 40  # muito mais que as noites livres
    p = AgenteAnalysis().propor(ctx)
    assert ctx.materiais[0].id in p.fora_da_grade
    assert inv.todas(p, ctx) == {}


def test_prazo_antes_da_semana_nao_agenda():
    ctx = contexto("matutino")
    ctx.materiais[0].prazo = date(2026, 11, 1)
    p = AgenteAnalysis().propor(ctx)
    assert ctx.materiais[0].id in p.fora_da_grade
    assert all(b.material_id != ctx.materiais[0].id for b in p.blocos)


# ---------------------------------------------------------------- invariantes acusam a fixture plantada
def test_invariantes_acham_as_violacoes_plantadas():
    achados = inv.todas(proposta("violacoes"), contexto("matutino"))
    assert achados["fora_dos_livres"] == ["b1", "b3"]   # aula de segunda 9h e horário de sono
    assert achados["alta_em_vale"] == ["b2"]


def test_proposta_valida_passa_nos_invariantes():
    assert inv.todas(proposta("valida"), contexto("matutino")) == {}


# ---------------------------------------------------------------- [3.2] Pomodoro adaptativo e prioridade
from app.modules.agentes.analysis import prioridade  # noqa: E402
from app.modules.agentes.analysis.pomodoro import ritmo  # noqa: E402
from app.modules.agentes.contratos import DiretivaMaestro  # noqa: E402

REDUCAO = DiretivaMaestro(intencao="planejar a semana", rota="reducao_danos")


@pytest.mark.parametrize("indice,esperado", [(0.95, (50, 10)), (0.7, (50, 10)), (0.6, (25, 5)),
                                             (0.4, (25, 5)), (0.39, (25, 10)), (0.0, (25, 10))])
def test_tabela_do_pomodoro(indice, esperado):
    r = ritmo(indice)
    assert (r.foco_min, r.pausa_min) == esperado


def test_fadiga_e_alta_energia_geram_blocos_de_tamanhos_diferentes():
    fadiga, energia = AgenteAnalysis().propor(contexto("fadiga")), AgenteAnalysis().propor(contexto("alta_energia"))
    assert {b.foco_min for b in fadiga.blocos} == {25} and {b.pausa_min for b in fadiga.blocos} == {10}
    assert {b.foco_min for b in energia.blocos} == {50} and {b.pausa_min for b in energia.blocos} == {10}


@pytest.mark.parametrize("nome,duracao,foco,pausa,preset", [
    ("fadiga", 30, 20, 10, None),
    ("fadiga", 35, 25, 10, "pomodoro_25_10"),
    ("alta_energia", 60, 50, 10, "pomodoro_50_10"),
    ("matutino", 30, 25, 5, "pomodoro_25_5"),
])
def test_duracao_reservada_preserva_pausa_do_checkin(nome, duracao, foco, pausa, preset):
    ctx = contexto(nome)
    p = AgenteAnalysis().propor(ctx, restricoes=RestricoesPlanejamento(duracao_bloco_min=duracao))
    assert {(b.foco_min, b.pausa_min, b.preset_id) for b in p.blocos} == {(foco, pausa, preset)}


def test_material_com_prazo_em_2_dias_e_agendado_antes_do_prazo():
    ctx = contexto("prazo_apertado")
    fis = next(m for m in ctx.materiais if m.id == "fis-01")
    assert (fis.prazo - ctx.semana_inicio).days == 2
    p = AgenteAnalysis().propor(ctx)
    blocos_fis = [b for b in p.blocos if b.material_id == "fis-01"]
    assert "fis-01" not in p.fora_da_grade
    assert len(blocos_fis) == prioridade.blocos(fis, 25, ctx.semana_inicio)  # todos os blocos, com os extras
    assert all(b.dia < fis.prazo for b in blocos_fis)


def test_urgente_pega_os_picos_antes_dos_outros():
    ctx = contexto("prazo_apertado")
    fis = next(m for m in ctx.materiais if m.id == "fis-01")
    picos = [(j.dia, j.inicio, j.fim) for j in ctx.picos if j.dia < fis.prazo]
    no_pico = [b for b in AgenteAnalysis().propor(ctx).blocos
               if any(d == b.dia and i <= b.inicio and b.fim <= f for d, i, f in picos)]
    assert no_pico and {b.material_id for b in no_pico} == {"fis-01"}  # os picos antes da prova são da física


def test_ordem_por_prazo_e_dificuldade():
    ctx = contexto("prazo_apertado")
    ids = [m.id for m in prioridade.ordenar(ctx.materiais, ctx.semana_inicio)]
    assert ids[:2] == ["fis-01", "calc-01"]          # prazos de 2 e 4 dias
    assert ids[2:] == ["prog-01", "hist-01", "ing-01"]  # sem prazo: dificuldade 3, 2, 1


def test_mais_dificil_ganha_mais_blocos():
    ctx = contexto("matutino")
    calc, prog = (next(m for m in ctx.materiais if m.id == i) for i in ("calc-01", "prog-01"))
    assert prioridade.blocos(calc, 25, ctx.semana_inicio) == 10 + 1  # 4h, dificuldade 4
    assert prioridade.blocos(prog, 25, ctx.semana_inicio) == 8       # 3h, dificuldade 3, sem prazo


def test_reducao_de_danos_gera_um_dia_mais_leve():
    ctx = contexto("fadiga")
    normal, leve = AgenteAnalysis().propor(ctx), AgenteAnalysis().propor(ctx, REDUCAO)
    assert leve.modo == "reducao_danos"
    assert all(b.carga == "baixa" for b in leve.blocos)
    assert {"calc-01", "prog-01"} <= set(leve.fora_da_grade)
    assert all(b.pausa_min == 15 for b in leve.blocos)
    por_dia = {}
    for b in leve.blocos:
        por_dia[b.dia] = por_dia.get(b.dia, 0) + 1
    assert max(por_dia.values()) <= 3
    assert len(leve.blocos) < len(normal.blocos)
    assert inv.todas(leve, ctx) == {}


@pytest.mark.parametrize("nome", CONTEXTOS)
def test_reducao_de_danos_respeita_as_regras(nome):
    ctx = contexto(nome)
    assert inv.todas(AgenteAnalysis().propor(ctx, REDUCAO), ctx) == {}


# ---------------------------------------------------------------- [3.3] Reajuste a partir das violações
from collections import Counter  # noqa: E402

from app.modules.agentes.contratos import ResultadoValidacao, Violacao  # noqa: E402


def resultado(nome: str) -> ResultadoValidacao:
    return ResultadoValidacao.model_validate_json((FIXTURES / "resultado" / f"{nome}.json").read_text(encoding="utf-8"))


def foco_no_dia(p: PropostaGrade, dia) -> int:
    return sum(b.foco_min for b in p.blocos if b.dia == dia)


def test_reajuste_remove_as_violacoes_plantadas_sem_criar_outras():
    ctx, antes = contexto("matutino"), proposta("violacoes")
    assert inv.todas(antes, ctx)  # a fixture começa errada
    depois = AgenteAnalysis().reajustar(antes, resultado("reprovado").violacoes, ctx)
    assert inv.todas(depois, ctx) == {}
    assert PropostaGrade.model_validate_json(depois.model_dump_json()) == depois
    assert depois.iteracao == antes.iteracao + 1


def test_reajuste_mexe_so_no_que_foi_apontado():
    ctx, antes = contexto("matutino"), proposta("violacoes")
    depois = AgenteAnalysis().reajustar(antes, resultado("reprovado").violacoes, ctx)
    ids = {b.id for b in depois.blocos}
    assert {"b1", "b2", "b3"}.isdisjoint(ids)
    b4 = next(b for b in antes.blocos if b.id == "b4")
    assert b4 in depois.blocos  # intacto: mesmo dia, horário e conteúdo
    novos = [b for b in depois.blocos if b.id.startswith("r1-")]
    assert Counter(b.material_id for b in novos) == Counter({"calc-01": 2, "prog-01": 1})
    saidos = {(b.dia, b.inicio) for b in antes.blocos if b.id in {"b1", "b2", "b3"}}
    assert all((b.dia, b.inicio) not in saidos for b in novos)  # não volta para o horário reprovado


def test_reajuste_sem_violacoes_nao_mexe_nos_blocos():
    ctx = contexto("matutino")
    p = AgenteAnalysis().propor(ctx)
    assert AgenteAnalysis().reajustar(p, [], ctx).blocos == p.blocos


def test_sobrecarga_corta_o_excesso_e_nao_sobrecarrega_outro_dia():
    ctx = contexto("matutino")
    antes = AgenteAnalysis().propor(ctx)
    v = resultado("sobrecarga").violacoes[0]  # quarta-feira, excesso de 120 min
    depois = AgenteAnalysis().reajustar(antes, [v], ctx)
    assert foco_no_dia(depois, v.dia) <= foco_no_dia(antes, v.dia) - v.excesso_min
    assert not any(b.id.startswith("r1-") and b.dia == v.dia for b in depois.blocos)  # nada novo no dia cortado
    limite = sum(1 for b in depois.blocos if b.dia == v.dia)
    for dia in {b.dia for b in depois.blocos if b.id.startswith("r1-")}:
        assert sum(1 for b in depois.blocos if b.dia == dia) <= limite
    assert inv.todas(depois, ctx) == {}


def test_sobrecarga_corta_primeiro_o_menos_prioritario():
    ctx = contexto("matutino")
    antes = AgenteAnalysis().propor(ctx)
    v = Violacao(regra="SOBRECARGA", dia=ctx.semana_inicio, mensagem="excesso", excesso_min=25)
    depois = AgenteAnalysis().reajustar(antes, [v], ctx)
    cortado = ({b.id for b in antes.blocos} - {b.id for b in depois.blocos}).pop()
    assert next(b for b in antes.blocos if b.id == cortado).material_id == "ing-01"  # sem prazo, dificuldade 1


def test_sem_como_resolver_reduz_a_carga_e_diz_o_que_ficou_de_fora():
    ctx = contexto("agenda_cheia")
    for m in ctx.materiais:
        m.horas_estimadas = 40  # lota todas as janelas
    antes = AgenteAnalysis().propor(ctx)
    alvo = antes.blocos[0]
    v = Violacao(regra="CONFLITO_AGENDA", dia=alvo.dia, bloco_id=alvo.id, mensagem="conflito")
    depois = AgenteAnalysis().reajustar(antes, [v], ctx)
    assert len(depois.blocos) == len(antes.blocos) - 1
    assert alvo.material_id in depois.fora_da_grade
    assert inv.todas(depois, ctx) == {}


def test_violacao_sem_bloco_usa_os_invariantes_do_dia():
    ctx, antes = contexto("matutino"), proposta("violacoes")
    b2 = next(b for b in antes.blocos if b.id == "b2")
    v = Violacao(regra="INTEGRIDADE_CIRCADIANA", dia=b2.dia, mensagem="alta carga no vale")
    depois = AgenteAnalysis().reajustar(antes, [v], ctx)
    assert "b2" not in {b.id for b in depois.blocos}
    assert {"b1", "b3", "b4"} <= {b.id for b in depois.blocos}  # outros dias não foram apontados


# ---------------------------------------------------------------- justificativa por LLM (chat e busca falsos)
import json as _json  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from langchain_core.documents import Document  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.modules.agentes.analysis.tecnicas import TECNICA_PADRAO  # noqa: E402

ARTIGO_INTERCALADA = "artigo_03_interleaving_rohwer.txt"


def buscar_fake(consulta: str) -> list[Document]:
    return [Document(page_content="prática intercalada...", metadata={"source": f"../api/data/{ARTIGO_INTERCALADA}"})]


class ChatFake:
    """Devolve sempre a mesma saída e conta as chamadas."""

    def __init__(self, saida):
        self.saida, self.prompts = saida, []

    def invoke(self, prompt):
        self.prompts.append(prompt)
        if isinstance(self.saida, Exception):
            raise self.saida
        return SimpleNamespace(content=self.saida if isinstance(self.saida, str) else _json.dumps(self.saida))


BOA = {"tecnica": "Prática intercalada",
       "justificativa": f"Alternar tipos de problema melhora a discriminação [Fonte: {ARTIGO_INTERCALADA}]."}


def justificar(saida, nome="matutino", buscar=buscar_fake):
    ctx = contexto(nome)
    p = AgenteAnalysis().propor(ctx)
    chat = ChatFake(saida)
    pj, relatos = AgenteAnalysis().justificar(p, ctx, chat=chat, buscar=buscar)
    return p, pj, relatos, chat


def campos_fixos(p):
    return [(b.id, b.dia, b.inicio, b.fim, b.carga, b.material_id, b.foco_min, b.pausa_min) for b in p.blocos]


def test_justificativa_valida_entra_nos_blocos_sem_mexer_na_grade():
    p, pj, relatos, chat = justificar(BOA)
    assert campos_fixos(pj) == campos_fixos(p)
    assert all(b.tecnica == "Prática intercalada" and b.fontes == [ARTIGO_INTERCALADA] for b in pj.blocos)
    assert all(r.usou_llm for r in relatos)
    assert len(chat.prompts) == len({b.material_id for b in p.blocos})  # uma chamada por material
    assert PropostaGrade.model_validate_json(pj.model_dump_json()) == pj


def test_prompt_traz_a_carga_as_tecnicas_e_os_trechos():
    _, _, _, chat = justificar(BOA)
    prompt = chat.prompts[0]
    assert "CARGA COGNITIVA: alta" in prompt and "active recall" in prompt and ARTIGO_INTERCALADA in prompt


def test_citacao_inventada_e_removida_e_sem_nenhuma_valida_fica_o_padrao():
    inventada = {"tecnica": "Prática intercalada",
                 "justificativa": "Funciona muito bem para exatas [Fonte: artigo_99_inventado.txt]."}
    p, pj, relatos, _ = justificar(inventada)
    assert pj.blocos == p.blocos  # técnica padrão mantida
    assert all(r.motivo_padrao == "nenhuma citação válida" and r.removidas == ["artigo_99"] for r in relatos)


def test_marcador_aberto_invalida_justificativa_mesmo_com_fonte_valida():
    _, proposta, relatos, _ = justificar({
        "tecnica": "Prática intercalada",
        "justificativa": f"Troque de assunto ao retomar [Fonte: {ARTIGO_INTERCALADA}]. Veja [Fragmento #2",
    })
    assert not relatos[0].usou_llm


def test_citacao_inventada_sai_do_texto_quando_sobra_uma_valida():
    mista = {"tecnica": "Prática intercalada",
             "justificativa": f"Alternar ajuda [Fonte: {ARTIGO_INTERCALADA}]. Dormir cura tudo [Fonte: artigo_99_x.txt]."}
    _, pj, relatos, _ = justificar(mista)
    assert "artigo_99" not in pj.blocos[0].justificativa
    assert relatos[0].usou_llm and relatos[0].removidas == ["artigo_99"]


@pytest.mark.parametrize("fonte", [
    "artigo_123_metacognicao_silva.txt",   # legado acima de 100
    "artigo_ab12cd34ef56",                 # id da camada ouro (artigo_<sha256[:12]>)
])
def test_citacao_com_id_novo_da_base_entra_nos_blocos(fonte):
    def buscar(consulta):
        return [Document(page_content="prática intercalada...", metadata={"source": fonte})]
    saida = {"tecnica": "Prática intercalada",
             "justificativa": f"Alternar tipos de problema melhora a discriminação [Fonte: {fonte}]."}
    _, pj, relatos, _ = justificar(saida, buscar=buscar)
    assert all(b.fontes == [fonte] for b in pj.blocos)
    assert all(r.usou_llm and not r.removidas for r in relatos)


def test_resolver_citadas_aceita_ids_legados_e_da_ouro_sem_diferenciar_maiusculas():
    from app.modules.rag.fontes import resolver_citadas
    trechos = [Document(page_content="a", metadata={"source": "../api/data/artigo_03_interleaving_rohwer.txt"}),
               Document(page_content="b", metadata={"source": "artigo_AB12CD34EF56"}),
               Document(page_content="c", metadata={"source": "artigo_123_x.txt"})]
    citadas = ["artigo_ab12cd34ef56", "artigo_03", "artigo_123", "artigo_99", "artigo_03"]
    assert resolver_citadas(citadas, trechos) == [
        "artigo_AB12CD34EF56", "artigo_03_interleaving_rohwer.txt", "artigo_123_x.txt"]


@pytest.mark.parametrize("saida,motivo", [
    ("isto não é json", "JSON fora do esquema"),
    ({"tecnica": "X"}, "JSON fora do esquema"),                         # falta a justificativa
    ({**BOA, "dia": "2026-12-01"}, "JSON fora do esquema"),             # tentou mexer na grade
    (ConnectionError("ollama fora do ar"), "falha ao chamar o LLM: ConnectionError"),
])
def test_falha_do_llm_mantem_a_tecnica_padrao(saida, motivo):
    p, pj, relatos, _ = justificar(saida)
    assert pj.blocos == p.blocos
    assert all(r.motivo_padrao.startswith(motivo) and not r.usou_llm for r in relatos)
    assert {b.tecnica for b in pj.blocos} <= {t for t, _, _ in TECNICA_PADRAO.values()}


def test_sem_trechos_na_base_nao_chama_o_llm():
    _, _, relatos, chat = justificar(BOA, buscar=lambda consulta: [])
    assert chat.prompts == [] and all(r.motivo_padrao for r in relatos)


def test_reducao_de_danos_aparece_no_estado_do_prompt():
    ctx = contexto("fadiga")
    p = AgenteAnalysis().propor(ctx, REDUCAO)
    chat = ChatFake(BOA)
    AgenteAnalysis().justificar(p, ctx, chat=chat, buscar=buscar_fake)
    assert "reducao danos" in chat.prompts[0]


def test_modelo_do_analysis_e_configuravel_por_variavel_de_ambiente(monkeypatch):
    monkeypatch.setenv("OLLAMA_ANALYSIS_MODEL", "gemma3:12b")
    assert Settings().ollama_analysis_model == "gemma3:12b"

def test_alocacao_contigua_usa_pico_neutro_e_so_entao_o_vale():
    from app.modules.agentes.contratos import Janela, gerar_bloco_ocorrencia_id
    from app.modules.agentes.validation import validar

    ctx = contexto("matutino")
    dia = ctx.semana_inicio

    def janela(ini, fim):
        return Janela(dia=dia, inicio=time.fromisoformat(ini), fim=time.fromisoformat(fim))

    m = ctx.materiais[1].model_copy(update={"horas_estimadas": 1.5, "dificuldade": 3, "prazo": None})
    assert m.carga == "alta"
    ctx = ctx.model_copy(update={
        "materiais": [m], "livres": [janela("08:00", "08:30"), janela("10:30", "11:00"), janela("13:00", "13:30")],
        "picos": [janela("08:10", "08:20")], "vales": [janela("13:00", "14:00")],
    })
    agente = AgenteAnalysis()
    p = agente.propor(ctx)
    cruzando, neutro, vale = p.blocos
    assert cruzando.inicio == time(8) and cruzando.fim == time(8, 25)
    assert [b.alinhamento for b in p.blocos] == ["preferido", "aceitavel", "fallback_vale"]
    assert vale.bloco_ocorrencia_id == gerar_bloco_ocorrencia_id(ctx.estudante_id, dia, vale.inicio, vale.fim, m.id)
    assert p.deficit_min == 15
    validacao = validar(p, ctx)
    assert validacao.status == "APROVADO"
    assert [a.codigo for a in validacao.avisos] == ["FALLBACK_VALE", "DEFICIT_ESTUDO"]
    assert validacao.avisos[0].blocos_ids == [vale.bloco_ocorrencia_id]

    v = Violacao(regra="CONFLITO_AGENDA", dia=dia, bloco_id=neutro.id, mensagem="Evento chegou depois da prévia.")
    revisada = agente.reajustar(p, [v], ctx)
    assert revisada.blocos == [cruzando, vale] and revisada.deficit_min == 40
    assert validar(revisada, ctx).avisos == validacao.avisos

    meta_menor = ctx.model_copy(update={"materiais": [m.model_copy(update={"horas_estimadas": 0.8})]})
    assert [b.alinhamento for b in agente.propor(meta_menor).blocos] == ["preferido", "aceitavel"]


def test_intervalos_rigidos_retirados_antes_de_ranquear_alinhamento():
    from app.modules.agentes.analysis.janelas import trechos_livres
    from app.modules.agentes.contratos import Janela

    ctx = contexto("matutino")

    def janela(ini, fim):
        return Janela(dia=ctx.semana_inicio, inicio=time.fromisoformat(ini), fim=time.fromisoformat(fim))

    ctx = ctx.model_copy(update={
        "livres": [janela("06:00", "23:00")], "sono": [janela("22:00", "23:00")],
        "refeicoes": [janela("12:00", "13:00")], "ocupados": [janela("08:00:01", "09:00:01")],
    })
    assert [(t.ini, t.fim) for t in trechos_livres(ctx)] == [(360, 480), (541, 720), (780, 1260)]


def test_justificativa_respeita_catalogo_e_preserva_reserva():
    saida = {**BOA, "preset_id": "pomodoro_25_5", "card_id": "card_recuperacao_ativa"}
    p, atualizada, relatos, chat = justificar(saida)
    assert campos_fixos(p) == campos_fixos(atualizada)
    assert len(relatos) == len(chat.prompts) and all(r.usou_llm for r in relatos)
    assert {b.card_id for b in atualizada.blocos} == {"card_recuperacao_ativa"}
    assert {b.preset_id for b in atualizada.blocos} == {"pomodoro_25_5"}

    p, atualizada, relatos, chat = justificar({**saida, "card_id": "card_inventado"})
    assert atualizada == p and all(r.motivo_padrao.startswith("JSON fora do esquema") for r in relatos)
    assert len(relatos) == len(chat.prompts)


def test_justificativa_porteiro_somente_por_opcao(monkeypatch):
    from app.modules.rag import repository

    documentos = buscar_fake("")
    monkeypatch.setattr(repository, "buscar", lambda *_a, **_kw: [(documentos[0], 1.2)])
    monkeypatch.setattr(repository, "barrada", lambda dist: dist > 1.0)
    agente = AgenteAnalysis()
    ctx = contexto("matutino")
    p = agente.propor(ctx)
    chat = ChatFake(BOA)
    _, relatos = agente.justificar(p, ctx, chat=chat)
    assert chat.prompts and all(r.usou_llm for r in relatos)
    chat.prompts.clear()
    p2, _ = agente.justificar(p, ctx, chat=chat, aplicar_porteiro=True)
    assert p2 == p and chat.prompts == []

def test_preferencia_por_pico_preserva_encaixes_nas_bordas():
    from app.modules.agentes.contratos import Janela

    ctx = contexto("matutino")
    dia = ctx.semana_inicio
    m = ctx.materiais[1].model_copy(update={"horas_estimadas": 0.8, "dificuldade": 3, "prazo": None})
    ctx = ctx.model_copy(update={
        "materiais": [m],
        "livres": [Janela(dia=dia, inicio=time(8), fim=time(9))],
        "picos": [Janela(dia=dia, inicio=time(8, 10), fim=time(8, 35))],
        "vales": [],
    })
    p = AgenteAnalysis().propor(ctx)
    assert [b.inicio for b in p.blocos] == [time(8), time(8, 30)]
    assert all(b.alinhamento == "preferido" for b in p.blocos)
    assert p.deficit_min == 0
