"""Regras da jornada e coordenação das operações do estudante."""

import hashlib
import json
import re
import secrets
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo

from anyio import Lock
from psycopg.errors import UniqueViolation
from pydantic import SecretStr

from app.modules.conta.dominio import ContaIndisponivelError
from app.core import convites
from app.core.config import settings
from app.modules.agenda_escrita.calendarpit import (
    ESCOPO_CALENDARPIT, ORIGEM_COMPOSE, ClienteOAuthCalendarPit, ErroCalendarPitOAuth, autorizar_calendarpit,
)
from app.modules.agenda_escrita.claimed_calendar import ClaimedCalendar, ErroAgendaEscrita
from app.modules.agenda_escrita.contratos import ApprovalClaim, id_evento_studybuddy
from app.modules.agenda_escrita.write_gate import WriteGate, WriteGateError

from app.modules.guardrails import gatekeeper as guardrails
from app.modules.agentes.analysis import janelas
from app.modules.agentes.analysis.alocacao import deficit_por_material
from app.modules.agentes.analysis.tecnicas import CARDS, CardId
from app.modules.agentes.contratos import (
    CheckIn, ContextoEstudante, DocumentoEnviado, Evidencia, Janela,
    Material, MaterialExtraido, MensagemFinal, Veredito, gerar_bloco_ocorrencia_id,
)
from app.modules.agentes.maestro import MotorPlanejamento, RestricoesPlanejamento, maestro_padrao
from app.modules.agentes.research import circadiano
from app.modules.estudante.repositorio import RepositorioEstudante
from app.modules.agentes.research.agenda import ErroAgenda
from app.infra.google_agenda import GoogleCalendarProvedor
from app.modules.agentes.contratos import ProvedorAgenda as AgendaSomenteLeitura
from app.modules.conta.dominio import ReautenticacaoNecessaria
from app.modules.conta.exclusao_pg import excluir_conta_atomica_pg, retomar_revogacoes_pg
from app.modules.conta.seguranca import conferir_senha, derivar_senha, hash_senha
from app.modules.guardrails import clinico, injection
from app.modules.multimodal.estimativa import estimar_topico
from app.modules.multimodal.guardrails_arquivo import ArquivoBloqueadoError, avaliar_pedido_acompanhamento, validar_arquivo
from app.modules.multimodal.leitor_pdf import ler_pdf
from app.modules.multimodal import repositorio_materiais
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector
from app.modules.rag.indice import DEFAULT_DATA_DIR

from . import schemas as s
from .armazenamento import ArmazenamentoArquivos
from .estado import Estudante, EstadoConcorrenteError, Previa, carregar_estado, salvar_estado, sincronizar_base
from .estado_pg import carregar_estado_pg, salvar_estado_pg
from .google_auth import ErroGoogleOAuth, GoogleAuth
from .integracao_agenda import acoes_aprovadas_plano, observar_agenda, sincronizar_agenda
from .repositorio import (
    CredencialEscrita, DadosExcluidos, RepositorioJornadaSQLite, SessaoJornada,
)

from .repositorio_pg import RepositorioJornadaPostgres, conflito_email


class FalhaJornada(Exception):
    def __init__(self, status: int, codigo: str, mensagem: str):
        super().__init__(mensagem)
        self.status = status
        self.codigo = codigo


INTERVALO_COMPLETO = (date.min, date.max)
_MARGEM_RENOVACAO_TOKEN = timedelta(seconds=60)
CARTAO_ID = CardId.RECUPERACAO_ATIVA


def _digest(*valores: object) -> str:
    serializado = json.dumps(valores, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
    return hashlib.sha256(serializado.encode()).hexdigest()


T = TypeVar("T")
K = TypeVar("K")


def localizar(itens: Mapping[K, T], chave: K, mensagem: str) -> T:
    try:
        return itens[chave]
    except KeyError:
        raise FalhaJornada(404, "NAO_ENCONTRADO", mensagem) from None




@dataclass(frozen=True)
class RecursosExclusao:
    remover_paginas: Callable[[str], int]
    repo_estudante: RepositorioEstudante | None = None
    vetorial: RepositorioMateriaisPgvector | None = None


class ServicoJornada:
    def __init__(
        self,
        *,
        gerar_id: Callable[[], str] = lambda: secrets.token_hex(24),
        agora: Callable[[], datetime] = lambda: datetime.now(UTC),
        pasta_artigos: Path = DEFAULT_DATA_DIR,
        repositorio: RepositorioJornadaSQLite | RepositorioJornadaPostgres,
        armazenamento: ArmazenamentoArquivos | None = None,
        repo_vetorial: RepositorioMateriaisPgvector | None = None,
        write_gate: WriteGate | None = None,
        google_auth: GoogleAuth | None = None,
        agenda_leitura: Callable[[str], AgendaSomenteLeitura | None] | None = None,
        criar_motor: Callable[[], MotorPlanejamento] = lambda: maestro_padrao(usar_llm=False),
    ):
        self.gerar_id = gerar_id
        self.agora = agora
        self.pasta_artigos = pasta_artigos
        self._operacoes: dict[str, tuple[Lock, int]] = {}
        self.repositorio = repositorio
        self.usa_postgres = isinstance(self.repositorio, RepositorioJornadaPostgres)
        self.armazenamento = armazenamento if armazenamento is not None else (
            None if self.usa_postgres else ArmazenamentoArquivos()
        )
        self.repo_vetorial: RepositorioMateriaisPgvector | None = (
            repo_vetorial
            if repo_vetorial is not None
            else (repositorio_materiais.criar_repositorio_materiais() if settings.database_url.strip() else None)
        )
        self.write_gate = write_gate if write_gate is not None else WriteGate()
        self.google_auth = google_auth if google_auth is not None else GoogleAuth(self.repositorio)
        self.agenda_leitura = agenda_leitura or self._agenda_legada
        self.criar_motor = criar_motor

    @asynccontextmanager
    async def operacao(self, estudante_id: str):
        # A aquisição e a contagem ocorrem no mesmo event loop da API.
        lock, usuarios = self._operacoes.get(estudante_id, (None, 0))
        if lock is None:
            lock = Lock()
        self._operacoes[estudante_id] = (lock, usuarios + 1)
        try:
            async with lock:
                yield
        finally:
            _, usuarios = self._operacoes[estudante_id]
            if usuarios == 1:
                del self._operacoes[estudante_id]
            else:
                self._operacoes[estudante_id] = (lock, usuarios - 1)

    def cadastrar(self, entrada: s.CadastroIn) -> s.CadastroOut:
        if not convites.email_convidado(entrada.email):
            raise FalhaJornada(403, "CADASTRO_SO_POR_CONVITE", convites.MENSAGEM)
        estudante_id = self.gerar_id()
        sal = b"" if self.usa_postgres else secrets.token_bytes(16)
        senha_hash = hash_senha(entrada.senha) if self.usa_postgres else derivar_senha(entrada.senha, sal)
        try:
            self.repositorio.criar_conta(
                estudante_id, entrada.nome, entrada.email, senha_sal=sal, senha_hash=senha_hash,
                lgpd_versao=entrada.consentimento_lgpd.versao_termo,
            )
        except sqlite3.IntegrityError as erro:
            if erro.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                raise
            raise FalhaJornada(409, "EMAIL_JA_CADASTRADO", "Já existe uma conta para este e-mail.") from None
        except UniqueViolation as erro:
            if not conflito_email(erro):
                raise
            raise FalhaJornada(409, "EMAIL_JA_CADASTRADO", "Já existe uma conta para este e-mail.") from None
        return s.CadastroOut(estudante_id=estudante_id)

    @staticmethod
    def sessao_out(sessao: SessaoJornada) -> s.SessaoOut:
        return s.SessaoOut(
            token=sessao.token.get_secret_value(), estudante_id=sessao.estudante_id,
            consentimento_lgpd_pendente=sessao.consentimento_lgpd_pendente,
        )

    def login(self, entrada: s.LoginIn) -> s.SessaoOut:
        try:
            conta = self.repositorio.obter_conta_por_email(entrada.email)
        except ContaIndisponivelError:
            conta = None
        guardado = conta.senha_hash if conta else None
        if conferir_senha(entrada.senha, guardado, conta.senha_sal if conta else None) and conta:
            try:
                return self.sessao_out(self.repositorio.criar_sessao(conta.estudante_id, senha_validada=guardado))
            except ContaIndisponivelError:
                pass
        raise FalhaJornada(401, "CREDENCIAIS_INVALIDAS", "E-mail ou senha inválidos.")

    def carregar(self, estudante_id: str) -> Estudante:
        if self.usa_postgres:
            return carregar_estado_pg(self.repositorio, estudante_id)
        return carregar_estado(self.repositorio, estudante_id)

    def carregar_titular(self, estudante_id: str, token: str) -> Estudante:
        try:
            estudante = (carregar_estado_pg(self.repositorio, estudante_id, token=token)
                         if self.usa_postgres else self.carregar(estudante_id))
        except ContaIndisponivelError:
            raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.") from None
        estudante.token_sessao = token
        return estudante

    def persistir(
        self, estudante: Estudante, *, materiais_pendentes: tuple[str, ...] = (),
        upload: tuple[str, bytes] | None = None, claim: tuple[ApprovalClaim, int] | None = None,
        encerrar_claims_abandonados: bool = False,
    ):
        try:
            if self.usa_postgres:
                salvar_estado_pg(
                    self.repositorio, estudante, materiais_removidos=materiais_pendentes, upload=upload, claim=claim,
                    encerrar_claims_abandonados=encerrar_claims_abandonados,
                )
            else:
                salvar_estado(
                    self.repositorio, estudante, token=estudante.token_sessao, materiais_pendentes=materiais_pendentes,
                )
        except EstadoConcorrenteError:
            raise FalhaJornada(409, "ESTADO_CONCORRENTE", "A jornada mudou. Tente novamente.") from None
        except ContaIndisponivelError:
            raise FalhaJornada(401, "SESSAO_INVALIDA", "Informe uma sessão válida.") from None

    def encerrar_sessao(self, token: str):
        self.repositorio.revogar_sessao(token)

    def apagar(self, estudante: Estudante, *, recursos: RecursosExclusao):
        if self.usa_postgres:
            try:
                self.apagar_conta(
                    estudante.id, recursos=recursos, token_sessao=estudante.token_sessao,
                    idade_maxima=timedelta(minutes=settings.reautenticacao_exclusao_minutos),
                )
            except ReautenticacaoNecessaria:
                raise FalhaJornada(403, "REAUTENTICACAO_NECESSARIA", "Entre novamente para excluir a conta.") from None
        else:
            self.apagar_conta(estudante.id, recursos=recursos, token_sessao=estudante.token_sessao)
        estudante.apagado = True

    def apagar_conta(
        self, estudante_id: str, *, recursos: RecursosExclusao,
        token_sessao: str | None = None, senha_validada: str | bytes | None = None,
        senha: str | None = None, idade_maxima: timedelta | None = None,
        exigir_conta_sem_senha: bool = False,
    ) -> DadosExcluidos:
        if self.usa_postgres:
            dados = excluir_conta_atomica_pg(
                self.repositorio.db_path, estudante_id, repositorio=self.repositorio,
                token_sessao=token_sessao, senha=senha, idade_maxima=idade_maxima, revogar=self.google_auth.revogar_token,
                exigir_conta_sem_senha=exigir_conta_sem_senha,
            )
            recursos.remover_paginas(estudante_id)
            return DadosExcluidos(*dados)
        self.write_gate.drain(estudante_id)
        credencial = None

        def guardar_credencial():
            nonlocal credencial
            credencial = self.repositorio.obter_credencial_escrita_para_revogacao(estudante_id)

        vetorial = recursos.vetorial if recursos.vetorial is not None else self.repo_vetorial
        try:
            return self.repositorio.apagar_conta_completa(
                estudante_id, armazenamento=self.armazenamento, repo_vetorial=vetorial,
                repo_estudante=recursos.repo_estudante,
                remover_paginas=recursos.remover_paginas, token_sessao=token_sessao, senha_validada=senha_validada,
                antes_da_limpeza=guardar_credencial, idade_maxima=idade_maxima,
            )
        finally:
            self.google_auth.revogar_credencial_agenda(credencial)

    def retomar_exclusoes_pendentes(self, recursos: RecursosExclusao) -> None:
        if self.usa_postgres:
            retomar_revogacoes_pg(self.repositorio, self.google_auth.revogar_token)
            return
        self.repositorio.retomar_exclusoes_pendentes(
            apagar=lambda estudante_id: self.apagar_conta(estudante_id, recursos=recursos),
            repo_vetorial=recursos.vetorial if recursos.vetorial is not None else self.repo_vetorial,
        )

    def aceitar_lgpd(self, estudante: Estudante, entrada: s.ConsentimentoLGPDIn) -> s.PerfilProntidaoOut:
        if self.usa_postgres:
            conta = self.repositorio.aceitar_lgpd(estudante.id, entrada.versao_termo, token=estudante.token_sessao)
            estudante.versao_estado = conta.versao_estado
        else:
            self.repositorio.aceitar_lgpd(estudante.id, entrada.versao_termo)
        estudante.lgpd = entrada
        estudante.lgpd_pendente = False
        return self.prontidao(estudante)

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
            consentimento_lgpd_pendente=estudante.lgpd_pendente,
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

    def remover_material(self, estudante: Estudante, material_id: str):
        if material_id not in estudante.materiais:
            if not self.usa_postgres and self.repositorio.tem_exclusao_material_pendente(estudante.id, material_id):
                if self.repo_vetorial is not None:
                    self.repo_vetorial.desvincular_material(estudante.id, material_id)
                self.repositorio.concluir_exclusao_material_pendente(estudante.id, material_id)
                return
            localizar(estudante.materiais, material_id, "Material não encontrado.")
        material_anterior = estudante.materiais[material_id]
        fontes_removidas = {
            fonte_id: valor for fonte_id, valor in estudante.fontes_materiais.items() if valor[0] == material_id
        }
        revisao_anterior = estudante.revisao
        del estudante.materiais[material_id]
        for fonte_id in fontes_removidas:
            del estudante.fontes_materiais[fonte_id]
        estudante.registrar_entrada()
        try:
            self.persistir(estudante, materiais_pendentes=(material_id,))
        except BaseException:
            estudante.materiais[material_id] = material_anterior
            estudante.fontes_materiais.update(fontes_removidas)
            estudante.revisao = revisao_anterior
            raise
        if not self.usa_postgres:
            if self.repo_vetorial is not None:
                self.repo_vetorial.desvincular_material(estudante.id, material_id)
            self.repositorio.concluir_exclusao_material_pendente(estudante.id, material_id)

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
        estudante.arquivos[extracao_id] = (nome, extracao.documento.hash, len(dados), self.agora().isoformat())
        estudante.extracoes[extracao_id] = extracao
        try:
            self.persistir(estudante, upload=(extracao_id, dados) if self.usa_postgres else None)
        except BaseException:
            estudante.arquivos.pop(extracao_id, None)
            estudante.extracoes.pop(extracao_id, None)
            raise
        if self.usa_postgres:
            return extracao
        try:
            self.armazenamento.salvar(estudante.id, extracao_id, dados)
        except BaseException:
            estudante.arquivos.pop(extracao_id, None)
            estudante.extracoes.pop(extracao_id, None)
            if self.repositorio.remover_extracao_falha(estudante.id, extracao_id):
                estudante.versao_estado += 1
            sincronizar_base(estudante)
            raise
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
                estudante.origens_fontes[fonte_id] = entrada.extracao_id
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
        anterior = estudante.sessoes.get(bloco_id)
        registro = s.CheckinSessaoOut(
            **entrada.model_dump(), bloco_ocorrencia_id=bloco_id, data=bloco.dia,
            planejado_min=anterior.planejado_min if anterior else bloco.foco_min,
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

    @contextmanager
    def mutacao_agenda(self, estudante_id: str, *, trava_pg_ativa: bool = False):
        trava = self.repositorio.trava_agenda(estudante_id) if self.usa_postgres and not trava_pg_ativa else nullcontext()
        with trava, self.write_gate.escrita(estudante_id):
            yield

    def conectar_calendarpit(self, estudante: Estudante, entrada: s.ConectarCalendarPitIn, token: str) -> None:
        if not settings.calendarpit_origin:
            raise FalhaJornada(404, "CALENDARPIT_DESABILITADO", "CalendarPit está desabilitado.")
        usuario = entrada.estudante_sintetico or settings.calendarpit_estudante_sintetico
        client_id = entrada.client_id or settings.calendarpit_client_id
        segredo = entrada.client_secret or settings.calendarpit_client_secret
        redirect = entrada.redirect_uri or settings.calendarpit_redirect_uri
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", usuario) or not all((client_id, segredo, redirect)):
            raise FalhaJornada(422, "CALENDARPIT_CONFIGURACAO", "Informe a configuração OAuth sintética.")
        modo = "compose-eval" if settings.calendarpit_origin.removesuffix("/") == ORIGEM_COMPOSE else "loopback"
        try:
            with self.mutacao_agenda(estudante.id):
                if self.usa_postgres and self.repositorio.autenticar_sessao(token, exigir_lgpd=True) is None:
                    raise ContaIndisponivelError("Sessão válida obrigatória.")
                acesso = autorizar_calendarpit(
                    origem=settings.calendarpit_origin, estudante_id=usuario, redirect_uri=redirect,
                    cliente=ClienteOAuthCalendarPit(client_id, SecretStr(segredo), (redirect,)), modo=modo,
                )
                self.repositorio.salvar_credencial_escrita(CredencialEscrita(
                    estudante.id, "calendarpit", f"{usuario}-calendar", acesso, ESCOPO_CALENDARPIT,
                ), token_sessao=token)
        except (ErroCalendarPitOAuth, ValueError):
            raise FalhaJornada(422, "CALENDARPIT_OAUTH", "Não foi possível autorizar o CalendarPit.") from None
        except WriteGateError:
            raise FalhaJornada(409, "AGENDA_OCUPADA", "Há uma operação em andamento na agenda.") from None

    def desconectar_agenda(self, estudante: Estudante) -> None:
        try:
            with self.mutacao_agenda(estudante.id):
                if self.usa_postgres:
                    credencial = self.repositorio.apagar_credencial_escrita(
                        estudante.id, token_sessao=estudante.token_sessao,
                    )
                    self.google_auth.revogar_credencial_agenda(credencial)
                else:
                    credencial = self.repositorio.apagar_credencial_escrita(estudante.id)
                    self.google_auth.revogar_credencial_agenda(credencial)
        except WriteGateError:
            raise FalhaJornada(409, "AGENDA_OCUPADA", "Há uma operação em andamento na agenda.") from None

    def cliente_agenda(self, estudante: Estudante, *, trava_pg_ativa: bool = False, renovar_token: bool = True) -> ClaimedCalendar | None:
        repo = self.repositorio
        credencial = repo.obter_credencial_escrita(estudante.id)
        if credencial is None:
            return None

        def renovar(credencial: CredencialEscrita) -> bool:
            return (credencial.provedor == "google_calendar" and credencial.expira_em is not None
                    and credencial.expira_em <= repo.agora() + _MARGEM_RENOVACAO_TOKEN)

        if renovar_token and renovar(credencial):
            try:
                trava = (
                    nullcontext() if self.write_gate.escrita_ativa_nesta_thread(estudante.id)
                    else self.mutacao_agenda(estudante.id, trava_pg_ativa=trava_pg_ativa)
                )
                with trava:
                    credencial = repo.obter_credencial_escrita(estudante.id)
                    if credencial is not None and renovar(credencial):
                        antes = repo.obter_conta(estudante.id) if self.usa_postgres else None
                        if (self.usa_postgres and estudante.token_sessao is not None
                                and repo.autenticar_sessao(estudante.token_sessao, exigir_lgpd=True) is None):
                            raise ContaIndisponivelError("Sessão válida obrigatória.")
                        if self.usa_postgres:
                            credencial = self.google_auth.renovar_agenda_rw(credencial, token_sessao=estudante.token_sessao)
                        else:
                            credencial = self.google_auth.renovar_agenda_rw(credencial)
                        if antes and antes.versao_estado == estudante.versao_estado:
                            # A própria renovação avança a versão, sem alterar os dados da prévia.
                            estudante.versao_estado += 1
            except (ErroGoogleOAuth, WriteGateError):
                atual = repo.obter_credencial_escrita(estudante.id)
                if (atual is None or atual != credencial or atual.expira_em is None
                        or atual.expira_em <= repo.agora()):
                    raise ErroAgendaEscrita("Não foi possível renovar a conexão com a agenda.") from None
                credencial = atual
            if credencial is None:
                return None
        origem = settings.calendarpit_origin if credencial.provedor == "calendarpit" else ""
        modo = "compose-eval" if origem.removesuffix("/") == ORIGEM_COMPOSE else "loopback"

        def obter_claim(estudante_id: str, claim_id: str):
            if self.repositorio.obter_credencial_escrita(estudante_id) != credencial:
                return None
            return self.repositorio.obter_claim(estudante_id, claim_id)

        return ClaimedCalendar(
            estudante_id=estudante.id, calendar_id=credencial.calendar_id, provedor=credencial.provedor,
            access_token=credencial.access_token, obter_claim=obter_claim, origem=origem,
            modo_calendarpit=modo, gate=self.write_gate,
        )

    def _agenda_legada(self, estudante_id: str) -> AgendaSomenteLeitura | None:
        credencial = self.repositorio.obter_credencial_somente_leitura(estudante_id)
        if credencial is None:
            return None
        return GoogleCalendarProvedor(calendar_id=credencial.calendar_id, access_token=credencial.access_token)

    def _observar_agenda(self, estudante: Estudante, de: date, ate: date, *, semana: date | None = None) -> None:
        try:
            agenda = self.cliente_agenda(estudante)
            if agenda is not None:
                observar_agenda(agenda, estudante, de, ate, semana=semana)
            elif (leitura := self.agenda_leitura(estudante.id)) is not None:
                _, ocupados = leitura.ler_janelas(de, ate)
                estudante.ocupados_agenda = [s.JanelaHTTP(**j.model_dump()) for j in ocupados]
        except (ErroAgenda, ErroAgendaEscrita, ValueError):
            raise FalhaJornada(502, "AGENDA_INDISPONIVEL", "Não foi possível ler a agenda conectada.") from None

    def calendario(self, estudante: Estudante, de: date, ate: date) -> s.CalendarioIntervaloOut:
        validar_intervalo(de, ate)
        self._observar_agenda(estudante, de, ate)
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

    def digest_agenda(self, estudante: Estudante, semana: date, *, somente_ocupacao: bool = False) -> str:
        etags = estudante.etags_externos if somente_ocupacao else estudante.eventos
        return _digest(
            semana, estudante.provedor_agenda, etags,
            [j.model_dump(mode="json") for j in self.ocupados(estudante) if 0 <= (j.dia - semana).days < 7],
        )

    def criar_previa(self, estudante: Estudante, entrada: s.CriarPreviaIn, *, iteracao: int = 0) -> s.PreviaPlanoOut:
        semana = entrada.semana_inicio
        self._observar_agenda(estudante, semana, semana + timedelta(days=6), semana=semana)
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
        if checkin is not None:
            ctx = ctx.model_copy(update={"humor": diario.humor, "fadiga": diario.fadiga})
        teto = None if entrada.meta_horas_semana is None else int(entrada.meta_horas_semana * 60)
        restricoes = RestricoesPlanejamento(duracao_bloco_min=entrada.duracao_bloco_min, teto_semanal_min=teto)
        plano = self.criar_motor().planejar_contexto(ctx, restricoes, rota="reajustar" if iteracao else "planejar")
        proposta, resultado = plano.proposta, plano.validacao
        if proposta is None or resultado is None:
            raise FalhaJornada(503, "PLANO_INDISPONIVEL", "O motor de planejamento não gerou uma prévia válida.")

        saida_blocos = []
        for bloco in proposta.blocos:
            ocorrencia = gerar_bloco_ocorrencia_id(estudante.id, bloco.dia, bloco.inicio, bloco.fim, bloco.material_id)
            saida_blocos.append(s.BlocoPlano(**{
                **bloco.model_dump(), "bloco_ocorrencia_id": ocorrencia,
                "alinhamento": bloco.alinhamento or "aceitavel",
                "motivo_escolha": bloco.motivo_escolha or "Horário livre compatível com a carga.",
            }))
        deficit = deficit_por_material(ctx.materiais, proposta.blocos)
        avisos = list(resultado.avisos)
        if estudante.perfil is None:
            avisos.append(s.AvisoValidacao(codigo="PERFIL_PENDENTE", mensagem="Complete seu perfil para ajustar os horários."))
        if checkin is None:
            avisos.append(s.AvisoValidacao(codigo="CHECKIN_INCOMPLETO", mensagem="A prévia usa os valores de referência do check-in."))
        elif diario.horas_sono is None:
            avisos.append(s.AvisoValidacao(codigo="HORAS_SONO_AUSENTES", mensagem="A prévia usa a referência de sono padrão."))

        previa = s.PreviaPlanoOut(
            previa_id=self.gerar_id(), revisao_entrada=estudante.revisao, digest_agenda=self.digest_agenda(estudante, semana),
            proposta=s.PropostaPlano(
                estudante_id=proposta.estudante_id, semana_inicio=proposta.semana_inicio,
                modo=proposta.modo, blocos=saida_blocos, fora_da_grade=proposta.fora_da_grade,
                iteracao=iteracao + proposta.iteracao, deficit_min=deficit,
            ),
            validacao=s.ValidacaoPlano(status=resultado.status, violacoes=resultado.violacoes, avisos=avisos),
            mensagem=MensagemFinal(
                markdown=f"A prévia tem **{len(saida_blocos)} blocos**. Revise os horários antes de confirmar.",
                tom="direto",
            ) if plano.aprovado else plano.mensagem,
        )
        ids_observados = dict.fromkeys([*(event_id(b) for b in saida_blocos), *sorted(estudante.blocos_agenda)])
        etags = {id_: estudante.eventos.get(id_) for id_ in ids_observados}
        estudante.previas[previa.previa_id] = Previa(
            entrada, previa, etags, self.digest_agenda(estudante, semana, somente_ocupacao=True),
            dict(estudante.blocos_agenda),
        )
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
        return ContextoEstudante(
            estudante_id=estudante.id, cronotipo=cronotipo, semana_inicio=entrada.semana_inicio,
            livres=livres, ocupados=ocupados, sono=sono, refeicoes=refeicoes, picos=picos, vales=vales,
            materiais=[Material(**m.model_dump()) for m in estudante.materiais.values()],
            checkin=checkin, indice_capacidade=circadiano.calcular_indice_capacidade(checkin),
        )

    def recalcular(self, estudante: Estudante, previa_id: str) -> s.PreviaPlanoOut:
        previa: Previa = localizar(estudante.previas, previa_id, "Prévia não encontrada.")
        entrada = previa.entrada
        if entrada.plano_base_id is not None:
            base = estudante.planos[entrada.semana_inicio]
            entrada = entrada.model_copy(update={"revisao_base": base.versao_plano})
        return self.criar_previa(estudante, entrada, iteracao=previa.saida.proposta.iteracao + 1)

    def confirmar(self, estudante: Estudante, previa_id: str, entrada: s.ConfirmarPlanoIn) -> s.ConfirmarPlanoOut:
        if entrada.aprovacao_humana_explicita is not True:
            raise FalhaJornada(422, "APROVACAO_OBRIGATORIA", "Confirme explicitamente o plano.")
        anterior = estudante.confirmacoes.get(entrada.client_request_id)
        if anterior:
            if anterior[:2] != (previa_id, entrada):
                raise FalhaJornada(409, "CHAVE_IDEMPOTENCIA_REUTILIZADA", "A chave já foi usada em outra confirmação.")
            return anterior[2].model_copy(update={"idempotente": True})

        previa: Previa = localizar(estudante.previas, previa_id, "Prévia não encontrada.")
        saida = previa.saida
        semana = saida.proposta.semana_inicio
        if (entrada.revisao_entrada != saida.revisao_entrada or estudante.revisao != saida.revisao_entrada
                or entrada.digest_agenda != saida.digest_agenda):
            raise conflito_agenda()
        if saida.validacao.status != "APROVADO":
            raise FalhaJornada(422, "PLANO_REPROVADO", "Revise as violações antes de confirmar.")

        agenda_indisponivel = False
        try:
            self._observar_agenda(estudante, semana, semana + timedelta(days=6), semana=semana)
        except FalhaJornada as erro:
            if erro.codigo != "AGENDA_INDISPONIVEL":
                raise
            agenda_indisponivel = True
        if (not agenda_indisponivel and self.digest_agenda(estudante, semana) != saida.digest_agenda
                and (not entrada.sincronizar_agenda
                     or self.digest_agenda(estudante, semana, somente_ocupacao=True) != previa.digest_ocupacao)):
            raise conflito_agenda()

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
            claim.status = "erro"
            if estudante.provedor_agenda != "nenhum":
                claim.provedor = estudante.provedor_agenda
                if not agenda_indisponivel:
                    claim.acoes_aprovadas = acoes_aprovadas_plano(plano, previa.etags, previa.blocos_anteriores)
        resposta = s.ConfirmarPlanoOut(
            plano_id=plano_id, versao_plano=versao, idempotente=False, reivindicacao_escrita=claim,
        )
        estudante.confirmacoes[entrada.client_request_id] = previa_id, entrada, resposta
        if self.usa_postgres and entrada.sincronizar_agenda and not agenda_indisponivel:
            self._confirmar_e_sincronizar_pg(estudante, plano, claim, previa)
        else:
            self.persistir(estudante)
            if entrada.sincronizar_agenda and not agenda_indisponivel:
                try:
                    self.sincronizar(estudante, plano, claim, previa)
                finally:
                    sincronizar_base(estudante)
        return resposta

    def _confirmar_e_sincronizar_pg(
        self, estudante: Estudante, plano: s.PlanoConfirmadoOut, claim: s.ReivindicacaoEscrita, previa: Previa,
    ) -> None:
        persistido = False

        def persistir_claim(intencao: ApprovalClaim):
            nonlocal persistido
            self.persistir(estudante, claim=(intencao, plano.versao_plano), encerrar_claims_abandonados=True)
            persistido = True

        with self.repositorio.trava_agenda(estudante.id):
            try:
                agenda = self.cliente_agenda(estudante, trava_pg_ativa=True)
                if agenda is not None:
                    sincronizar_agenda(
                        self.repositorio, agenda, estudante, plano, claim, previa.etags, previa.blocos_anteriores,
                        previa.saida.digest_agenda, persistir_claim=persistir_claim,
                    )
            except (ErroAgendaEscrita, ContaIndisponivelError, ValueError):
                fechado = None
                if persistido:
                    try:
                        fechado = self.repositorio.encerrar_claim_ativo(estudante.id, claim.claim_id)
                    except ContaIndisponivelError:
                        pass
                claim.status = fechado or "erro"
            if persistido:
                sincronizar_base(estudante)
            else:
                self.persistir(estudante, encerrar_claims_abandonados=True)

    def sincronizar(
        self, estudante: Estudante, plano: s.PlanoConfirmadoOut, claim: s.ReivindicacaoEscrita, previa: Previa,
    ):
        try:
            agenda = self.cliente_agenda(estudante)
            if agenda is not None:
                sincronizar_agenda(
                    self.repositorio, agenda, estudante, plano, claim, previa.etags, previa.blocos_anteriores,
                    previa.saida.digest_agenda,
                )
        except (ErroAgendaEscrita, WriteGateError, ContaIndisponivelError, ValueError):
            claim.status = "erro"

    def fonte(self, estudante: Estudante, fonte_id: str) -> s.FonteDetalheOut:
        if card := CARDS.get(fonte_id):
            return s.FonteDetalheOut(fonte_id=fonte_id, tipo="card", **asdict(card))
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
            detalhe = self.fonte(estudante, CARTAO_ID)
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
    return id_evento_studybuddy(bloco.bloco_ocorrencia_id)


def conflito_agenda() -> FalhaJornada:
    return FalhaJornada(409, "CONFLITO_VERSAO_AGENDA", "Os dados da prévia mudaram. Recalcule antes de confirmar.")


def validar_intervalo(de: date, ate: date):
    if de > ate:
        raise FalhaJornada(422, "INTERVALO_INVALIDO", "A data inicial deve ser anterior ou igual à data final.")
