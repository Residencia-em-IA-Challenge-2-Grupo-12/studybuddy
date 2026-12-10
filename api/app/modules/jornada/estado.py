"""Estado da Jornada e representação usada pelos repositórios."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date

from pydantic import TypeAdapter

from app.modules.conta.dominio import ContaIndisponivelError
from app.modules.agenda_escrita.contratos import id_evento_studybuddy

from . import schemas as s
from .repositorio import ContaJornada, RepositorioJornadaSQLite

@dataclass
class Previa:
    entrada: s.CriarPreviaIn
    saida: s.PreviaPlanoOut
    etags: dict[str, str | None]
    digest_ocupacao: str = ""
    blocos_anteriores: dict[str, str] = field(default_factory=dict)


@dataclass
class Estudante:
    id: str
    nome: str
    email: str
    sal: bytes | None = field(repr=False)
    senha_hash: str | bytes | None = field(repr=False)
    lgpd: s.ConsentimentoLGPDIn | None
    lgpd_pendente: bool = False
    versao_estado: int = 0
    apagado: bool = False
    token_sessao: str | None = field(default=None, repr=False)
    arquivos: dict[str, tuple[str, str, int, str]] = field(default_factory=dict)
    base: dict[str, list[tuple]] = field(default_factory=dict, repr=False)
    revisao_base: int = field(default=0, repr=False)
    perfil: s.PerfilIn | None = None
    consentimentos: list[s.ConsentimentoLLMOut] = field(default_factory=list)
    compromissos: s.CompromissosOut = field(default_factory=lambda: s.CompromissosOut(
        compromissos=[], sem_compromissos_fixos=False,
    ))
    materiais: dict[str, s.MaterialOut] = field(default_factory=dict)
    ordem_materiais: dict[str, int] = field(default_factory=dict, repr=False)
    extracoes: dict[str, s.ExtracaoOut] = field(default_factory=dict)
    extracoes_confirmadas: dict[str, tuple[s.ConfirmarExtracaoIn, s.ExtracaoConfirmadaOut]] = field(default_factory=dict)
    fontes_materiais: dict[str, tuple[str, s.FonteDetalheOut]] = field(default_factory=dict)
    origens_fontes: dict[str, str] = field(default_factory=dict)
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
    etags_externos: dict[str, str] = field(default_factory=dict)
    blocos_agenda: dict[str, str] = field(default_factory=dict)
    revisao: int = 0

    @property
    def consentimento_llm(self) -> bool:
        return bool(self.consentimentos and self.consentimentos[-1].consentido)

    def registrar_entrada(self):
        self.revisao += 1



# Ordem das tabelas respeita dependências na inserção. A remoção percorre a ordem inversa.
_TABELAS = (
    "perfil", "consentimentos_llm", "compromissos", "materiais", "arquivos", "extracoes", "janelas_extraidas",
    "fontes_materiais", "checkins_diarios", "checkins_sessoes", "previas", "planos", "confirmacoes", "conversas", "turnos",
)
_EXTRACAO_CONFIRMADA = TypeAdapter(tuple[s.ConfirmarExtracaoIn, s.ExtracaoConfirmadaOut])
_TURNO = TypeAdapter(s.TurnoOut)


class EstadoConcorrenteError(Exception):
    pass


def _chave_janela(janela: s.JanelaExtraida) -> tuple:
    j = janela.janela
    return j.dia, j.inicio, j.fim, janela.tipo, janela.descricao


def _ler_tabelas(conn, estudante_id: str) -> dict[str, list[tuple]]:
    return {
        tabela: [tuple(row)[1:] for row in conn.execute(
            f"SELECT * FROM jornada_{tabela} WHERE estudante_id = ? ORDER BY rowid", (estudante_id,),
        )]
        for tabela in _TABELAS
    }


def _status_publico_claim(status: str, passos: list[dict]) -> str:
    if status in ("pendente", "enviado"):
        return "falha_parcial" if any(p.get("status") == "sincronizado" for p in passos) else "erro"
    return status


def _bloco_da_acao(acao: dict, blocos_por_evento: dict[str, str]) -> str | None:
    payload = acao.get("payload")
    if isinstance(payload, dict):
        privadas = payload.get("extendedProperties", {}).get("private", {})
        if isinstance(privadas, dict) and isinstance(privadas.get("studybuddyBlocoId"), str):
            return privadas["studybuddyBlocoId"]
    return blocos_por_evento.get(acao["event_id"])


def _acoes_publicas_claim(acoes_cruas: list[dict], blocos_por_evento: dict[str, str]) -> list[s.AcaoEscrita]:
    acoes: list[s.AcaoEscrita] = []
    for acao in acoes_cruas:
        bloco_id = _bloco_da_acao(acao, blocos_por_evento)
        if bloco_id is None:
            continue
        acoes.append(s.AcaoEscrita(
            event_id=acao["event_id"],
            bloco_ocorrencia_id=bloco_id,
            etag_observado=acao.get("etag"),
        ))
    return acoes


def _aplicar_claim_persistido(
    reivindicacao: s.ReivindicacaoEscrita,
    claims: dict[str, tuple[str, str, bool, list[dict]]],
    blocos_por_evento: dict[str, str],
) -> None:
    persistido = claims.get(reivindicacao.claim_id)
    if persistido is None:
        return
    provedor, status, etag_verificado, acoes_cruas = persistido
    reivindicacao.provedor = provedor  # type: ignore[assignment]
    reivindicacao.status = status  # type: ignore[assignment]
    reivindicacao.etag_verificado = etag_verificado
    if not reivindicacao.acoes_aprovadas and acoes_cruas:
        reivindicacao.acoes_aprovadas = _acoes_publicas_claim(acoes_cruas, blocos_por_evento)


def carregar_estado(repo: RepositorioJornadaSQLite, estudante_id: str) -> Estudante:
    with repo._conexao() as conn:
        conn.execute("BEGIN")
        try:
            conta = repo._exigir_conta(conn, estudante_id)
            dados = _ler_tabelas(conn, estudante_id)
            claims = {
                row["claim_id"]: (
                    row["provedor"],
                    _status_publico_claim(row["status"], json.loads(row["passos_json"])),
                    bool(row["etag_verificado"]),
                    json.loads(row["acoes_json"]),
                )
                for row in conn.execute(
                    "SELECT claim_id, provedor, status, etag_verificado, acoes_json, passos_json "
                    "FROM jornada_claims_escrita WHERE estudante_id = ?",
                    (estudante_id,),
                )
            }
        finally:
            conn.rollback()
    return _montar_estado(conta, dados, claims)


def _montar_estado(
    conta: ContaJornada, dados: dict[str, list[tuple]], claims: dict[str, tuple[str, str, bool, list[dict]]],
) -> Estudante:
    aluno = Estudante(
        conta.estudante_id, conta.nome, conta.email, conta.senha_sal, conta.senha_hash,
        s.ConsentimentoLGPDIn(versao_termo=conta.lgpd_versao, aceito=True) if conta.consentiu_lgpd else None,
        lgpd_pendente=not conta.consentiu_lgpd, provedor_agenda=conta.provedor_agenda,
        revisao=conta.revisao, revisao_base=conta.revisao, versao_estado=conta.versao_estado,
    )
    if dados["perfil"]:
        aluno.perfil = s.PerfilIn.model_validate_json(dados["perfil"][0][0])
    aluno.consentimentos = [s.ConsentimentoLLMOut.model_validate_json(item) for _, _, _, item in dados["consentimentos_llm"]]
    if dados["compromissos"]:
        aluno.compromissos = s.CompromissosOut.model_validate_json(dados["compromissos"][0][0])
    aluno.materiais = {id_: s.MaterialOut.model_validate_json(item) for id_, item in dados["materiais"]}
    aluno.arquivos = {id_: (nome, hash_, tamanho, criado) for id_, nome, hash_, tamanho, criado in dados["arquivos"]}
    for id_, _, item, confirmacao in dados["extracoes"]:
        aluno.extracoes[id_] = s.ExtracaoOut.model_validate_json(item)
        if confirmacao is not None:
            aluno.extracoes_confirmadas[id_] = _EXTRACAO_CONFIRMADA.validate_json(confirmacao)
    for _, _, item in dados["janelas_extraidas"]:
        janela = s.JanelaExtraida.model_validate_json(item)
        aluno.janelas_extraidas[_chave_janela(janela)] = janela
    aluno.fontes_materiais = {
        id_: (material, s.FonteDetalheOut.model_validate_json(item)) for id_, material, item in dados["fontes_materiais"]
    }
    aluno.diarios = {date.fromisoformat(dia): s.CheckinDiarioOut.model_validate_json(item) for dia, item in dados["checkins_diarios"]}
    aluno.sessoes = {id_: s.CheckinSessaoOut.model_validate_json(item) for id_, item in dados["checkins_sessoes"]}
    for id_, _, _, _, saida, entrada in dados["previas"]:
        detalhes = json.loads(entrada)
        aluno.previas[id_] = Previa(
            s.CriarPreviaIn.model_validate(detalhes["entrada"]), s.PreviaPlanoOut.model_validate_json(saida),
            detalhes["etags"], detalhes["digest_ocupacao"], detalhes["blocos_anteriores"],
        )
    blocos_por_evento: dict[str, str] = {}
    for previa in aluno.previas.values():
        for bloco in previa.saida.proposta.blocos:
            blocos_por_evento[id_evento_studybuddy(bloco.bloco_ocorrencia_id)] = bloco.bloco_ocorrencia_id
        blocos_por_evento.update(previa.blocos_anteriores)
    planos_carregados = []
    for _, semana, _, item in dados["planos"]:
        plano = s.PlanoConfirmadoOut.model_validate_json(item)
        for bloco in plano.proposta.blocos:
            blocos_por_evento[id_evento_studybuddy(bloco.bloco_ocorrencia_id)] = bloco.bloco_ocorrencia_id
        planos_carregados.append((semana, plano))
    for semana, plano in planos_carregados:
        _aplicar_claim_persistido(plano.reivindicacao_escrita, claims, blocos_por_evento)
        aluno.historico_planos.append(plano)
        aluno.planos[date.fromisoformat(semana)] = plano
        aluno.ocorrencias.update({b.bloco_ocorrencia_id: b for b in plano.proposta.blocos})
    aluno.confirmacoes = {}
    for id_, previa, entrada, saida in dados["confirmacoes"]:
        confirmacao = s.ConfirmarPlanoOut.model_validate_json(saida)
        _aplicar_claim_persistido(confirmacao.reivindicacao_escrita, claims, blocos_por_evento)
        aluno.confirmacoes[id_] = (previa, s.ConfirmarPlanoIn.model_validate_json(entrada), confirmacao)
    aluno.conversas = {id_ for (id_,) in dados["conversas"]}
    aluno.turnos = {id_: (s.TurnoIn.model_validate_json(entrada), _TURNO.validate_json(saida))
                   for id_, _, entrada, saida in dados["turnos"]}
    sincronizar_base(aluno)
    return aluno


def sincronizar_base(aluno: Estudante) -> None:
    aluno.base = _linhas(aluno)
    aluno.revisao_base = aluno.revisao


def _linhas(aluno: Estudante) -> dict[str, list[tuple]]:
    origens = {
        _chave_janela(janela): extracao_id
        for extracao_id, (_, resultado) in aluno.extracoes_confirmadas.items()
        for janela in resultado.janelas
    }
    return {
        "perfil": [(aluno.perfil.model_dump_json(),)] if aluno.perfil is not None else [],
        "consentimentos_llm": [
            (str(idx), int(c.consentido), c.registrado_em.isoformat(), c.model_dump_json())
            for idx, c in enumerate(aluno.consentimentos)
        ],
        "compromissos": [(aluno.compromissos.model_dump_json(),)],
        "materiais": [(id_, item.model_dump_json()) for id_, item in aluno.materiais.items()],
        "arquivos": [(id_, *dados) for id_, dados in aluno.arquivos.items()],
        "extracoes": [
            (id_, id_ if id_ in aluno.arquivos else None, item.model_dump_json(),
             _EXTRACAO_CONFIRMADA.dump_json(aluno.extracoes_confirmadas[id_]).decode() if id_ in aluno.extracoes_confirmadas else None)
            for id_, item in aluno.extracoes.items()
        ],
        "janelas_extraidas": [
            (str(idx), origens[chave], item.model_dump_json())
            for idx, (chave, item) in enumerate(aluno.janelas_extraidas.items())
        ],
        "fontes_materiais": [(id_, material, item.model_dump_json()) for id_, (material, item) in aluno.fontes_materiais.items()],
        "checkins_diarios": [(dia.isoformat(), item.model_dump_json()) for dia, item in aluno.diarios.items()],
        "checkins_sessoes": [(id_, item.model_dump_json()) for id_, item in aluno.sessoes.items()],
        "previas": [
            (id_, p.entrada.semana_inicio.isoformat(), p.saida.revisao_entrada, p.saida.digest_agenda,
             p.saida.model_dump_json(), json.dumps({
                 "entrada": p.entrada.model_dump(mode="json"), "etags": p.etags, "digest_ocupacao": p.digest_ocupacao,
                 "blocos_anteriores": p.blocos_anteriores,
             }))
            for id_, p in aluno.previas.items()
        ],
        "planos": [(p.plano_id, p.proposta.semana_inicio.isoformat(), p.versao_plano, p.model_dump_json())
                   for p in aluno.historico_planos],
        "confirmacoes": [(id_, previa, entrada.model_dump_json(), saida.model_dump_json())
                         for id_, (previa, entrada, saida) in aluno.confirmacoes.items()],
        "conversas": [(id_,) for id_ in sorted(aluno.conversas)],
        "turnos": [(id_, saida.conversa_id, entrada.model_dump_json(), saida.model_dump_json())
                   for id_, (entrada, saida) in aluno.turnos.items()],
    }


def salvar_estado(
    repo: RepositorioJornadaSQLite, aluno: Estudante, *, token: str | None = None,
    materiais_pendentes: tuple[str, ...] = (),
) -> None:
    if aluno.apagado:
        return
    novos = _linhas(aluno)
    if novos == aluno.base and aluno.revisao == aluno.revisao_base and not materiais_pendentes:
        return
    with repo._transacao() as conn:
        conta = repo._exigir_conta(conn, aluno.id, exigir_lgpd=True)
        if token is not None and not repo._sessao_valida(conn, aluno.id, token):
            raise ContaIndisponivelError("Sessão indisponível.")
        if conta.versao_estado != aluno.versao_estado:
            raise EstadoConcorrenteError
        for tabela in reversed(_TABELAS):
            conn.execute(f"DELETE FROM jornada_{tabela} WHERE estudante_id = ?", (aluno.id,))
        for tabela in _TABELAS:
            linhas = novos[tabela]
            if linhas:
                parametros = ", ".join("?" for _ in range(len(linhas[0]) + 1))
                conn.executemany(f"INSERT INTO jornada_{tabela} VALUES ({parametros})", [(aluno.id, *linha) for linha in linhas])
        for material_id in materiais_pendentes:
            conn.execute(
                "INSERT OR IGNORE INTO jornada_exclusoes_materiais_pendentes (estudante_id, material_id) VALUES (?, ?)",
                (aluno.id, material_id),
            )
        conn.execute(
            "UPDATE jornada_contas SET revisao = ?, versao_estado = versao_estado + 1, atualizado_em = ? WHERE estudante_id = ?",
            (aluno.revisao, repo.agora().isoformat(), aluno.id),
        )
    aluno.versao_estado += 1
    aluno.revisao_base = aluno.revisao
    aluno.base = novos
