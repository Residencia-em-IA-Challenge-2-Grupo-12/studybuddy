"""Implementação em memória do contrato da jornada, com dependências locais."""

import hashlib
import hmac
import json
import math
import re
import secrets
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo

from anyio import Lock

from app.modules.agentes import guardrails, validation
from app.modules.agentes.analysis import alocacao, janelas, prioridade
from app.modules.agentes.contratos import (
    CheckIn, ContextoEstudante, DocumentoEnviado, Evidencia, Janela,
    Material, MaterialExtraido, MensagemFinal, PropostaGrade, Veredito,
)
from app.modules.agentes.research import circadiano
from app.modules.guardrails import clinico, injection
from app.modules.multimodal.estimativa import estimar_topico
from app.modules.multimodal.guardrails_arquivo import ArquivoBloqueadoError, avaliar_pedido_acompanhamento, validar_arquivo
from app.modules.multimodal.leitor_pdf import ler_pdf
from app.modules.rag.indice import DEFAULT_DATA_DIR

from . import schemas as s


class FalhaJornada(Exception):
    def __init__(self, status: int, codigo: str, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo


INTERVALO_COMPLETO = (date.min, date.max)
CARTAO = s.FonteDetalheOut(
    fonte_id="card_recuperacao_ativa", tipo="card", titulo="Recuperação ativa",
    trecho="Feche o material, responda uma pergunta de memória e confira a resposta na fonte.",
    limites=["Use para praticar conteúdo já estudado.", "Confira os erros antes de repetir."],
    evitar_uso_indevido="Evite usar a técnica como substituta de uma primeira leitura.",
    fronteira_nao_medica="A técnica serve para organizar o estudo.",
)


def _digest(*valores: object) -> str:
    serializado = json.dumps(valores, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
    return hashlib.sha256(serializado.encode()).hexdigest()


def _senha(senha: str, sal: bytes) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=sal, n=2**14, r=8, p=1)


T = TypeVar("T")
K = TypeVar("K")


def localizar(itens: Mapping[K, T], chave: K, mensagem: str) -> T:
    try:
        return itens[chave]
    except KeyError:
        raise FalhaJornada(404, "NAO_ENCONTRADO", mensagem) from None


@dataclass
class Previa:
    entrada: s.CriarPreviaIn
    saida: s.PreviaPlanoOut
    etags: dict[str, str | None]


@dataclass
class Estudante:
    id: str
    nome: str
    email: str
    sal: bytes
    senha_hash: bytes
    lgpd: s.ConsentimentoLGPDIn
    perfil: s.PerfilIn | None = None
    consentimentos: list[s.ConsentimentoLLMOut] = field(default_factory=list)
    compromissos: s.CompromissosOut = field(default_factory=lambda: s.CompromissosOut(
        compromissos=[], sem_compromissos_fixos=False,
    ))
    materiais: dict[str, s.MaterialOut] = field(default_factory=dict)
    extracoes: dict[str, s.ExtracaoOut] = field(default_factory=dict)
    extracoes_confirmadas: dict[str, tuple[s.ConfirmarExtracaoIn, s.ExtracaoConfirmadaOut]] = field(default_factory=dict)
    fontes_materiais: dict[str, tuple[str, s.FonteDetalheOut]] = field(default_factory=dict)
    janelas_extraidas: dict[tuple, s.JanelaExtraida] = field(default_factory=dict)
    diarios: dict[date, s.CheckinDiarioOut] = field(default_factory=dict)
    sessoes: dict[str, s.CheckinSessaoOut] = field(default_factory=dict)
    ocorrencias: dict[str, s.BlocoPlano] = field(default_factory=dict)
    previas: dict[str, Previa] = field(default_factory=dict)
    planos: dict[date, s.PlanoConfirmadoOut] = field(default_factory=dict)
    historico_planos: list[s.PlanoConfirmadoOut] = field(default_factory=list)
    confirmacoes: dict[str, tuple[str, s.ConfirmarPlanoIn, s.ConfirmarPlanoOut]] = field(default_factory=dict)
    turnos: dict[str, tuple[s.TurnoIn, s.TurnoOut]] = field(default_factory=dict)
    conversas: set[str] = field(default_factory=set)
    provedor_agenda: s.ProvedorAgenda = "nenhum"
    ocupados_agenda: list[s.JanelaHTTP] = field(default_factory=list)
    eventos: dict[str, str] = field(default_factory=dict)
    revisao: int = 0

    @property
    def consentimento_llm(self) -> bool:
        return bool(self.consentimentos and self.consentimentos[-1].consentido)

    def registrar_entrada(self):
        self.revisao += 1


class ServicoJornada:
    def __init__(
        self,
        *,
        gerar_id: Callable[[], str] = lambda: secrets.token_hex(24),
        agora: Callable[[], datetime] = lambda: datetime.now(UTC),
        pasta_artigos: Path = DEFAULT_DATA_DIR,
    ):
        self.gerar_id = gerar_id
        self.agora = agora
        self.pasta_artigos = pasta_artigos
        self.lock = Lock()
        self.estudantes: dict[str, Estudante] = {}
        self.emails: dict[str, str] = {}
        self.sessoes: dict[str, str] = {}

    def cadastrar(self, entrada: s.CadastroIn) -> s.CadastroOut:
        email = entrada.email.casefold()
        if email in self.emails:
            raise FalhaJornada(409, "EMAIL_JA_CADASTRADO", "Já existe uma conta para este e-mail.")
        estudante_id = self.gerar_id()
        sal = secrets.token_bytes(16)
        self.estudantes[estudante_id] = Estudante(
            estudante_id, entrada.nome, email, sal, _senha(entrada.senha, sal), entrada.consentimento_lgpd,
        )
        self.emails[email] = estudante_id
        return s.CadastroOut(estudante_id=estudante_id)

    def login(self, entrada: s.LoginIn) -> s.SessaoOut:
        estudante_id = self.emails.get(entrada.email.casefold())
        estudante = self.estudantes.get(estudante_id)
        senha_hash = _senha(entrada.senha, estudante.sal if estudante else bytes(16))
        if estudante is None or not hmac.compare_digest(senha_hash, estudante.senha_hash):
            raise FalhaJornada(401, "CREDENCIAIS_INVALIDAS", "E-mail ou senha inválidos.")
        token = self.gerar_id()
        self.sessoes[_digest(token)] = estudante.id
        return s.SessaoOut(token=token, estudante_id=estudante.id)

    def autenticar(self, token: str) -> Estudante:
        estudante_id = self.sessoes.get(_digest(token))
        if estudante_id is None:
            raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.")
        return self.estudantes[estudante_id]

    def encerrar_sessao(self, token: str):
        self.sessoes.pop(_digest(token), None)

    def apagar(self, estudante: Estudante):
        for sessao, titular in list(self.sessoes.items()):
            if titular == estudante.id:
                del self.sessoes[sessao]
        del self.emails[estudante.email]
        del self.estudantes[estudante.id]

    def prontidao(self, estudante: Estudante) -> s.PerfilProntidaoOut:
        perfil = estudante.perfil
        fuso = perfil.fuso_horario if perfil else "America/Sao_Paulo"
        hoje = self.agora().astimezone(ZoneInfo(fuso)).date()
        pendencias = [
            s.PendenciaProntidao(codigo=codigo, mensagem=mensagem, escopo=escopo, destino=destino)
            for falta, codigo, mensagem, escopo, destino in (
                (perfil is None, "PERFIL", "Complete seu perfil.", "conta", "rota"),
                (not estudante.consentimentos, "CONSENTIMENTO_LLM", "Escolha sua preferência de consentimento.", "conta", "rota"),
                (not estudante.compromissos.compromissos and not estudante.compromissos.sem_compromissos_fixos,
                 "COMPROMISSOS", "Revise os compromissos fixos.", "semana", "rota"),
                (not estudante.materiais, "MATERIAIS", "Adicione materiais de estudo.", "semana", "rota"),
                (hoje not in estudante.diarios, "CHECKIN_DIARIO", "Registre o check-in de hoje.", "dia", "cartao"),
            )
            if falta
        ]
        return s.PerfilProntidaoOut(
            estudante_id=estudante.id, nome=estudante.nome, email=estudante.email, perfil=perfil,
            cronotipo=perfil.cronotipo if perfil else None, sono=perfil.sono if perfil else None,
            refeicoes=perfil.refeicoes if perfil else None, pendencias=pendencias,
            consentimento_llm=estudante.consentimento_llm,
            agenda_conectada=estudante.provedor_agenda != "nenhum", provedor_agenda=estudante.provedor_agenda,
        )

    def consentir(self, estudante: Estudante, entrada: s.ConsentimentoLLMIn) -> s.ConsentimentoLLMOut:
        registro = s.ConsentimentoLLMOut(**entrada.model_dump(), registrado_em=self.agora())
        estudante.consentimentos.append(registro)
        return registro

    def exportar(self, estudante: Estudante) -> s.ExportacaoDadosOut:
        return s.ExportacaoDadosOut(
            perfil=self.prontidao(estudante), consentimento_lgpd=estudante.lgpd,
            consentimentos_llm=estudante.consentimentos, compromissos=estudante.compromissos,
            materiais=list(estudante.materiais.values()), extracoes=list(estudante.extracoes.values()),
            janelas_extraidas=list(estudante.janelas_extraidas.values()),
            fontes_materiais=[fonte for _, fonte in estudante.fontes_materiais.values()],
            checkins=self.checkins(estudante, *INTERVALO_COMPLETO),
            entradas_previas=[previa.entrada for previa in estudante.previas.values()],
            previas=[previa.saida for previa in estudante.previas.values()],
            planos=estudante.historico_planos,
            entradas_turnos=[entrada for entrada, _ in estudante.turnos.values()],
            turnos=[turno for _, turno in estudante.turnos.values()],
        )

    def criar_material(self, estudante: Estudante, entrada: s.MaterialCriacaoIn) -> s.MaterialOut:
        material_id = entrada.id or self.gerar_id()
        if material_id in estudante.materiais:
            raise FalhaJornada(409, "MATERIAL_JA_CADASTRADO", "Já existe um material com este identificador.")
        return self.salvar_material(estudante, material_id, entrada)

    @staticmethod
    def salvar_material(estudante: Estudante, material_id: str, entrada: s.MaterialIn) -> s.MaterialOut:
        material = s.MaterialOut(id=material_id, **entrada.model_dump(exclude={"id"}))
        if material != estudante.materiais.get(material_id):
            estudante.materiais[material_id] = material
            estudante.registrar_entrada()
        return material

    @staticmethod
    def remover_material(estudante: Estudante, material_id: str):
        localizar(estudante.materiais, material_id, "Material não encontrado.")
        del estudante.materiais[material_id]
        for fonte_id, (titular, _) in list(estudante.fontes_materiais.items()):
            if titular == material_id:
                del estudante.fontes_materiais[fonte_id]
        estudante.registrar_entrada()

    def extrair(self, estudante: Estudante, nome: str, dados: bytes, pedido: str | None) -> s.ExtracaoOut:
        veredito = avaliar_pedido_acompanhamento(pedido)
        if not veredito.permitido:
            raise FalhaJornada(403, veredito.categoria, veredito.resposta_bloqueio or "Pedido recusado.")
        try:
            inspecao = validar_arquivo(dados, permitir_texto=True)
            if inspecao.tipo == "pdf":
                paginas, _ = ler_pdf(dados)
                textos = [(p.numero, p.texto) for p in paginas if not p.precisa_visao]
            elif inspecao.tipo == "texto":
                textos = [(1, dados.decode("utf-8-sig"))]
            elif inspecao.tipo == "imagem":
                textos = []
            else:
                raise FalhaJornada(422, "ARQUIVO_INVALIDO", "Envie um PDF, uma imagem ou um arquivo de texto.")
        except ArquivoBloqueadoError as exc:
            raise FalhaJornada(422, "ARQUIVO_INVALIDO", str(exc)) from exc

        candidatos = []
        extracao_id = self.gerar_id()
        for pagina, texto in textos:
            disciplina = re.search(r"^[ \t]*disciplina:[ \t]*(\S[^\n\r]{0,299})$", texto, re.I | re.M)
            titulo = re.search(r"^[ \t]*t[ií]tulo:[ \t]*(\S[^\n\r]{0,299})$", texto, re.I | re.M)
            if not (disciplina and titulo):
                continue
            # Os campos de carga e esforço são estimativas revisáveis.
            nome_disciplina, nome_topico = disciplina[1].strip(), titulo[1].strip()
            estimativa = estimar_topico(nome_disciplina, nome_topico)
            candidatos.append(MaterialExtraido(
                id=f"mat_{_digest(extracao_id, pagina)[:32]}", disciplina=nome_disciplina, titulo=nome_topico,
                carga=estimativa.carga, horas_estimadas=estimativa.horas_estimadas, dificuldade=estimativa.dificuldade,
                evidencias={
                    "disciplina": Evidencia(pagina=pagina, trecho=disciplina[0].strip()),
                    "titulo": Evidencia(pagina=pagina, trecho=titulo[0].strip()),
                },
                confianca=0.6,
            ))

        avisos = (
            ["Revise as estimativas de carga, horas e dificuldade."]
            if candidatos else ["Nenhum candidato textual com disciplina e título foi encontrado."]
        )
        extracao = s.ExtracaoOut(
            extracao_id=extracao_id,
            documento=DocumentoEnviado(
                id=extracao_id, estudante_id=estudante.id, tipo=inspecao.tipo, nome_arquivo=nome,
                paginas=len(paginas) if inspecao.tipo == "pdf" else None, hash=hashlib.sha256(dados).hexdigest(),
            ),
            materiais=candidatos, janelas=[], avisos=avisos,
        )
        estudante.extracoes[extracao_id] = extracao
        return extracao

    def confirmar_extracao(self, estudante: Estudante, entrada: s.ConfirmarExtracaoIn) -> s.ExtracaoConfirmadaOut:
        extracao: s.ExtracaoOut = localizar(estudante.extracoes, entrada.extracao_id, "Extração não encontrada.")
        anterior = estudante.extracoes_confirmadas.get(entrada.extracao_id)
        if anterior:
            if anterior[0] == entrada:
                return anterior[1]
            raise FalhaJornada(409, "EXTRACAO_JA_CONFIRMADA", "A extração já foi confirmada.")

        candidatos = {m.id: m for m in extracao.materiais}
        ids = {m.id for m in entrada.materiais}
        indices = {j.indice for j in entrada.janelas}
        if (not ids <= candidatos.keys() or len(ids) != len(entrada.materiais)
                or any(i >= len(extracao.janelas) for i in indices) or len(indices) != len(entrada.janelas)):
            raise FalhaJornada(422, "CANDIDATO_INVALIDO", "Revise apenas candidatos da extração selecionada.")
        if ids & estudante.materiais.keys():
            raise FalhaJornada(409, "MATERIAL_JA_CADASTRADO", "Um candidato já existe no acervo.")

        revisadas = [
            s.JanelaExtraida(
                **j.model_dump(exclude={"indice"}),
                evidencia=extracao.janelas[j.indice].evidencia,
                confianca=extracao.janelas[j.indice].confianca,
            )
            for j in entrada.janelas
        ]
        for material in entrada.materiais:
            self.salvar_material(estudante, material.id, material)
            por_pagina: dict[int, list[str]] = {}
            for evidencia in candidatos[material.id].evidencias.values():
                if evidencia.pagina is not None:
                    por_pagina.setdefault(evidencia.pagina, []).append(evidencia.trecho)
            for pagina, trechos in por_pagina.items():
                fonte_id = f"material_pagina_{_digest(material.id, pagina)[:32]}"
                estudante.fontes_materiais[fonte_id] = (material.id, s.FonteDetalheOut(
                    fonte_id=fonte_id, tipo="material_pagina", titulo=material.titulo, pagina=pagina,
                    trecho="\n".join(trechos), limites=["Trechos citados na revisão da extração."],
                ))
        for janela in revisadas:
            j = janela.janela
            estudante.janelas_extraidas[(j.dia, j.inicio, j.fim, janela.tipo, janela.descricao)] = janela
        if revisadas:
            estudante.registrar_entrada()
        resultado = s.ExtracaoConfirmadaOut(materiais=entrada.materiais, janelas=revisadas)
        estudante.extracoes_confirmadas[entrada.extracao_id] = entrada, resultado
        return resultado

    @staticmethod
    def checkins(estudante: Estudante, de: date, ate: date) -> s.CheckinsOut:
        validar_intervalo(de, ate)
        return s.CheckinsOut(
            diarios=[diario for dia, diario in sorted(estudante.diarios.items()) if de <= dia <= ate],
            sessoes=sorted(
                (sessao for sessao in estudante.sessoes.values() if de <= sessao.data <= ate),
                key=lambda sessao: (sessao.data, sessao.bloco_ocorrencia_id),
            ),
        )

    @staticmethod
    def checkin_diario(estudante: Estudante, dia: date, entrada: s.CheckinDiarioIn) -> s.CheckinDiarioOut:
        energia = entrada.energia
        if energia is None and entrada.fadiga is not None:
            energia = 6 - entrada.fadiga
        ativo = not entrada.pulado
        registro = s.CheckinDiarioOut(
            **entrada.model_dump(exclude={"energia"}), energia=energia, data=dia,
            checkin_id=f"dia_{_digest(estudante.id, dia)[:32]}",
            sinais=s.SinaisCheckin(
                energia_baixa=ativo and energia in (1, 2),
                estresse_alto=ativo and entrada.estresse in (4, 5),
                sono_insuficiente=ativo and entrada.horas_sono is not None and entrada.horas_sono < 6,
                humor_baixo=ativo and entrada.humor in (1, 2),
                qualidade_sono_baixa=ativo and entrada.qualidade_sono in (1, 2),
                fadiga_alta=ativo and entrada.fadiga in (4, 5),
            ),
        )
        if estudante.diarios.get(dia) != registro:
            estudante.diarios[dia] = registro
            estudante.registrar_entrada()
        return registro

    @staticmethod
    def checkin_sessao(estudante: Estudante, bloco_id: str, entrada: s.CheckinSessaoIn) -> s.CheckinSessaoOut:
        bloco: s.BlocoPlano = localizar(estudante.ocorrencias, bloco_id, "Sessão planejada não encontrada.")
        registro = s.CheckinSessaoOut(
            **entrada.model_dump(), bloco_ocorrencia_id=bloco_id, data=bloco.dia, planejado_min=bloco.foco_min,
        )
        estudante.sessoes[bloco_id] = registro
        return registro

    @staticmethod
    def ocupados(estudante: Estudante) -> list[s.JanelaHTTP]:
        extraidos = [
            s.JanelaHTTP(**j.janela.model_dump()) for j in estudante.janelas_extraidas.values() if j.tipo == "ocupado"
        ]
        return sorted(
            [*estudante.compromissos.compromissos, *estudante.ocupados_agenda, *extraidos],
            key=lambda j: (j.dia, j.inicio, j.fim),
        )

    def calendario(self, estudante: Estudante, de: date, ate: date) -> s.CalendarioIntervaloOut:
        validar_intervalo(de, ate)
        prazos = [
            s.PrazoCalendario(data=m.prazo, titulo=m.titulo, material_id=m.id)
            for m in estudante.materiais.values() if m.prazo is not None and de <= m.prazo <= ate
        ] + [
            s.PrazoCalendario(data=j.janela.dia, titulo=j.descricao)
            for j in estudante.janelas_extraidas.values() if j.tipo == "prazo" and de <= j.janela.dia <= ate
        ]
        return s.CalendarioIntervaloOut(
            fuso_horario=estudante.perfil.fuso_horario if estudante.perfil else "America/Sao_Paulo",
            ocupados=[j for j in self.ocupados(estudante) if de <= j.dia <= ate],
            prazos=sorted(prazos, key=lambda p: (p.data, p.titulo)),
            blocos_confirmados=sorted(
                (b for plano in estudante.planos.values() for b in plano.proposta.blocos if de <= b.dia <= ate),
                key=lambda b: (b.dia, b.inicio, b.bloco_ocorrencia_id),
            ),
        )

    def digest_agenda(self, estudante: Estudante, semana: date) -> str:
        return _digest(
            semana, estudante.provedor_agenda, estudante.eventos,
            [j.model_dump(mode="json") for j in self.ocupados(estudante) if 0 <= (j.dia - semana).days < 7],
        )

    def criar_previa(self, estudante: Estudante, entrada: s.CriarPreviaIn, *, iteracao: int = 0) -> s.PreviaPlanoOut:
        semana = entrada.semana_inicio
        if entrada.plano_base_id is not None:
            base = estudante.planos.get(semana)
            if base is None or base.plano_id != entrada.plano_base_id:
                raise FalhaJornada(404, "NAO_ENCONTRADO", "Plano-base não encontrado nesta semana.")
            if base.versao_plano != entrada.revisao_base:
                raise conflito_agenda()

        diarios = sorted(estudante.diarios.values(), key=lambda d: d.data, reverse=True)
        if entrada.checkin_id is not None:
            diario = next((d for d in diarios if d.checkin_id == entrada.checkin_id), None)
            if diario is None:
                raise FalhaJornada(404, "NAO_ENCONTRADO", "Check-in não encontrado.")
        else:
            diario = next((d for d in diarios if 0 <= (d.data - semana).days < 7), None)
        checkin = None
        if diario and not diario.pulado:
            checkin = CheckIn(
                energia=diario.energia, estresse=diario.estresse,
                horas_sono=diario.horas_sono if diario.horas_sono is not None else 7,
            )

        ctx = self.contexto(estudante, entrada, checkin)
        duracao = entrada.duracao_bloco_min
        limiares = validation.calcular_limiares(ctx.checkin)
        foco = min(duracao - 5, limiares.bloco_continuo_max_min)
        dia_max = limiares.carga_max_diaria_min // duracao
        materiais = prioridade.ordenar(ctx.materiais, semana)
        blocos, _ = alocacao.alocar(
            ctx, foco_min=foco, pausa_min=duracao - foco, max_blocos_dia=dia_max, materiais=materiais,
            urgentes={m.id for m in materiais if prioridade.urgente(m, semana)},
        )
        if entrada.meta_horas_semana is not None:
            blocos = blocos[:math.floor(entrada.meta_horas_semana * 60 / duracao)]

        minutos_por_material = Counter()
        saida_blocos = []
        for bloco in blocos:
            preferidas = ctx.picos if bloco.carga == "alta" else ctx.vales
            preferido = any(j.dia == bloco.dia and j.inicio <= bloco.inicio and bloco.fim <= j.fim for j in preferidas)
            ocorrencia = f"bloco_{_digest(estudante.id, bloco.dia, bloco.inicio, bloco.fim, bloco.material_id)[:32]}"
            minutos_por_material[bloco.material_id] += bloco.foco_min
            saida_blocos.append(s.BlocoPlano(
                **bloco.model_dump(), bloco_ocorrencia_id=ocorrencia,
                alinhamento="preferido" if preferido else "aceitavel",
                motivo_escolha="Horário preferencial para a carga." if preferido else "Horário livre compatível com a carga.",
            ))
        deficit = {
            m.id: math.ceil(m.horas_estimadas * 60) - minutos_por_material[m.id]
            for m in materiais if minutos_por_material[m.id] < math.ceil(m.horas_estimadas * 60)
        }
        proposta = PropostaGrade(
            estudante_id=estudante.id, semana_inicio=semana, blocos=blocos, iteracao=iteracao,
            fora_da_grade=list(deficit),
        )
        resultado = validation.validar(proposta, ctx)
        avisos = []
        if deficit:
            avisos.append(s.AvisoValidacao(codigo="DEFICIT_ESTUDO", mensagem="Parte do tempo estimado ficou fora da grade."))
        if estudante.perfil is None:
            avisos.append(s.AvisoValidacao(codigo="PERFIL_PENDENTE", mensagem="Complete seu perfil para ajustar os horários."))
        if checkin is None:
            avisos.append(s.AvisoValidacao(codigo="CHECKIN_INCOMPLETO", mensagem="A prévia usa a referência de capacidade padrão."))
        elif diario.horas_sono is None:
            avisos.append(s.AvisoValidacao(codigo="HORAS_SONO_AUSENTES", mensagem="A prévia usa a referência de sono padrão."))
        if foco != duracao - 5:
            avisos.append(s.AvisoValidacao(codigo="LIMITE_FOCO", mensagem="A duração inclui uma pausa para respeitar o limite de foco."))

        previa = s.PreviaPlanoOut(
            previa_id=self.gerar_id(), revisao_entrada=estudante.revisao, digest_agenda=self.digest_agenda(estudante, semana),
            proposta=s.PropostaPlano(
                **proposta.model_dump(exclude={"blocos"}), blocos=saida_blocos, deficit_min=deficit,
            ),
            validacao=s.ValidacaoPlano(**resultado.model_dump(), avisos=avisos),
            mensagem=MensagemFinal(
                markdown=f"A prévia tem **{len(blocos)} blocos**. Revise os horários antes de confirmar.",
                tom="direto",
            ),
        )
        etags = {event_id(b): estudante.eventos.get(event_id(b)) for b in saida_blocos}
        estudante.previas[previa.previa_id] = Previa(entrada, previa, etags)
        return previa

    def contexto(self, estudante: Estudante, entrada: s.CriarPreviaIn, checkin: CheckIn | None) -> ContextoEstudante:
        perfil = estudante.perfil
        cronotipo = perfil.cronotipo if perfil else "matutino"
        dias = circadiano.dias_da_semana(entrada.semana_inicio, 7)
        livres = [Janela(dia=dia, inicio=time(6), fim=time(23)) for dia in dias]
        ocupados = [Janela(**j.model_dump()) for j in [*self.ocupados(estudante), *entrada.excecoes_semana] if j.dia in dias]
        # Uma prévia substitui a semana de mesmo início. Planos de outras semanas continuam ocupando espaço.
        for semana, plano in estudante.planos.items():
            if semana != entrada.semana_inicio:
                for bloco in plano.proposta.blocos:
                    if bloco.dia in dias:
                        fim = janelas.hora(janelas.minutos(bloco.fim) + bloco.pausa_min)
                        ocupados.append(Janela(dia=bloco.dia, inicio=bloco.inicio, fim=fim))
        sono = circadiano.expandir_janelas_sono(dias, perfil.sono.inicio, perfil.sono.fim) if perfil else []
        refeicoes = circadiano.expandir_janelas_refeicoes(dias, **perfil.refeicoes.model_dump()) if perfil else []
        picos, vales = circadiano.derivar_picos_e_vales(cronotipo, dias, livres=livres, ocupados=ocupados)
        checkin = checkin or CheckIn(energia=3, horas_sono=7, estresse=3)
        ctx = ContextoEstudante(
            estudante_id=estudante.id, cronotipo=cronotipo, semana_inicio=entrada.semana_inicio,
            livres=livres, ocupados=ocupados, sono=sono, refeicoes=refeicoes, picos=picos, vales=vales,
            materiais=[Material(**m.model_dump()) for m in estudante.materiais.values()],
            checkin=checkin, indice_capacidade=circadiano.calcular_indice_capacidade(checkin),
        )
        higiene = validation.janelas_higiene_sono(ctx.sono)
        for dia, intervalos in higiene.items():
            for inicio, fim in intervalos:
                fim = min(fim, 23 * 3600 + 59 * 60)
                if inicio < fim:
                    ctx.ocupados.append(Janela(dia=dia, inicio=janelas.hora(inicio // 60), fim=janelas.hora(fim // 60)))
        return ctx

    def recalcular(self, estudante: Estudante, previa_id: str) -> s.PreviaPlanoOut:
        previa: Previa = localizar(estudante.previas, previa_id, "Prévia não encontrada.")
        entrada = previa.entrada
        if entrada.plano_base_id is not None:
            base = estudante.planos[entrada.semana_inicio]
            entrada = entrada.model_copy(update={"revisao_base": base.versao_plano})
        return self.criar_previa(estudante, entrada, iteracao=previa.saida.proposta.iteracao + 1)

    def confirmar(self, estudante: Estudante, previa_id: str, entrada: s.ConfirmarPlanoIn) -> s.ConfirmarPlanoOut:
        anterior = estudante.confirmacoes.get(entrada.client_request_id)
        if anterior:
            if anterior[:2] != (previa_id, entrada):
                raise FalhaJornada(409, "CHAVE_IDEMPOTENCIA_REUTILIZADA", "A chave já foi usada em outra confirmação.")
            return anterior[2].model_copy(update={"idempotente": True})

        previa: Previa = localizar(estudante.previas, previa_id, "Prévia não encontrada.")
        saida = previa.saida
        semana = saida.proposta.semana_inicio
        if (entrada.revisao_entrada != saida.revisao_entrada or estudante.revisao != saida.revisao_entrada
                or entrada.digest_agenda != saida.digest_agenda
                or self.digest_agenda(estudante, semana) != saida.digest_agenda):
            raise conflito_agenda()
        if saida.validacao.status != "APROVADO":
            raise FalhaJornada(422, "PLANO_REPROVADO", "Revise as violações antes de confirmar.")

        plano_anterior = estudante.planos.get(semana)
        versao = plano_anterior.versao_plano + 1 if plano_anterior else 1
        plano_id = plano_anterior.plano_id if plano_anterior else self.gerar_id()
        claim = s.ReivindicacaoEscrita(
            claim_id=self.gerar_id(), provedor="somente_app", status="nao_solicitada",
            acoes_aprovadas=[], etag_verificado=False,
        )
        plano = s.PlanoConfirmadoOut(
            plano_id=plano_id, versao_plano=versao, secao=entrada.secao, proposta=saida.proposta,
            validacao=saida.validacao, mensagem=saida.mensagem, reivindicacao_escrita=claim,
        )
        estudante.planos[semana] = plano
        estudante.historico_planos.append(plano)
        estudante.ocorrencias.update({b.bloco_ocorrencia_id: b for b in plano.proposta.blocos})
        estudante.registrar_entrada()
        if entrada.sincronizar_agenda:
            self.sincronizar(estudante, plano, claim, previa.etags)
        resposta = s.ConfirmarPlanoOut(
            plano_id=plano_id, versao_plano=versao, idempotente=False, reivindicacao_escrita=claim,
        )
        estudante.confirmacoes[entrada.client_request_id] = previa_id, entrada, resposta
        return resposta

    @staticmethod
    def sincronizar(
        estudante: Estudante, plano: s.PlanoConfirmadoOut,
        claim: s.ReivindicacaoEscrita, etags: dict[str, str | None],
    ):
        if estudante.provedor_agenda == "nenhum":
            claim.status = "erro"
            return
        claim.provedor = estudante.provedor_agenda
        claim.acoes_aprovadas = [
            s.AcaoEscrita(event_id=event_id(b), bloco_ocorrencia_id=b.bloco_ocorrencia_id,
                         etag_observado=etags[event_id(b)])
            for b in plano.proposta.blocos
        ]
        if any(estudante.eventos.get(acao.event_id) != acao.etag_observado for acao in claim.acoes_aprovadas):
            claim.status = "conflito_versao"
            return
        estudante.eventos.update({
            event_id(bloco): _digest(bloco.model_dump(mode="json", exclude={"id"})) for bloco in plano.proposta.blocos
        })
        claim.etag_verificado = True
        claim.status = "sincronizado"

    def fonte(self, estudante: Estudante, fonte_id: str) -> s.FonteDetalheOut:
        if fonte_id == CARTAO.fonte_id:
            return CARTAO
        if re.fullmatch(r"artigo_\d{2}", fonte_id):
            arquivo = next(iter(sorted(self.pasta_artigos.glob(f"{fonte_id}_*.txt"))), None)
            if arquivo:
                cabecalho, _, corpo = arquivo.read_text(encoding="utf-8").strip().partition("\n\n")
                return s.FonteDetalheOut(
                    fonte_id=fonte_id, tipo="artigo", titulo=cabecalho.splitlines()[0].removeprefix("TÍTULO: "),
                    trecho=corpo.strip(), limites=["Trecho do acervo de técnicas de estudo."],
                )
        _, fonte = localizar(estudante.fontes_materiais, fonte_id, "Fonte não encontrada.")
        return fonte

    def turno(self, estudante: Estudante, entrada: s.TurnoIn) -> s.TurnoOut:
        if entrada.tier_autorizado > 0 and not estudante.consentimento_llm:
            raise FalhaJornada(403, "CONSENTIMENTO_LLM_OBRIGATORIO", "Autorize o uso de LLM antes de solicitar esse nível.")
        anterior = estudante.turnos.get(entrada.client_turn_id)
        if anterior:
            if entrada != anterior[0]:
                raise FalhaJornada(409, "CHAVE_IDEMPOTENCIA_REUTILIZADA", "A chave já foi usada em outro turno.")
            return anterior[1]
        if entrada.conversa_id is not None and entrada.conversa_id not in estudante.conversas:
            raise FalhaJornada(404, "NAO_ENCONTRADO", "Conversa não encontrada.")
        bloco = None
        if entrada.bloco_ocorrencia_id is not None:
            bloco = localizar(estudante.ocorrencias, entrada.bloco_ocorrencia_id, "Sessão planejada não encontrada.")
        base = s.TurnoBase(
            turno_id=self.gerar_id(), conversa_id=entrada.conversa_id or self.gerar_id(), fontes=[],
            rastro=s.RastroTurno(acao=entrada.acao, tier_autorizado=entrada.tier_autorizado),
        ).model_dump(exclude={"veredito"})
        texto = "\n".join([entrada.texto or "", json.dumps(entrada.respostas_entrada or {}, ensure_ascii=False)])
        veredito = self.veredito(texto)
        if not veredito.permitido:
            retorno = s.TurnoRecusaOut(**base, veredito=veredito)
        elif entrada.acao == "recalcular":
            if entrada.semana_inicio is None:
                retorno = s.TurnoPrecisaEntradaOut(**base, pendencias=[
                    s.PendenciaProntidao(codigo="SEMANA_INICIO", mensagem="Informe o primeiro dia da semana.",
                                        escopo="semana", destino="cartao"),
                ])
            else:
                previa = self.criar_previa(estudante, s.CriarPreviaIn(semana_inicio=entrada.semana_inicio))
                retorno = s.TurnoPropostaOut(**base, previa=previa)
        elif entrada.acao == "mensagem" and not (entrada.texto or "").strip():
            retorno = s.TurnoPrecisaEntradaOut(**base, pendencias=[
                s.PendenciaProntidao(codigo="TEXTO", mensagem="Conte o que você quer estudar.",
                                    escopo="dia", destino="cartao"),
            ])
        else:
            detalhe = self.fonte(estudante, CARTAO.fonte_id)
            fontes = [detalhe]
            if any(self.pasta_artigos.glob("artigo_01_*.txt")):
                fontes.append(self.fonte(estudante, "artigo_01"))
            if bloco:
                fontes.extend(
                    fonte for material_id, fonte in estudante.fontes_materiais.values() if material_id == bloco.material_id
                )
            base["fontes"] = [s.ReferenciaFonte(**f.model_dump(include={"fonte_id", "tipo", "titulo", "pagina"})) for f in fontes]
            retorno = s.TurnoRespostaOut(
                **base, mensagem=MensagemFinal(
                    markdown=detalhe.trecho, tom="direto", links=[f.fonte_id for f in fontes],
                ),
            )
        estudante.conversas.add(retorno.conversa_id)
        estudante.turnos[entrada.client_turn_id] = entrada, retorno
        return retorno

    @staticmethod
    def veredito(texto: str) -> Veredito:
        if injection.avaliar(texto).categoria == injection.Categoria.INJECTION:
            return Veredito(
                permitido=False, categoria="PROMPT_INJECTION",
                resposta_bloqueio=guardrails.MENSAGEM_BLOQUEIO_PROMPT_INJECTION,
            )
        return clinico.avaliar(texto)


def event_id(bloco: s.BlocoPlano) -> str:
    return "sb" + _digest(bloco.bloco_ocorrencia_id)[:32]


def conflito_agenda() -> FalhaJornada:
    return FalhaJornada(409, "CONFLITO_VERSAO_AGENDA", "Os dados da prévia mudaram. Recalcule antes de confirmar.")


def validar_intervalo(de: date, ate: date):
    if de > ate:
        raise FalhaJornada(422, "INTERVALO_INVALIDO", "A data inicial deve ser anterior ou igual à data final.")
