"""Leitura consistente e gravação das alterações da Jornada no Postgres."""

from dataclasses import dataclass
from json import dumps, loads

from psycopg import sql
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from app.modules.conta.dominio import ContaIndisponivelError
from app.core.config import settings
from app.modules.agenda_escrita.contratos import ApprovalClaim

from . import schemas as s
from .estado import Estudante, EstadoConcorrenteError, _linhas, _montar_estado, _status_publico_claim
from .repositorio_pg import RepositorioJornadaPostgres


@dataclass(frozen=True)
class _Tabela:
    nome: str
    chaves: tuple[str, ...]
    valores: tuple[str, ...]
    imutaveis: tuple[str, ...] = ()


# Ordem de inserção dos dependentes. Remoções usam a ordem inversa.
_TABELAS = (
    _Tabela("materiais", ("id",), ("disciplina", "titulo", "carga", "horas_estimadas", "dificuldade", "prazo", "ordem")),
    _Tabela("jornada_compromissos", (), ("compromissos_json",)),
    _Tabela("jornada_consentimentos_llm", ("ordem",), ("consentido", "versao_termo", "registrado_em")),
    _Tabela("jornada_extracoes", ("extracao_id",), ("arquivo_id", "extracao_json", "confirmacao_json")),
    _Tabela("jornada_janelas_extraidas", ("janela_id",), ("extracao_id", "janela_json")),
    _Tabela("jornada_fontes_materiais", ("fonte_id",), ("material_id", "extracao_id", "fonte_json")),
    _Tabela("jornada_checkins_diarios", ("data_referencia",), ("checkin_json",)),
    _Tabela("jornada_checkins_sessoes", ("bloco_ocorrencia_id",), ("planejado_min", "minutos_reais", "checkin_json"),
            imutaveis=("planejado_min",)),
    _Tabela("jornada_previas", ("previa_id",), ("semana_inicio", "revisao_entrada", "digest_agenda", "previa_json", "entrada_json")),
    _Tabela("jornada_planos", ("plano_id", "versao_plano"), ("semana_inicio", "plano_json")),
    _Tabela("jornada_confirmacoes", ("client_request_id",), ("previa_id", "entrada_json", "resposta_json")),
    _Tabela("jornada_conversas", ("conversa_id",), ()),
    _Tabela("jornada_turnos", ("client_turn_id",), ("conversa_id", "entrada_json", "resposta_json")),
)

_LEITURAS = {
    "arquivos": "arquivo_id, nome, sha256, tamanho_bytes, criado_em::text ORDER BY arquivo_id",
    "extracoes": "extracao_id, arquivo_id, extracao_json::text, confirmacao_json::text ORDER BY extracao_id",
    "janelas_extraidas": "janela_id, extracao_id, janela_json::text ORDER BY length(janela_id), janela_id",
    "checkins_diarios": "data_referencia::text, checkin_json::text ORDER BY data_referencia",
    "checkins_sessoes": """bloco_ocorrencia_id,
        (checkin_json || jsonb_build_object('planejado_min', planejado_min, 'minutos_reais', minutos_reais))::text
        ORDER BY bloco_ocorrencia_id""",
    "previas": "previa_id, semana_inicio::text, revisao_entrada, digest_agenda, previa_json::text, entrada_json::text ORDER BY previa_id",
    "planos": "plano_id, semana_inicio::text, versao_plano, plano_json::text ORDER BY semana_inicio, versao_plano",
    "confirmacoes": "client_request_id, previa_id, entrada_json::text, resposta_json::text ORDER BY client_request_id",
    "conversas": "conversa_id ORDER BY conversa_id",
    "turnos": "client_turn_id, conversa_id, entrada_json::text, resposta_json::text ORDER BY client_turn_id",
}


def _perfil(row) -> s.PerfilIn | None:
    if not row or not row["perfil_preenchido"]:
        return None
    try:
        return s.PerfilIn(
            cronotipo=row["cronotipo"],
            sono=s.HorarioSono(inicio=row["sono_inicio"], fim=row["sono_fim"]),
            refeicoes=s.HorariosRefeicoes(
                cafe=row["refeicao_cafe"] or "07:00", almoco=row["refeicao_almoco"], jantar=row["refeicao_jantar"],
            ),
            fuso_horario=row["fuso_horario"],
        )
    except ValidationError:
        return None


def carregar_estado_pg(repo: RepositorioJornadaPostgres, estudante_id: str, *, token: str | None = None) -> Estudante:
    with repo.leitura(estudante_id) as conn:
        if token is None:
            conta = repo._conta(conn, estudante_id=estudante_id)
        else:
            sessao = repo.sessao_na_conexao(conn, token, estudante_id)
            conta = sessao.conta if sessao else None
        if conta is None:
            raise ContaIndisponivelError("Conta indisponível.")

        perfil_row = conn.execute("SELECT * FROM app.estudantes WHERE estudante_id = %s", (estudante_id,)).fetchone()
        perfil = _perfil(perfil_row)
        compromissos = conn.execute(
            "SELECT compromissos_json FROM app.jornada_compromissos WHERE estudante_id = %s", (estudante_id,),
        ).fetchone()
        materiais = conn.execute(
            """SELECT id, disciplina, titulo, carga, horas_estimadas, dificuldade, prazo, ordem
               FROM app.materiais WHERE estudante_id = %s ORDER BY ordem, id""", (estudante_id,),
        ).fetchall()
        consentimentos = conn.execute(
            """SELECT ordem, consentido, versao_termo, registrado_em FROM app.jornada_consentimentos_llm
               WHERE estudante_id = %s ORDER BY ordem""", (estudante_id,),
        )
        fontes = conn.execute(
            """SELECT fonte_id, material_id, extracao_id, fonte_json::text
               FROM app.jornada_fontes_materiais WHERE estudante_id = %s ORDER BY fonte_id""", (estudante_id,),
        ).fetchall()
        dados = {
            "perfil": [(perfil.model_dump_json(),)] if perfil else [],
            "compromissos": [(s.CompromissosOut(
                compromissos=[s.JanelaHTTP.model_validate(j) for j in compromissos["compromissos_json"]]
                if compromissos else [],
                sem_compromissos_fixos=bool(perfil_row and perfil_row["sem_compromissos_fixos"]),
            ).model_dump_json(),)],
            "materiais": [(row["id"], s.MaterialOut.model_validate({k: v for k, v in row.items() if k != "ordem"}).model_dump_json())
                          for row in materiais],
            "consentimentos_llm": [
                (row["ordem"], row["consentido"], row["registrado_em"], s.ConsentimentoLLMOut(
                    consentido=row["consentido"], versao_termo=row["versao_termo"], registrado_em=row["registrado_em"],
                ).model_dump_json()) for row in consentimentos
            ],
            "fontes_materiais": [(r["fonte_id"], r["material_id"], r["fonte_json"]) for r in fontes],
        }
        with conn.cursor(row_factory=tuple_row) as cur:
            for tabela, leitura in _LEITURAS.items():
                colunas, ordem = leitura.split(" ORDER BY ", 1)
                dados[tabela] = cur.execute(
                    f"SELECT {colunas} FROM app.jornada_{tabela} WHERE estudante_id = %s ORDER BY {ordem}",
                    (estudante_id,),
                ).fetchall()
        claims = {
            row["claim_id"]: (
                row["provedor"], _status_publico_claim(row["status"], row["passos_json"]),
                row["etag_verificado"], row["acoes_json"],
            )
            for row in conn.execute(
                """SELECT claim_id, provedor, status, etag_verificado, acoes_json, passos_json
                   FROM app.jornada_claims_escrita WHERE estudante_id = %s""", (estudante_id,),
            )
        }
    aluno = _montar_estado(conta, dados, claims)
    aluno.origens_fontes = {r["fonte_id"]: r["extracao_id"] for r in fontes}
    aluno.ordem_materiais = {r["id"]: r["ordem"] for r in materiais}
    return aluno


def _linhas_pg(
    linhas: dict[str, list[tuple]], origens_fontes: dict[str, str], ordem_materiais: dict[str, int],
) -> dict[str, list[tuple]]:
    # Mantém o formato de comparação comum enquanto mapeia colunas relacionais e JSONB.
    resultado = {}
    for tabela in _TABELAS:
        nome = tabela.nome.removeprefix("jornada_")
        resultado[nome] = [
            tuple(Jsonb(loads(v)) if c.endswith("_json") and v is not None else v
                  for c, v in zip(tabela.chaves + tabela.valores, linha, strict=True))
            for linha in _valores_pg(nome, linhas[nome], origens_fontes, ordem_materiais)
        ]
    return resultado


def _valores_pg(
    nome: str, linhas: list[tuple], origens_fontes: dict[str, str], ordem_materiais: dict[str, int],
) -> list[tuple]:
    if nome == "materiais":
        return [
            (id_, item.disciplina, item.titulo, item.carga, item.horas_estimadas, item.dificuldade,
             item.prazo.isoformat() if item.prazo else None, ordem_materiais[id_])
            for id_, item in ((id_, s.MaterialOut.model_validate_json(valor)) for id_, valor in linhas)
        ]
    if nome == "consentimentos_llm":
        return [(int(ordem), bool(consentido), s.ConsentimentoLLMOut.model_validate_json(valor).versao_termo, momento)
                for ordem, consentido, momento, valor in linhas]
    if nome == "compromissos":
        return [(dumps(loads(valor)["compromissos"]),) for (valor,) in linhas]
    if nome == "fontes_materiais":
        return [(id_, material, origens_fontes[id_], valor) for id_, material, valor in linhas]
    if nome == "checkins_sessoes":
        return [
            (id_, item.planejado_min, item.minutos_reais, item.model_dump_json(exclude={"planejado_min", "minutos_reais"}))
            for id_, item in ((id_, s.CheckinSessaoOut.model_validate_json(valor)) for id_, valor in linhas)
        ]
    if nome == "planos":
        return [(id_, versao, semana, valor) for id_, semana, versao, valor in linhas]
    return linhas


def _sincronizar_tabelas(conn, estudante_id, antes, depois) -> None:
    alteracoes = []
    for tabela in _TABELAS:
        nome = tabela.nome.removeprefix("jornada_")
        n = len(tabela.chaves)
        antigas = {linha[:n]: linha for linha in antes[nome]}
        novas = {linha[:n]: linha for linha in depois[nome]}
        removidas = antigas.keys() - novas.keys()
        alteradas = [linha for chave, linha in novas.items() if not _iguais(linha, antigas.get(chave))]
        alteracoes.append((tabela, removidas, alteradas))

    for tabela, removidas, _ in reversed(alteracoes):
        alvo = sql.Identifier("app", tabela.nome)
        chaves = ("estudante_id", *tabela.chaves)
        filtro = sql.SQL(" AND ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in chaves)
        for chave in removidas:
            conn.execute(sql.SQL("DELETE FROM {} WHERE {}").format(alvo, filtro), (estudante_id, *chave))

    for tabela, _, alteradas in alteracoes:
        if not alteradas:
            continue
        chaves = ("estudante_id", *tabela.chaves)
        campos = chaves + tabela.valores
        juntar = sql.SQL(", ").join
        atualizaveis = tuple(c for c in tabela.valores if c not in tabela.imutaveis)
        atribuicoes = juntar(sql.SQL("{c} = excluded.{c}").format(c=sql.Identifier(c)) for c in atualizaveis)
        conflito = sql.SQL("DO UPDATE SET {}").format(atribuicoes) if atualizaveis else sql.SQL("DO NOTHING")
        comando = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) {}").format(
            sql.Identifier("app", tabela.nome), juntar(map(sql.Identifier, campos)),
            juntar(sql.Placeholder() for _ in campos), juntar(map(sql.Identifier, chaves)), conflito,
        )
        with conn.cursor() as cur:
            cur.executemany(comando, [(estudante_id, *linha) for linha in alteradas])


def _iguais(linha, anterior) -> bool:
    if anterior is None:
        return False
    return all(
        x.obj == y.obj if isinstance(x, Jsonb) and isinstance(y, Jsonb) else x == y
        for x, y in zip(linha, anterior, strict=True)
    )


def _salvar_perfil(conn, aluno: Estudante, novos: dict[str, list[tuple]], agora: str) -> None:
    if novos["perfil"] != aluno.base["perfil"]:
        perfil = aluno.perfil
        conn.execute(
            """UPDATE app.estudantes SET cronotipo = %s, sono_inicio = %s, sono_fim = %s,
                   refeicao_cafe = %s, refeicao_almoco = %s, refeicao_jantar = %s,
                   fuso_horario = %s, perfil_preenchido = true, atualizado_em = %s
               WHERE estudante_id = %s""",
            (perfil.cronotipo, perfil.sono.inicio.isoformat(timespec="minutes"), perfil.sono.fim.isoformat(timespec="minutes"),
             perfil.refeicoes.cafe.isoformat(timespec="minutes"),
             perfil.refeicoes.almoco.isoformat(timespec="minutes"), perfil.refeicoes.jantar.isoformat(timespec="minutes"),
             perfil.fuso_horario, agora, aluno.id),
        )
    if novos["compromissos"] != aluno.base["compromissos"]:
        conn.execute(
            "UPDATE app.estudantes SET sem_compromissos_fixos = %s, atualizado_em = %s WHERE estudante_id = %s",
            (aluno.compromissos.sem_compromissos_fixos, agora, aluno.id),
        )


def salvar_estado_pg(
    repo: RepositorioJornadaPostgres, aluno: Estudante, *, materiais_removidos: tuple[str, ...] = (),
    upload: tuple[str, bytes] | None = None, claim: tuple[ApprovalClaim, int] | None = None,
    encerrar_claims_abandonados: bool = False,
) -> None:
    if aluno.apagado:
        return
    novos = _linhas(aluno)
    mudou = novos != aluno.base or aluno.revisao != aluno.revisao_base or bool(materiais_removidos or upload or claim)
    if not (mudou or encerrar_claims_abandonados):
        return
    ordem_materiais = aluno.ordem_materiais.copy()
    proxima_ordem = max(ordem_materiais.values(), default=-1) + 1
    for ordem, id_ in enumerate(id_ for id_ in aluno.materiais if id_ not in ordem_materiais):
        ordem_materiais[id_] = proxima_ordem + ordem

    with repo.escrita(aluno.id, exigir_lgpd=True, token=aluno.token_sessao) as (conn, conta):
        if conta.versao_estado != aluno.versao_estado:
            raise EstadoConcorrenteError
        if encerrar_claims_abandonados:
            encerrados = repo.encerrar_claims_abandonados_na_conexao(conn, aluno.id)
            if not (mudou or encerrados):
                return
        agora = repo.agora().isoformat()
        if any(novos[tabela] != aluno.base[tabela] for tabela in ("materiais", "perfil", "compromissos")):
            repo.garantir_estudante(conn, aluno.id, conta.nome, agora)
            _salvar_perfil(conn, aluno, novos, agora)
        if upload is not None:
            arquivo_id, dados = upload
            nome, sha256, tamanho, criado_em = aluno.arquivos[arquivo_id]
            if len(dados) > settings.arquivo_max_bytes:
                raise ValueError("Arquivo acima do limite de upload.")
            conn.execute(
                """INSERT INTO app.jornada_arquivos
                   (estudante_id, arquivo_id, nome, sha256, tamanho_bytes, criado_em, conteudo)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (aluno.id, arquivo_id, nome, sha256, tamanho, criado_em, dados),
            )
        antes = _linhas_pg(aluno.base, aluno.origens_fontes, ordem_materiais)
        depois = _linhas_pg(novos, aluno.origens_fontes, ordem_materiais)
        _sincronizar_tabelas(conn, aluno.id, antes, depois)
        for material_id in materiais_removidos:
            conn.execute(
                "DELETE FROM app.documento_materiais WHERE estudante_id = %s AND material_id = %s",
                (aluno.id, material_id),
            )
        if claim is not None:
            repo.inserir_claim(conn, *claim)
        conn.execute("UPDATE app.contas SET revisao = %s WHERE estudante_id = %s", (aluno.revisao, aluno.id))
        repo.avancar_estado(conn, aluno.id)
    aluno.versao_estado += 1
    aluno.revisao_base = aluno.revisao
    aluno.base = novos
    aluno.origens_fontes = {id_: aluno.origens_fontes[id_] for id_ in aluno.fontes_materiais}
    aluno.ordem_materiais = {id_: ordem_materiais[id_] for id_ in aluno.materiais}
