"""Contrato do repositório do estudante: a mesma bateria roda na implementação em memória e no Postgres.

A versão em memória substitui o banco nos testes de rota e nas métricas, então precisa se comportar igual:
ordem das listas, upsert, criação implícita do perfil, cifra da credencial e exclusão LGPD.
O Postgres só roda com `RAG_TEST_DATABASE_URL` (CI e `make db && make migrate`).
"""

from __future__ import annotations

import os
import time as time_mod
import uuid
from datetime import date, time

import pytest

from app.core import cifra
from app.core.config import settings
from app.modules.agentes.contratos import BlocoEstudo, CheckIn, ContextoEstudante, Material, PropostaGrade
from app.modules.estudante.modelos import (
    GOOGLE_CALENDAR_SCOPE_READONLY,
    CompromissoFixo,
    CredencialAgenda,
    HorarioSono,
    MetaEstudo,
    PerfilEstudante,
    RegistroCheckIn,
    RegistroHistoricoEstudo,
)
from app.modules.estudante.repositorio_memoria import RepositorioEstudanteMemoria
from app.modules.estudante.repositorio_pg import RepositorioEstudantePg

URL_PG = os.environ.get("RAG_TEST_DATABASE_URL", "")


@pytest.fixture(params=["memoria", "postgres"])
def repo(request, monkeypatch):
    monkeypatch.setattr(settings, "credenciais_chave", "chave-contrato")
    if request.param == "memoria":
        return RepositorioEstudanteMemoria()
    if not URL_PG:
        pytest.skip("requer Postgres com as migrações aplicadas (RAG_TEST_DATABASE_URL)")
    return RepositorioEstudantePg(URL_PG)


@pytest.fixture
def est(repo):
    estudante_id = f"contrato-{uuid.uuid4().hex[:10]}"
    yield estudante_id
    repo.excluir_estudante(estudante_id)


def _material(mid: str, prazo: date | None = None) -> Material:
    return Material(id=mid, disciplina="Cálculo", titulo=f"Tópico {mid}", carga="alta",
                    horas_estimadas=2.5, dificuldade=3, prazo=prazo)


def _checkin(est: str, dia: date, energia: int) -> RegistroCheckIn:
    return RegistroCheckIn(estudante_id=est, data_referencia=dia, indice_capacidade=0.5,
                           checkin=CheckIn(energia=energia, horas_sono=7.0, estresse=2))


def test_perfil_guarda_horarios_em_minutos_e_faz_upsert(repo, est):
    assert repo.obter_perfil(est) is None
    repo.salvar_perfil(PerfilEstudante(estudante_id=est, nome="Ana", sono=HorarioSono(inicio=time(22, 30, 45))))
    assert repo.obter_perfil(est).sono.inicio == time(22, 30)
    repo.salvar_perfil(PerfilEstudante(estudante_id=est, nome="Ana Maria", cronotipo="vespertino"))
    perfil = repo.obter_perfil(est)
    assert (perfil.nome, perfil.cronotipo) == ("Ana Maria", "vespertino")


def test_materiais_mantem_ordem_substituem_e_criam_o_perfil(repo, est):
    repo.salvar_materiais(est, [_material("b"), _material("a", date(2026, 12, 20))])
    assert repo.obter_perfil(est) is not None
    assert [m.id for m in repo.listar_materiais(est)] == ["b", "a"]
    assert repo.listar_materiais(est)[1].prazo == date(2026, 12, 20)
    repo.salvar_materiais(est, [_material("c")])
    assert [m.id for m in repo.listar_materiais(est)] == ["c"]
    repo.salvar_materiais(est, [_material("d")], substituir=False)
    assert {m.id for m in repo.listar_materiais(est)} == {"c", "d"}
    assert repo.remover_material(est, "c") is True and repo.remover_material(est, "c") is False


def test_compromisso_atualizado_mantem_a_posicao(repo, est):
    for cid in ("z", "y"):
        repo.salvar_compromisso(CompromissoFixo(id=cid, estudante_id=est, titulo=cid, dias_semana=[0, 2],
                                                inicio=time(8), fim=time(9)))
    repo.salvar_compromisso(CompromissoFixo(id="z", estudante_id=est, titulo="z2", dias_semana=[4],
                                            inicio=time(10), fim=time(11)))
    assert [c.id for c in repo.listar_compromissos(est)] == ["z", "y"]
    assert repo.obter_compromisso(est, "z").titulo == "z2"
    assert repo.remover_compromisso(est, "y") is True and repo.obter_compromisso(est, "y") is None


def test_metas_ordenam_por_prioridade_e_id(repo, est):
    for mid, prio in (("b", 2), ("a", 5), ("c", 5)):
        repo.salvar_meta(MetaEstudo(id=mid, estudante_id=est, titulo=mid, horas_semanais_meta=3, prioridade=prio))
    assert [m.id for m in repo.listar_metas(est)] == ["a", "c", "b"]
    assert repo.remover_meta("outro-estudante", "a") is False
    assert repo.remover_meta(est, "a") is True and repo.remover_meta(est, "a") is False
    assert [m.id for m in repo.listar_metas(est)] == ["c", "b"]


def test_checkins_do_mais_recente_e_com_limite(repo, est):
    repo.registrar_checkin(_checkin(est, date(2026, 12, 1), 3))
    repo.registrar_checkin(_checkin(est, date(2026, 12, 3), 4))
    repo.registrar_checkin(_checkin(est, date(2026, 12, 3), 5))
    assert repo.obter_ultimo_checkin(est).checkin.energia == 5
    assert [c.checkin.energia for c in repo.listar_checkins(est, limite=2)] == [5, 4]


def test_historico_ordena_por_dia_desc(repo, est):
    for sid, dia in (("s2", date(2026, 12, 1)), ("s1", date(2026, 12, 5)), ("s3", date(2026, 12, 5))):
        repo.registrar_sessao_estudo(RegistroHistoricoEstudo(id=sid, estudante_id=est, material_id="m", dia=dia,
                                                             minutos_estudados=25))
    assert [s.id for s in repo.listar_historico_estudo(est)] == ["s1", "s3", "s2"]


def test_contexto_snapshot_sincroniza_materiais_e_checkin(repo, est):
    semana = date(2026, 12, 7)
    contexto = ContextoEstudante(estudante_id=est, semana_inicio=semana, cronotipo="vespertino",
                                 checkin=CheckIn(energia=4, horas_sono=7, estresse=2), indice_capacidade=0.7, livres=[],
                                 materiais=[_material("m1")])
    repo.salvar_contexto(contexto)
    assert repo.obter_contexto(est, semana) == contexto
    assert repo.obter_perfil(est).cronotipo == "vespertino"
    assert [m.id for m in repo.listar_materiais(est)] == ["m1"]
    assert repo.obter_ultimo_checkin(est).data_referencia == semana


def test_credencial_cifrada_e_chave_trocada_vira_desconectada(repo, est, monkeypatch):
    repo.salvar_credencial_agenda(CredencialAgenda(estudante_id=est, access_token="ya29.t", refresh_token="1//r",
                                                   escopo=GOOGLE_CALENDAR_SCOPE_READONLY))
    assert repo.obter_perfil(est).agenda_conectada is True
    assert repo.obter_credencial_agenda(est).refresh_token == "1//r"
    monkeypatch.setattr(settings, "credenciais_chave", "outra-chave")
    assert repo.obter_credencial_agenda(est) is None
    assert cifra.chave_configurada()
    assert repo.remover_credencial_agenda(est) is True and repo.remover_credencial_agenda(est) is False


def test_planos_confirmados_por_semana_e_mais_recente(repo, est):
    def proposta(semana: date) -> PropostaGrade:
        bloco = BlocoEstudo(id="b1", dia=semana, inicio=time(9), fim=time(10), disciplina="Cálculo", material_id="m1",
                           carga="alta", tecnica="pomodoro", foco_min=50, pausa_min=10)
        return PropostaGrade(estudante_id=est, semana_inicio=semana, blocos=[bloco])

    repo.salvar_plano_confirmado(proposta(date(2026, 12, 7)))
    time_mod.sleep(0.02)  # o relógio do Windows tem resolução de ~15 ms; os dois confirmado_em precisam diferir
    repo.salvar_plano_confirmado(proposta(date(2026, 11, 30)))
    assert repo.obter_plano_confirmado(est).semana_inicio == date(2026, 11, 30)  # o confirmado por último
    assert repo.obter_plano_confirmado(est, date(2026, 12, 7)).semana_inicio == date(2026, 12, 7)
    assert [p.semana_inicio for p in repo.listar_planos_confirmados(est)] == [date(2026, 12, 7), date(2026, 11, 30)]


def test_exclusao_apaga_tudo_e_conta_as_linhas(repo, est):
    repo.salvar_materiais(est, [_material("m1"), _material("m2")])
    repo.registrar_checkin(_checkin(est, date(2026, 12, 1), 3))
    repo.salvar_credencial_agenda(CredencialAgenda(estudante_id=est, access_token="ya29.t",
                                                   escopo=GOOGLE_CALENDAR_SCOPE_READONLY))
    assert repo.contar_dados_do_estudante(est) == 5  # 2 materiais + 1 check-in + 1 credencial + 1 perfil
    assert repo.excluir_estudante(est) == 5
    assert repo.contar_dados_do_estudante(est) == 0 and repo.obter_perfil(est) is None


def test_eventos_de_produto_filtram_por_nome_e_saem_na_exclusao(repo, est):
    repo.registrar_evento(est, "checkin_exibido", {"origem": "web"})
    repo.registrar_evento(est, "upload_processado", {"segundos": 1.25})
    repo.registrar_evento(est, "checkin_exibido")
    assert [e["nome"] for e in repo.listar_eventos(est)] == ["checkin_exibido", "upload_processado", "checkin_exibido"]
    uploads = repo.listar_eventos(est, "upload_processado")
    assert len(uploads) == 1 and uploads[0]["dados"] == {"segundos": 1.25} and uploads[0]["criado_em"]
    assert repo.listar_eventos("outro-estudante") == []
    assert repo.excluir_estudante(est) == 3  # só os eventos: o perfil não é criado por um evento
    assert repo.listar_eventos(est) == []
