"""Testes unitários da Fundação de Dados do Research Agent (Etapa 1: Issues #40, #13 e #14)."""

from __future__ import annotations

import sqlite3
from datetime import date, time, timedelta
from pathlib import Path

import pytest
from langchain_core.documents import Document

from app.modules.agentes.contratos import CheckIn, ContextoEstudante, Material
from app.modules.agentes.research.agente import AgenteResearch
from app.modules.agentes.research.acervo import (
    buscar_evidencias,
    metadados_do_artigo,
    criar_material,
    inferir_carga_cognitiva,
)
from app.modules.agentes.research.banco import (
    HorarioSono,
    HorariosRefeicoes,
    MetaEstudo,
    PerfilEstudante,
    RegistroCheckIn,
    RegistroHistoricoEstudo,
    RepositorioEstudante,
)
from app.modules.agentes.research.circadiano import (
    EscalasCheckIn,
    calcular_indice_capacidade,
    classificar_estado_capacidade,
    derivar_picos_e_vales,
    dias_da_semana,
    expandir_janelas_refeicoes,
    expandir_janelas_sono,
    mapear_escalas_para_checkin,
)

FIXTURES_CONTEXTO = Path(__file__).resolve().parent / "fixtures" / "contexto"


@pytest.mark.parametrize("dia_da_semana,usa_checkin", [(-1, False), (0, True), (6, True), (7, False), (14, True)])
def test_contexto_usa_checkin_salvo_de_hoje_ou_da_semana_planejada(dia_da_semana, usa_checkin):
    semana = date.today() - timedelta(days=14)
    repo = RepositorioEstudante(":memory:")
    registro = repo.registrar_checkin(RegistroCheckIn(
        estudante_id="est-01", data_referencia=semana + timedelta(days=dia_da_semana),
        checkin=CheckIn(energia=1, horas_sono=5, estresse=4),
        indice_capacidade=0.2, humor=2, fadiga=5,
    ))
    ctx = AgenteResearch(repositorio=repo).montar_contexto(registro.estudante_id, semana, persistir=False)
    if usa_checkin:
        assert (ctx.checkin, ctx.humor, ctx.fadiga) == (registro.checkin, 2, 5)
    else:
        assert (ctx.checkin, ctx.humor, ctx.fadiga) == (CheckIn(energia=3, horas_sono=7, estresse=2), None, None)


# ==============================================================================
# [2.1] Testes do Banco do Estudante (Issue #40)
# ==============================================================================
def test_banco_crud_perfil_materiais_metas_e_checkins(tmp_path: Path):
    db_file = tmp_path / "estudantes_test.db"
    repo = RepositorioEstudante(db_file)

    perfil = PerfilEstudante(
        estudante_id="est-01",
        nome="Lucas",
        cronotipo="matutino",
        sono=HorarioSono(inicio=time(22, 30), fim=time(5, 30)),
        refeicoes=HorariosRefeicoes(almoco=time(12, 0), jantar=time(18, 0)),
        agenda_conectada=True,
    )
    repo.salvar_perfil(perfil)

    recuperado = repo.obter_perfil("est-01")
    assert recuperado == perfil
    assert len(repo.listar_perfis()) == 1

    materiais = [
        Material(
            id="calc-01",
            disciplina="Cálculo I",
            titulo="Limites e derivadas",
            carga="alta",
            horas_estimadas=4.0,
            dificuldade=4,
            prazo=date(2026, 12, 4),
        ),
        Material(
            id="hist-01",
            disciplina="História",
            titulo="Leitura Era Vargas",
            carga="baixa",
            horas_estimadas=2.0,
            dificuldade=2,
            prazo=None,
        ),
    ]
    repo.salvar_materiais("est-01", materiais)
    assert repo.listar_materiais("est-01") == materiais

    meta = MetaEstudo(
        id="meta-concurso",
        estudante_id="est-01",
        titulo="Concluir edital base em 8 semanas",
        horas_semanais_meta=15.0,
        prazo_final=date(2027, 1, 31),
        prioridade=5,
    )
    repo.salvar_meta(meta)
    assert repo.listar_metas("est-01") == [meta]

    ck1 = RegistroCheckIn(
        estudante_id="est-01",
        data_referencia=date(2026, 11, 29),
        checkin=CheckIn(energia=2, horas_sono=5.5, estresse=4),
        indice_capacidade=0.35,
        humor=2,
        qualidade_sono=2,
        fadiga=4,
    )
    ck2 = RegistroCheckIn(
        estudante_id="est-01",
        data_referencia=date(2026, 11, 30),
        checkin=CheckIn(energia=4, horas_sono=7.5, estresse=2),
        indice_capacidade=0.75,
        humor=4,
        qualidade_sono=4,
        fadiga=2,
    )
    repo.registrar_checkin(ck1)
    repo.registrar_checkin(ck2)
    assert repo.obter_ultimo_checkin("est-01") == ck2
    assert len(repo.listar_checkins("est-01")) == 2

    sessao = RegistroHistoricoEstudo(
        id="sess-01",
        estudante_id="est-01",
        material_id="calc-01",
        dia=date(2026, 11, 30),
        minutos_estudados=50,
        tecnica="Active Recall",
    )
    repo.registrar_sessao_estudo(sessao)
    assert repo.listar_historico_estudo("est-01") == [sessao]

    assert repo.remover_material("est-01", "hist-01") is True
    assert len(repo.listar_materiais("est-01")) == 1


def test_banco_salvar_e_recuperar_snapshot_contexto():
    repo = RepositorioEstudante(":memory:")
    ctx_json = (FIXTURES_CONTEXTO / "matutino.json").read_text(encoding="utf-8")
    ctx = ContextoEstudante.model_validate_json(ctx_json)

    repo.salvar_contexto(ctx)
    obtido = repo.obter_contexto(ctx.estudante_id, ctx.semana_inicio)
    assert obtido == ctx
    assert repo.listar_materiais(ctx.estudante_id) == ctx.materiais
    ultimo_ck = repo.obter_ultimo_checkin(ctx.estudante_id)
    assert ultimo_ck is not None
    assert ultimo_ck.checkin == ctx.checkin


# ==============================================================================
# [2.2] Testes do Perfil Circadiano e Check-in (Issue #13)
# ==============================================================================
@pytest.mark.parametrize(
    "nome_fixture,indice_esperado",
    [
        ("matutino", 0.6),
        ("vespertino", 0.6),
        ("noturno", 0.6),
        ("agenda_cheia", 0.6),
        ("prazo_apertado", 0.6),
        ("alta_energia", 0.9),
        ("fadiga", 0.2),
    ],
)
def test_indice_capacidade_bate_com_todas_as_fixtures(nome_fixture: str, indice_esperado: float):
    ctx = ContextoEstudante.model_validate_json(
        (FIXTURES_CONTEXTO / f"{nome_fixture}.json").read_text(encoding="utf-8")
    )
    calculado = calcular_indice_capacidade(ctx.checkin)
    assert calculado == indice_esperado
    assert calculado == ctx.indice_capacidade


def test_mapeamento_escalas_checkin_e_classificacao():
    escalas = EscalasCheckIn(humor=4, estresse=2, sono=4, fadiga=3, horas_sono=7.0)
    ck = mapear_escalas_para_checkin(escalas)
    assert ck == CheckIn(energia=3, horas_sono=7.0, estresse=2)
    assert classificar_estado_capacidade(0.9) == "alta_energia"
    assert classificar_estado_capacidade(0.6) == "normal"
    assert classificar_estado_capacidade(0.2) == "fadiga"


def test_quebra_meia_noite_sono_e_picos_vales_nas_fixtures():
    dias = dias_da_semana(date(2026, 11, 30), num_dias=5)

    # 1. Matutino: sono 22:00-06:00 vira duas janelas por dia (22:00-23:59 e 00:00-06:00)
    ctx_mat = ContextoEstudante.model_validate_json(
        (FIXTURES_CONTEXTO / "matutino.json").read_text(encoding="utf-8")
    )
    sono_mat = expandir_janelas_sono(dias, time(22, 0), time(6, 0))
    assert sono_mat == ctx_mat.sono

    picos_mat, vales_mat = derivar_picos_e_vales("matutino", dias, livres=ctx_mat.livres, ocupados=ctx_mat.ocupados)
    assert picos_mat == ctx_mat.picos
    assert vales_mat == ctx_mat.vales

    ref_mat = expandir_janelas_refeicoes(dias, almoco=time(12, 0), jantar=time(19, 0))
    assert ref_mat == ctx_mat.refeicoes

    # 2. Noturno: sono 02:00-10:00 não cruza meia-noite -> 1 janela por dia
    ctx_not = ContextoEstudante.model_validate_json(
        (FIXTURES_CONTEXTO / "noturno.json").read_text(encoding="utf-8")
    )
    sono_not = expandir_janelas_sono(dias, time(2, 0), time(10, 0))
    assert sono_not == ctx_not.sono
    picos_not, vales_not = derivar_picos_e_vales("noturno", dias, livres=ctx_not.livres)
    assert picos_not == ctx_not.picos
    assert vales_not == ctx_not.vales

    # 3. Agenda cheia (CLT): pico matutino padrão (08-11h) ocupado -> realoca para 06:00-07:00 e 19:00-20:30
    ctx_clt = ContextoEstudante.model_validate_json(
        (FIXTURES_CONTEXTO / "agenda_cheia.json").read_text(encoding="utf-8")
    )
    picos_clt, vales_clt = derivar_picos_e_vales(
        "matutino", dias, livres=ctx_clt.livres, ocupados=ctx_clt.ocupados
    )
    assert picos_clt == ctx_clt.picos
    assert vales_clt == ctx_clt.vales


# ==============================================================================
# [2.3] Testes do Acervo de Materiais e Metadados (Issue #14)
# ==============================================================================
def test_metadados_do_research_vem_do_tema_e_dos_autores_da_ouro():
    meta = metadados_do_artigo({"tema": "pausas", "autores": "Nyak Mutia Ismail; Zaiyana Putri", "ano": 2022})
    assert meta == {"bloco_tematico": "foco_produtividade", "carga_recomendada": "ambas",
                    "tecnica_principal": "Pausas e blocos de foco", "autor_ano": "Ismail et al. (2022)"}
    assert metadados_do_artigo({"tema": "sono", "autores": "Louis Lafleur", "ano": 2020})["autor_ano"] == "Lafleur (2020)"
    sem_tema = metadados_do_artigo({})
    assert sem_tema["bloco_tematico"] == "geral" and sem_tema["autor_ano"] == ""


def test_inferencia_carga_cognitiva_e_criacao_material():
    assert inferir_carga_cognitiva("Cálculo I", "Limites e derivadas: lista 3", 4) == "alta"
    assert inferir_carga_cognitiva("Programação", "Exercícios de recursão em Python", 3) == "alta"
    assert inferir_carga_cognitiva("História", "Leitura: capítulo 5 (Era Vargas)", 2) == "baixa"
    assert inferir_carga_cognitiva("Inglês", "Flashcards de vocabulário (unidade 4)", 1) == "baixa"

    mat = criar_material(
        id="alg-01",
        disciplina="Algoritmos",
        titulo="Lista de grafos",
        horas_estimadas=3.5,
        dificuldade=4,
        prazo="2026-12-04",
    )
    assert mat.carga == "alta"
    assert mat.prazo == date(2026, 12, 4)


def test_buscar_evidencias_com_filtros_e_porteiro():
    def doc(texto, artigo, tema, chunk):
        meta = {"source": artigo, "chunk_id": chunk, "tema": tema, "autores": "Ana Souza; Bruno Lima", "ano": 2022}
        return Document(page_content=texto, metadata=meta)

    docs_fakes = [
        (doc("TÍTULO: Pomodoro em sala de aula", "artigo_400535161ee2", "pausas", 10), 0.35),
        (doc("Blocos de 25 minutos com pausas curtas mantêm a atenção dos estudantes.", "artigo_400535161ee2",
             "pausas", 11), 0.40),
        (doc("A prática distribuída (repetição espaçada) supera o estudo de última hora.", "artigo_79facf527fea",
             "repeticao_espacada", 3), 0.45),
    ]

    # Só conteúdo (sem cabeçalho) do bloco de foco e produtividade
    ev_foco = buscar_evidencias(
        "foco e pausas",
        k=3,
        bloco_tematico="foco_produtividade",
        apenas_conteudo=True,
        aplicar_porteiro=False,
        buscador=lambda q, k: docs_fakes,
    )
    assert len(ev_foco) == 1
    assert ev_foco[0].source == "artigo_400535161ee2"
    assert ev_foco[0].chunk_id == 11
    assert ev_foco[0].tecnica_principal == "Pausas e blocos de foco"
    assert ev_foco[0].autor_ano == "Souza et al. (2022)"

    # Bloco de retenção pega o artigo de repetição espaçada
    ev_ret = buscar_evidencias("revisão", k=3, bloco_tematico="retencao_neurociencia", aplicar_porteiro=False,
                               buscador=lambda q, k: docs_fakes)
    assert [e.source for e in ev_ret] == ["artigo_79facf527fea"]

def test_historico_migra_restricao_legada_e_preserva_sessoes(tmp_path):
    arquivo = tmp_path / "estudantes.db"
    repo = RepositorioEstudante(arquivo)
    repo.salvar_perfil(PerfilEstudante(estudante_id="aluno"))
    with sqlite3.connect(arquivo) as conn:
        conn.executescript("""
            DROP TABLE historico_estudo;
            CREATE TABLE historico_estudo (
                estudante_id TEXT NOT NULL, id TEXT NOT NULL, material_id TEXT NOT NULL, dia TEXT NOT NULL,
                minutos_estudados INTEGER NOT NULL CHECK (minutos_estudados > 0),
                tecnica TEXT NOT NULL DEFAULT '', concluido INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (estudante_id, id),
                FOREIGN KEY (estudante_id) REFERENCES estudantes(estudante_id) ON DELETE CASCADE
            );
            INSERT INTO historico_estudo VALUES ('aluno', 'antigo', 'm', '2026-11-30', 20, 'Leitura', 1);
        """)

    repo = RepositorioEstudante(arquivo)
    antigo, = repo.listar_historico_estudo("aluno")
    assert antigo.minutos_estudados == 20 and antigo.tecnica == "Leitura" and antigo.planejado_min is None
    sessao = RegistroHistoricoEstudo(
        id="novo", estudante_id="aluno", material_id="m", dia=date(2026, 12, 1), minutos_estudados=0,
        planejado_min=25, bloco_ocorrencia_id="bloco_abc", concluido=False,
    )
    assert repo.registrar_sessao_estudo(sessao) == sessao
    repo = RepositorioEstudante(arquivo)
    assert repo.listar_historico_estudo("aluno") == [sessao, antigo]
    with sqlite3.connect(arquivo) as conn, pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute("UPDATE historico_estudo SET minutos_estudados = -1 WHERE id = 'novo'")


def test_historico_preserva_planejado_min_em_atualizacoes(tmp_path):
    arquivo = tmp_path / "estudantes.db"
    repo = RepositorioEstudante(arquivo)
    sessao = RegistroHistoricoEstudo(
        id="sessao", estudante_id="aluno", material_id="m", dia=date(2026, 11, 30),
        minutos_estudados=0, planejado_min=25, bloco_ocorrencia_id="bloco_abc",
    )
    repo.registrar_sessao_estudo(sessao)
    with pytest.raises(ValueError, match="frozen"):
        sessao.planejado_min = 60
    atualizada = repo.registrar_sessao_estudo(sessao.model_copy(update={"planejado_min": 60, "minutos_estudados": 15}))
    assert atualizada == sessao.model_copy(update={"minutos_estudados": 15})
    assert repo.listar_historico_estudo("aluno") == [atualizada]
    with sqlite3.connect(arquivo) as conn, pytest.raises(sqlite3.IntegrityError, match="imutavel"):
        conn.execute("UPDATE historico_estudo SET planejado_min = NULL")


def test_acervo_porteiro_somente_por_opcao(monkeypatch):
    from app.modules.rag import repository

    monkeypatch.setattr(repository, "barrada", lambda dist: dist > 1.0)
    docs = [(Document(page_content="evidência", metadata={"source": "artigo_05"}), 1.2)]
    buscador = lambda *_: docs
    assert len(buscar_evidencias("consulta", buscador=buscador)) == 1
    assert buscar_evidencias("consulta", buscador=buscador, aplicar_porteiro=True) == []
