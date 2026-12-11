"""Sonda offline da fronteira entre ServicoJornada e os controladores."""
from copy import copy
from datetime import date
from itertools import count

from app.modules.jornada import schemas as s
from app.modules.jornada.repositorio import RepositorioJornadaSQLite
from app.modules.jornada.service import FalhaJornada, ServicoJornada

from .bancada import Bancada
from .cenarios import Cenario
from .arquiteturas import offline


class MotorJornada:
    """Adapta o contexto real da jornada às portas e ao controlador escolhidos."""

    def __init__(self, controlador):
        self.controlador = copy(controlador)
        self.execucoes = []

    def planejar_contexto(self, ctx, restricoes, *, rota="planejar"):
        caso = Cenario(id="jornada", rota=rota)
        self.controlador.fabrica_bancada = lambda c: Bancada(c, contexto=ctx, restricoes=restricoes)
        experimento = self.controlador.executar(caso)
        if experimento.erro:
            raise RuntimeError(experimento.erro)
        assert not {"research", "guardrails"}.intersection(experimento.chamadas_skills)
        resultado = experimento.resultado
        self.execucoes.append((ctx, restricoes, rota, resultado, experimento.traco_controle, experimento.decisoes))
        return resultado


def _verificar(previa, execucao):
    ctx, restricoes, rota, resultado, traco, decisoes = execucao
    assert resultado.proposta is not None and resultado.validacao is not None
    assert resultado.contexto == ctx
    assert restricoes.duracao_bloco_min == 45 and restricoes.teto_semanal_min == 120
    assert {m.id for m in ctx.materiais} == {"materia_1"}
    assert resultado.diretiva.rota == rota
    assert previa.validacao.status == resultado.validacao.status == "APROVADO"
    assert previa.proposta.estudante_id == ctx.estudante_id
    assert len(previa.proposta.blocos) == len(resultado.proposta.blocos) > 0
    assert sum(b.foco_min + b.pausa_min for b in previa.proposta.blocos) <= restricoes.teto_semanal_min
    materiais = {m.id for m in ctx.materiais}
    for saida, original in zip(previa.proposta.blocos, resultado.proposta.blocos, strict=True):
        assert saida.model_dump(exclude={"bloco_ocorrencia_id", "alinhamento", "motivo_escolha"}) == original.model_dump(exclude={"bloco_ocorrencia_id", "alinhamento", "motivo_escolha"})
        assert saida.material_id in materiais and saida.bloco_ocorrencia_id
        assert saida.foco_min + saida.pausa_min == restricoes.duracao_bloco_min
        assert any(j.dia == saida.dia and j.inicio <= saida.inicio and saida.fim <= j.fim for j in ctx.livres)
    return {"rota": rota, "rota_aplicada": resultado.diretiva.rota,
            "status": previa.validacao.status, "blocos": len(previa.proposta.blocos),
            "duracao_bloco_min": restricoes.duracao_bloco_min,
            "teto_semanal_min": restricoes.teto_semanal_min,
            "materiais": sorted(materiais), "passos": len(traco), "decisoes": decisoes}


def executar_jornada():
    """Executa os cinco controladores em jornadas independentes e retorna dados JSON."""
    resultados = {}
    for controlador in offline():
        repo = RepositorioJornadaSQLite(":memory:")
        try:
            ids = count(1)
            motor = MotorJornada(controlador)
            servico = ServicoJornada(repositorio=repo, criar_motor=lambda: motor,
                                     gerar_id=lambda: f"id_{next(ids)}", agenda_leitura=lambda _: None,
                                     repo_vetorial=object(), armazenamento=object())
            conta = servico.cadastrar(s.CadastroIn(nome="Estudante", email="teste@example.org", senha="senha1234",
                                                   consentimento_lgpd=s.ConsentimentoLGPDIn(versao_termo="1", aceito=True)))
            estudante = servico.carregar(conta.estudante_id)
            servico.criar_material(estudante, s.MaterialCriacaoIn(id="materia_1", disciplina="Matemática",
                                  titulo="Álgebra", carga="baixa", horas_estimadas=4.0, dificuldade=3))
            servico.persistir(estudante)
            estudante = servico.carregar(conta.estudante_id)
            entrada = s.CriarPreviaIn(semana_inicio=date(2026, 1, 5), duracao_bloco_min=45, meta_horas_semana=2.0,
                                     excecoes_semana=[s.JanelaHTTP(dia=date(2026, 1, 5), inicio="06:00", fim="12:00")])
            inicial = servico.criar_previa(estudante, entrada)
            primeiro = _verificar(inicial, motor.execucoes[-1])
            assert any(j.dia == date(2026, 1, 5) and str(j.inicio) == "06:00:00"
                       and str(j.fim) == "12:00:00" for j in motor.execucoes[-1][0].ocupados)
            recalculada = servico.recalcular(estudante, inicial.previa_id)
            segundo = _verificar(recalculada, motor.execucoes[-1])
            assert recalculada.proposta.iteracao > inicial.proposta.iteracao
            try:
                servico.recalcular(estudante, "inexistente")
            except FalhaJornada as exc:
                assert (exc.status, exc.codigo) == (404, "NAO_ENCONTRADO")
            else:
                raise AssertionError("recalcular uma prévia inexistente deveria falhar")
            confirmacao = servico.confirmar(estudante, recalculada.previa_id, s.ConfirmarPlanoIn(
                client_request_id="confirmacao", revisao_entrada=recalculada.revisao_entrada,
                digest_agenda=recalculada.digest_agenda, aprovacao_humana_explicita=True))
            salvo = servico.carregar(conta.estudante_id)
            plano = salvo.planos[entrada.semana_inicio]
            assert plano.plano_id == confirmacao.plano_id
            assert {b.bloco_ocorrencia_id for b in plano.proposta.blocos} == {b.bloco_ocorrencia_id for b in recalculada.proposta.blocos}
            resultados[controlador.nome] = {"inicial": primeiro, "recalculada": segundo,
                                            "confirmado": True, "previa_inexistente": "NAO_ENCONTRADO"}
        finally:
            repo._memoria.close()
    return resultados
