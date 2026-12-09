"""Persistência da base científica no PostgreSQL + pgvector ([18.2]).

Tabelas:
- `rag.chunks` (vetores `vector(1024)` com índice HNSW `vector_l2_ops`);
- `rag.publicacao_ativa` (linha única `id = 1`; `rollback` vira um `UPDATE` atômico).

Escala do porteiro: o operador `<->` do pgvector devolve distância euclidiana `||q - x||_2`,
enquanto o corte `tau` foi calibrado no quadrado `||q - x||_2^2`. As consultas ordenam por
`embedding <-> q` (usando o índice HNSW nativamente) e projetam `power(embedding <-> q, 2)`
para manter 100% de equivalência numérica com o `tau` calibrado (`1.026`; euclidiano `≈ 1.0129`).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Callable, Sequence

import psycopg

from ingestao import portao as modulo_portao

SQL_RAG_DIR = Path(__file__).resolve().parents[1] / "scripts" / "sql" / "rag"
TRAVA_MIGRACAO_RAG = 4_510_003
DIMENSAO_EMBEDDING = 1024
METRICA_DISTANCIA = "l2_quadrado"

COLUNAS_COPY = (
    "versao_publicacao", "chunk_id", "content_sha256", "artigo_id", "secao_id", "secao",
    "pagina", "ordem_chunk", "texto", "licenca", "tema", "titulo", "ano", "doi", "url",
    "idioma", "fonte", "autores", "revista", "versao_chunker", "metadados", "embedding",
)


class ErroRagPg(Exception):
    """Falha ao gravar, ativar, consultar ou fazer rollback da base científica no pgvector."""


def tau_euclidiano(tau_l2_quadrado: float | None) -> float | None:
    """Converte o corte em L2 ao quadrado para distância euclidiana simples (`<->`)."""
    if tau_l2_quadrado is None or tau_l2_quadrado < 0:
        return None
    return round(math.sqrt(float(tau_l2_quadrado)), 4)


def formatar_vetor(vetor: Sequence[float]) -> str:
    """Serializa uma lista de floats no literal textual do pgvector (`[0.1,0.2,...]`)."""
    if not vetor:
        raise ErroRagPg("embedding vazio não pode ser gravado no pgvector")
    partes: list[str] = []
    for x in vetor:
        f = float(x)
        if not math.isfinite(f):
            raise ErroRagPg("embedding contém valor não finito")
        partes.append(repr(f))
    return "[" + ",".join(partes) + "]"


def _json_obj(valor) -> dict | list | None:
    if valor is None:
        return None
    if isinstance(valor, (dict, list)):
        return valor
    try:
        return json.loads(valor)
    except (TypeError, ValueError):
        return None


def _iso_ou_none(valor) -> str | None:
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.isoformat()
    return str(valor)


def migrar_rag(conexao: psycopg.Connection, sql_dir: Path = SQL_RAG_DIR) -> None:
    """Aplica os scripts em `scripts/sql/rag/` que ainda não rodaram (rastreio em `rag.migracoes`)."""
    conexao.execute("SELECT pg_advisory_lock(%s)", (TRAVA_MIGRACAO_RAG,))
    try:
        conexao.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conexao.execute("CREATE SCHEMA IF NOT EXISTS rag")
        conexao.execute(
            "CREATE TABLE IF NOT EXISTS rag.migracoes ("
            "arquivo TEXT PRIMARY KEY, aplicada_em TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
        feitas = {arq for (arq,) in conexao.execute("SELECT arquivo FROM rag.migracoes").fetchall()}
        conexao.execute("SET lock_timeout = '15s'")
        for arquivo in sorted(sql_dir.glob("*.sql")):
            if arquivo.name in feitas:
                continue
            conexao.execute(arquivo.read_text(encoding="utf-8"))
            conexao.execute(
                "INSERT INTO rag.migracoes (arquivo) VALUES (%s) ON CONFLICT DO NOTHING",
                (arquivo.name,),
            )
    finally:
        conexao.execute("RESET lock_timeout")
        conexao.execute("SELECT pg_advisory_unlock(%s)", (TRAVA_MIGRACAO_RAG,))


def ler_publicacao_ativa(conexao: psycopg.Connection) -> dict | None:
    """Lê a linha única (`id = 1`) de `rag.publicacao_ativa`, ou None se ainda não houver publicação."""
    linha = conexao.execute(
        """
        SELECT versao_publicacao, colecao, embedding_model, metrica_distancia, tau,
               chunk_size, chunk_overlap, versao_chunker, total_docs, total_chunks,
               portao, anterior, historico, publicado_em, atualizado_em
          FROM rag.publicacao_ativa
         WHERE id = 1
        """
    ).fetchone()
    if not linha:
        return None
    (
        versao, colecao, embedding_model, metrica_distancia, tau,
        chunk_size, chunk_overlap, versao_chunker, total_docs, total_chunks,
        portao, anterior, historico, publicado_em, atualizado_em,
    ) = linha
    tau_f = float(tau) if tau is not None else None
    return {
        "versao": versao,
        "versao_publicacao": versao,
        "colecao": colecao,
        "embedding_model": embedding_model,
        "metrica_distancia": metrica_distancia or METRICA_DISTANCIA,
        "tau": tau_f,
        "tau_euclidiano": tau_euclidiano(tau_f),
        "chunk_size": int(chunk_size or 0),
        "chunk_overlap": int(chunk_overlap or 0),
        "versao_chunker": versao_chunker or "",
        "total_docs": int(total_docs or 0),
        "total_chunks": int(total_chunks or 0),
        "portao": _json_obj(portao),
        "anterior": _json_obj(anterior),
        "historico": _json_obj(historico) or [],
        "publicado_em": _iso_ou_none(publicado_em),
        "atualizado_em": _iso_ou_none(atualizado_em),
    }


def versao_existe_pg(conexao: psycopg.Connection, versao: str) -> bool:
    linha = conexao.execute(
        "SELECT EXISTS (SELECT 1 FROM rag.chunks WHERE versao_publicacao = %s)",
        (versao,),
    ).fetchone()
    return bool(linha and linha[0])


def linha_copy_chunk(versao: str, chunk: dict, embedding: Sequence[float]) -> tuple:
    """Monta a tupla ordenada de `COLUNAS_COPY` para inserção via `COPY rag.chunks FROM STDIN`."""
    artigo_id = str(chunk.get("artigo_id") or "").strip()
    if not artigo_id:
        sha = str(chunk.get("content_sha256") or "").strip()
        artigo_id = f"artigo_{sha[:12]}" if sha else str(chunk["chunk_id"])
    extras = chunk.get("metadados")
    meta_json = json.dumps(extras if isinstance(extras, dict) else {}, ensure_ascii=False)
    return (
        versao,
        str(chunk["chunk_id"]),
        str(chunk.get("content_sha256") or ""),
        artigo_id,
        str(chunk.get("secao_id") or ""),
        str(chunk.get("secao") or ""),
        int(chunk.get("pagina") or 0),
        int(chunk.get("ordem_chunk") or 0),
        str(chunk.get("texto") or ""),
        str(chunk.get("licenca") or ""),
        str(chunk.get("tema") or ""),
        str(chunk.get("titulo") or ""),
        int(chunk.get("ano") or 0),
        str(chunk.get("doi") or ""),
        str(chunk.get("url") or chunk.get("source_url") or ""),
        str(chunk.get("idioma") or ""),
        str(chunk.get("fonte") or ""),
        str(chunk.get("autores") or ""),
        str(chunk.get("revista") or ""),
        str(chunk.get("versao_chunker") or ""),
        meta_json,
        formatar_vetor(embedding),
    )


def copiar_chunks_pg(
    conexao: psycopg.Connection,
    versao: str,
    chunks: list[dict],
    embeddings: list[list[float]],
    *,
    sobrescrever: bool = False,
) -> int:
    """Grava os chunks da versão em `rag.chunks` usando `COPY ... FROM STDIN` numa única transação."""
    if len(chunks) != len(embeddings):
        raise ErroRagPg(
            f"quantidade de embeddings ({len(embeddings)}) difere da de chunks ({len(chunks)})"
        )
    if not chunks:
        raise ErroRagPg(f"nenhum chunk para gravar na versão {versao!r}")

    ativa = ler_publicacao_ativa(conexao)
    ja_existe = versao_existe_pg(conexao, versao)
    if ja_existe:
        if ativa and ativa["versao"] == versao:
            raise ErroRagPg(
                f"versão {versao!r} é a versão ativa; publique outra versão ou faça rollback antes de sobrescrever"
            )
        if not sobrescrever:
            raise ErroRagPg(
                f"versão {versao!r} já existe em rag.chunks; use sobrescrever=True para recriar"
            )

    colunas_sql = ", ".join(COLUNAS_COPY)
    with conexao.transaction():
        if ja_existe and sobrescrever:
            conexao.execute("DELETE FROM rag.chunks WHERE versao_publicacao = %s", (versao,))
        with conexao.cursor() as cur:
            with cur.copy(f"COPY rag.chunks ({colunas_sql}) FROM STDIN") as copy:
                for chunk, vetor in zip(chunks, embeddings):
                    copy.write_row(linha_copy_chunk(versao, chunk, vetor))
    return len(chunks)


def _retrato_para_rollback(estado: dict) -> dict:
    """Tudo o que descreve a versão ativa, para o rollback devolver os metadados certos (não só versão e tau)."""
    return {
        "versao": estado["versao"],
        "colecao": estado["colecao"],
        "embedding_model": estado.get("embedding_model"),
        "tau": estado.get("tau"),
        "chunk_size": estado.get("chunk_size"),
        "chunk_overlap": estado.get("chunk_overlap"),
        "versao_chunker": estado.get("versao_chunker"),
        "total_docs": estado.get("total_docs"),
        "portao": estado.get("portao"),
        "publicado_em": estado.get("publicado_em"),
    }


def ativar_publicacao_pg(
    conexao: psycopg.Connection,
    *,
    versao: str,
    colecao: str,
    manifesto: dict,
    total_chunks_gravados: int,
    tau: float | None = None,
    portao: dict | None = None,
) -> dict:
    """Ativa atomicamente a versão em `rag.publicacao_ativa`, preservando a anterior para rollback."""
    if not versao_existe_pg(conexao, versao):
        raise ErroRagPg(f"versão {versao!r} não encontrada em rag.chunks; nada foi ativado")

    atual = ler_publicacao_ativa(conexao)
    agora = datetime.now(timezone.utc)
    anterior = None
    historico: list[dict] = []

    if atual:
        historico = list(atual.get("historico") or [])
        if atual["versao"] != versao:
            anterior = _retrato_para_rollback(atual)
            historico.append({**anterior, "substituida_em": agora.isoformat()})

    tau_final = float(tau) if tau is not None else (
        float(manifesto["tau"]) if manifesto.get("tau") not in (None, "") else None
    )
    modelo = str(manifesto.get("embedding_model") or "bge-m3")
    chunk_size = int(float(manifesto.get("chunk_size") or 0))
    chunk_overlap = int(float(manifesto.get("chunk_overlap") or 0))
    versao_chunker = str(manifesto.get("versao_chunker") or "")
    total_docs = int(float(manifesto.get("total_docs_publicados") or 0))

    with conexao.transaction():
        conexao.execute(
            """
            INSERT INTO rag.publicacao_ativa (
                id, versao_publicacao, colecao, embedding_model, metrica_distancia, tau,
                chunk_size, chunk_overlap, versao_chunker, total_docs, total_chunks,
                portao, anterior, historico, publicado_em, atualizado_em
            )
            VALUES (1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                versao_publicacao = EXCLUDED.versao_publicacao,
                colecao           = EXCLUDED.colecao,
                embedding_model   = EXCLUDED.embedding_model,
                metrica_distancia = EXCLUDED.metrica_distancia,
                tau               = EXCLUDED.tau,
                chunk_size        = EXCLUDED.chunk_size,
                chunk_overlap     = EXCLUDED.chunk_overlap,
                versao_chunker    = EXCLUDED.versao_chunker,
                total_docs        = EXCLUDED.total_docs,
                total_chunks      = EXCLUDED.total_chunks,
                portao            = EXCLUDED.portao,
                anterior          = EXCLUDED.anterior,
                historico         = EXCLUDED.historico,
                publicado_em      = EXCLUDED.publicado_em,
                atualizado_em     = EXCLUDED.atualizado_em
            """,
            (
                versao, colecao, modelo, METRICA_DISTANCIA, tau_final,
                chunk_size, chunk_overlap, versao_chunker, total_docs, int(total_chunks_gravados),
                json.dumps(portao, ensure_ascii=False) if portao is not None else None,
                json.dumps(anterior, ensure_ascii=False) if anterior is not None else None,
                json.dumps(historico[-20:], ensure_ascii=False),
                agora, agora,
            ),
        )
    estado = ler_publicacao_ativa(conexao)
    assert estado is not None
    return estado


def rollback_pg(conexao: psycopg.Connection) -> dict:
    """Volta `rag.publicacao_ativa` para a versão anterior com um `UPDATE` atômico (sem apagar chunks)."""
    atual = ler_publicacao_ativa(conexao)
    if not atual:
        raise ErroRagPg("nenhuma publicação registrada em rag.publicacao_ativa")
    anterior = atual.get("anterior")
    if not isinstance(anterior, dict) or not anterior.get("versao"):
        raise ErroRagPg("não há versão anterior registrada para rollback")

    versao_alvo = str(anterior["versao"])
    colecao_alvo = str(anterior.get("colecao") or f"artigos_{versao_alvo}")
    if not versao_existe_pg(conexao, versao_alvo):
        raise ErroRagPg(
            f"versão anterior {versao_alvo!r} não existe mais em rag.chunks; rollback abortado"
        )

    agora = datetime.now(timezone.utc)
    nova_anterior = _retrato_para_rollback(atual)

    def do_alvo(campo: str, padrao):
        # Registros antigos de `anterior` não tinham todos os campos: nesse caso mantém o valor atual
        return anterior[campo] if anterior.get(campo) is not None else padrao
    historico = list(atual.get("historico") or [])
    historico.append({
        "acao": "rollback",
        "de": atual["versao"],
        "para": versao_alvo,
        "em": agora.isoformat(),
    })

    total_alvo_row = conexao.execute(
        "SELECT count(*) FROM rag.chunks WHERE versao_publicacao = %s",
        (versao_alvo,),
    ).fetchone()
    total_alvo = int(total_alvo_row[0]) if total_alvo_row else 0

    with conexao.transaction():
        conexao.execute(
            """
            UPDATE rag.publicacao_ativa
               SET versao_publicacao = %s,
                   colecao           = %s,
                   embedding_model   = %s,
                   tau               = %s,
                   chunk_size        = %s,
                   chunk_overlap     = %s,
                   versao_chunker    = %s,
                   total_docs        = %s,
                   total_chunks      = %s,
                   portao            = %s::jsonb,
                   publicado_em      = %s,
                   anterior          = %s::jsonb,
                   historico         = %s::jsonb,
                   atualizado_em     = %s
             WHERE id = 1
            """,
            (
                versao_alvo,
                colecao_alvo,
                anterior.get("embedding_model") or atual.get("embedding_model") or "bge-m3",
                do_alvo("tau", atual.get("tau")),
                int(do_alvo("chunk_size", atual.get("chunk_size") or 0)),
                int(do_alvo("chunk_overlap", atual.get("chunk_overlap") or 0)),
                str(do_alvo("versao_chunker", atual.get("versao_chunker") or "")),
                int(do_alvo("total_docs", atual.get("total_docs") or 0)),
                total_alvo,
                json.dumps(anterior["portao"], ensure_ascii=False) if "portao" in anterior and anterior["portao"] is not None else None,
                do_alvo("publicado_em", atual.get("publicado_em")),
                json.dumps(nova_anterior, ensure_ascii=False),
                json.dumps(historico[-20:], ensure_ascii=False),
                agora,
            ),
        )
    estado = ler_publicacao_ativa(conexao)
    assert estado is not None
    return estado


def _ajustar_busca_hnsw(conexao: psycopg.Connection) -> None:
    """Configura parâmetros de busca HNSW na transação atual (com fallback se a versão não tiver iterative_scan)."""
    conexao.execute("SET LOCAL hnsw.ef_search = 100")
    try:
        conexao.execute("SAVEPOINT sp_hnsw_iter")
        conexao.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        conexao.execute("RELEASE SAVEPOINT sp_hnsw_iter")
    except psycopg.Error:
        conexao.execute("ROLLBACK TO SAVEPOINT sp_hnsw_iter")


def busca_pgvector(
    conexao: psycopg.Connection,
    versao: str,
    embedder: Callable[[list[str]], list[list[float]]],
) -> modulo_portao.Busca:
    """Busca no pgvector com a mesma escala de distância L2 ao quadrado usada pela API."""

    def buscar(perguntas: list[str], k: int) -> list[list[tuple[str | None, float]]]:
        vetores = embedder(perguntas)
        saida: list[list[tuple[str | None, float]]] = []
        with conexao.transaction():
            _ajustar_busca_hnsw(conexao)
            for vetor in vetores:
                v_lit = formatar_vetor(vetor)
                linhas = conexao.execute(
                    """
                    SELECT NULLIF(tema, '') AS tema,
                           power(embedding <-> %s::vector, 2) AS distancia
                      FROM rag.chunks
                     WHERE versao_publicacao = %s
                     ORDER BY embedding <-> %s::vector
                     LIMIT %s
                    """,
                    (v_lit, versao, v_lit, int(k)),
                ).fetchall()
                saida.append([(tema, float(dist)) for tema, dist in linhas])
        return saida

    return buscar
