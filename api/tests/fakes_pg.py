"""Conexões Postgres + pgvector em memória para testes unitários offline (sem Docker/ChromaDB)."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import math


class _ResultadoPgFake:
    def __init__(self, linhas: list[tuple] | None = None, rowcount: int = 0):
        self._linhas = list(linhas or [])
        self.rowcount = rowcount

    def fetchone(self):
        return self._linhas[0] if self._linhas else None

    def fetchall(self):
        return list(self._linhas)


class ConexaoMateriaisPgFake:
    """Simula `app.documentos`, `app.documento_materiais`, `app.material_trechos`, trigger, CASCADE e RLS."""

    def __init__(self):
        self.documentos: dict[tuple[str, str], dict] = {}
        self.vinculos: dict[tuple[str, str], str] = {}  # (estudante_id, material_id) -> documento_id
        self.trechos: dict[tuple[str, str, int, int], dict] = {}
        self.rls_atual: str | None = None
        self.rls_historico: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    @contextmanager
    def transaction(self):
        try:
            yield
        finally:
            self.rls_atual = None

    def _exigir_rls(self, estudante_id: str) -> None:
        assert self.rls_atual == estudante_id, (
            f"RLS não configurado para {estudante_id!r} (atual={self.rls_atual!r})"
        )

    def _apagar_documento_cascata(self, estudante_id: str, documento_id: str) -> int:
        chave = (estudante_id, documento_id)
        if chave not in self.documentos:
            return 0
        del self.documentos[chave]
        for k in [k for k in self.trechos if k[0] == estudante_id and k[1] == documento_id]:
            del self.trechos[k]
        for k in [k for k, d in self.vinculos.items() if k[0] == estudante_id and d == documento_id]:
            del self.vinculos[k]
        return 1

    def _disparar_trigger_orfaos(self, estudante_id: str, docs_afetados: set[str]) -> None:
        for doc_id in docs_afetados:
            ainda_tem = any(
                est == estudante_id and d == doc_id for (est, _), d in self.vinculos.items()
            )
            if not ainda_tem:
                self._apagar_documento_cascata(estudante_id, doc_id)

    def execute(self, sql: str, params=None):
        norm = " ".join(sql.split())
        if "set_config('app.estudante_id'" in norm:
            self.rls_atual = params[0]
            self.rls_historico.append(params[0])
            return _ResultadoPgFake([(params[0],)])

        if norm.startswith("INSERT INTO app.documentos"):
            est, doc_id, arq, sha = params
            self._exigir_rls(est)
            self.documentos[(est, doc_id)] = {
                "arquivo": arq,
                "sha256": sha,
                "criado_em": datetime.now(timezone.utc).isoformat(),
            }
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("DELETE FROM app.material_trechos"):
            est, doc_id = params
            self._exigir_rls(est)
            chaves = [k for k in self.trechos if k[0] == est and k[1] == doc_id]
            for k in chaves:
                del self.trechos[k]
            return _ResultadoPgFake(rowcount=len(chaves))

        if norm.startswith("INSERT INTO app.material_trechos"):
            est, doc_id, pag, cid, arq, texto, vec_lit = params
            self._exigir_rls(est)
            assert (est, doc_id) in self.documentos  # integridade referencial FK
            self.trechos[(est, doc_id, int(pag), int(cid))] = {
                "estudante_id": est,
                "documento_id": doc_id,
                "pagina": int(pag),
                "chunk_id": int(cid),
                "arquivo": arq,
                "texto": texto,
                "embedding": json.loads(vec_lit),
            }
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("INSERT INTO app.documento_materiais"):
            est, mid, doc_id = params
            self._exigir_rls(est)
            assert (est, doc_id) in self.documentos
            self.vinculos[(est, mid)] = doc_id
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("DELETE FROM app.documento_materiais"):
            est = params[0]
            self._exigir_rls(est)
            if "AND material_id = %s AND documento_id <> %s" in norm:
                mid, doc_novo = params[1], params[2]
                doc = self.vinculos.get((est, mid))
                if doc is None or doc == doc_novo:
                    return _ResultadoPgFake(rowcount=0)
                del self.vinculos[(est, mid)]
                self._disparar_trigger_orfaos(est, {doc})
                return _ResultadoPgFake(rowcount=1)
            if "AND material_id = %s" in norm:
                mid = params[1]
                doc = self.vinculos.pop((est, mid), None)
                if doc is not None:
                    self._disparar_trigger_orfaos(est, {doc})
                    return _ResultadoPgFake(rowcount=1)
                return _ResultadoPgFake(rowcount=0)
            if "AND NOT (material_id = ANY(%s))" in norm:
                manter = set(params[1])
                remover = [k for k in self.vinculos if k[0] == est and k[1] not in manter]
            else:
                remover = [k for k in self.vinculos if k[0] == est]
            docs = {self.vinculos.pop(k) for k in remover}
            self._disparar_trigger_orfaos(est, docs)
            return _ResultadoPgFake(rowcount=len(remover))

        if norm.startswith("DELETE FROM app.documentos"):
            est = params[0]
            self._exigir_rls(est)
            if "AND documento_id = %s" in norm:
                apagados = self._apagar_documento_cascata(est, params[1])
            else:
                docs = [d for (e, d) in list(self.documentos) if e == est]
                apagados = sum(self._apagar_documento_cascata(est, d) for d in docs)
            return _ResultadoPgFake(rowcount=apagados)

        if norm.startswith("SELECT count(*) FROM app.material_trechos"):
            est = params[0]
            self._exigir_rls(est)
            if "AND documento_id = %s" in norm:
                doc_id = params[1]
                total = sum(1 for k in self.trechos if k[0] == est and k[1] == doc_id)
            else:
                total = sum(1 for k in self.trechos if k[0] == est)
            return _ResultadoPgFake([(total,)])

        if norm.startswith("SELECT documento_id FROM app.documentos"):
            est = params[0]
            self._exigir_rls(est)
            docs = sorted(d for (e, d) in self.documentos if e == est)
            return _ResultadoPgFake([(d,) for d in docs])

        if "FROM app.documentos d" in norm:
            est = params[0]
            self._exigir_rls(est)
            itens = []
            for (e, doc_id), meta in self.documentos.items():
                if e != est:
                    continue
                mats = sorted(mid for (ve, mid), vd in self.vinculos.items() if ve == est and vd == doc_id)
                n_trechos = sum(1 for k in self.trechos if k[0] == est and k[1] == doc_id)
                itens.append((doc_id, meta["arquivo"], meta["sha256"], meta.get("criado_em"), mats, n_trechos))
            itens.sort(key=lambda r: (r[3] or "", r[0]))
            itens.reverse()
            return _ResultadoPgFake(itens)

        if "power(embedding <-> %s::vector, 2)" in norm:
            q_vec = json.loads(params[0])
            est = params[1]
            k = int(params[3])
            self._exigir_rls(est)
            linhas = []
            for item in self.trechos.values():
                if item["estudante_id"] != est:
                    continue
                d_euclid = math.sqrt(sum((a - b) ** 2 for a, b in zip(q_vec, item["embedding"])))
                linhas.append(
                    (
                        item["documento_id"],
                        item["pagina"],
                        item["chunk_id"],
                        item["arquivo"],
                        item["texto"],
                        d_euclid**2,
                    )
                )
            linhas.sort(key=lambda r: r[-1])
            return _ResultadoPgFake(linhas[:k])

        return _ResultadoPgFake()


class _CopyRagFake:
    def __init__(self, destino: dict[tuple[str, str], dict]):
        self._destino = destino

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def write_row(self, row: tuple) -> None:
        (
            versao, chunk_id, sha, artigo_id, secao_id, secao, pagina, ordem_chunk, texto,
            licenca, tema, titulo, ano, doi, url, idioma, fonte, autores, revista,
            versao_chunker, metadados, vec_lit,
        ) = row
        self._destino[(versao, chunk_id)] = {
            "versao_publicacao": versao,
            "chunk_id": chunk_id,
            "content_sha256": sha,
            "artigo_id": artigo_id,
            "secao_id": secao_id,
            "secao": secao,
            "pagina": int(pagina),
            "ordem_chunk": int(ordem_chunk),
            "texto": texto,
            "licenca": licenca,
            "tema": tema,
            "titulo": titulo,
            "ano": int(ano),
            "doi": doi,
            "url": url,
            "idioma": idioma,
            "fonte": fonte,
            "autores": autores,
            "revista": revista,
            "versao_chunker": versao_chunker,
            "metadados": metadados,
            "embedding": json.loads(vec_lit),
        }


class _CursorRagFake:
    def __init__(self, conn: ConexaoRagPgFake):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def copy(self, _sql: str):
        return _CopyRagFake(self._conn.chunks)


class ConexaoRagPgFake:
    """Conexão fake em memória para validar `repository.py`, `indice.py` e `ingestao/rag_pg.py` sem Docker."""

    def __init__(self):
        self.chunks: dict[tuple[str, str], dict] = {}
        self.ativa: tuple | None = None
        self.comandos: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    @contextmanager
    def transaction(self):
        yield

    def cursor(self):
        return _CursorRagFake(self)

    def execute(self, sql: str, params=None):
        self.comandos.append(sql.strip())
        norm = " ".join(sql.split())

        if "SELECT EXISTS (SELECT 1 FROM rag.chunks" in norm:
            versao = params[0]
            return _ResultadoPgFake([(any(k[0] == versao for k in self.chunks),)])

        if "SELECT versao_publicacao FROM rag.publicacao_ativa" in norm:
            return _ResultadoPgFake([(self.ativa[0],)] if self.ativa else [])

        if "FROM rag.publicacao_ativa" in norm:
            if not self.ativa:
                return _ResultadoPgFake([])
            if "atualizado_em" in norm:
                row = self.ativa if len(self.ativa) == 15 else (*self.ativa, self.ativa[-1])
                return _ResultadoPgFake([row])
            return _ResultadoPgFake([self.ativa[:14]])

        if norm.startswith("INSERT INTO rag.publicacao_ativa"):
            if len(params) == 15:
                (
                    versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                    versao_chunker, total_docs, total_chunks, portao, anterior, historico,
                    pub_em, atu_em,
                ) = params
                self.ativa = (
                    versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                    versao_chunker, total_docs, total_chunks, portao, anterior, historico,
                    pub_em, atu_em,
                )
            else:
                (
                    versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                    versao_chunker, total_docs, total_chunks, pub_em, atu_em,
                ) = params
                self.ativa = (
                    versao, colecao, modelo, metrica, tau, chunk_size, chunk_overlap,
                    versao_chunker, total_docs, total_chunks, None, None, "[]", pub_em, atu_em,
                )
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("UPDATE rag.publicacao_ativa"):
            assert self.ativa is not None
            (versao, colecao, modelo, tau, chunk_size, chunk_overlap, versao_chunker, total_docs,
             total_chunks, portao, pub_em, anterior, historico, atu_em) = params
            self.ativa = (
                versao, colecao, modelo, self.ativa[3], tau, chunk_size, chunk_overlap,
                versao_chunker, total_docs, total_chunks, portao, anterior,
                historico, pub_em, atu_em,
            )
            return _ResultadoPgFake(rowcount=1)

        if norm.startswith("DELETE FROM rag.chunks"):
            versao = params[0]
            if len(params) == 2:
                ids_validos = set(params[1])
                remover = [k for k in self.chunks if k[0] == versao and k[1] not in ids_validos]
            else:
                remover = [k for k in self.chunks if k[0] == versao]
            for k in remover:
                del self.chunks[k]
            return _ResultadoPgFake(rowcount=len(remover))

        if norm.startswith("INSERT INTO rag.chunks"):
            versao, chunk_id, sha, artigo_id, ordem, texto, meta_j, vec_j = params
            self.chunks[(versao, chunk_id)] = {
                "versao_publicacao": versao,
                "chunk_id": chunk_id,
                "content_sha256": sha,
                "artigo_id": artigo_id,
                "secao_id": "",
                "secao": "",
                "pagina": 0,
                "ordem_chunk": ordem,
                "texto": texto,
                "licenca": "",
                "tema": "",
                "titulo": "",
                "ano": 0,
                "doi": "",
                "url": "",
                "idioma": "",
                "fonte": "",
                "autores": "",
                "revista": "",
                "versao_chunker": "",
                "metadados": meta_j,
                "embedding": json.loads(vec_j),
            }
            return _ResultadoPgFake(rowcount=1)

        if "SELECT count(*) FROM rag.chunks" in norm:
            versao = params[0]
            total = sum(1 for k in self.chunks if k[0] == versao)
            return _ResultadoPgFake([(total,)])

        if "power(embedding <-> %s::vector, 2)" in norm:
            q_vec = json.loads(params[0])
            versao = params[1]
            k = int(params[3])
            linhas = []
            for item in self.chunks.values():
                if item["versao_publicacao"] != versao:
                    continue
                d_euclid = math.sqrt(sum((a - b) ** 2 for a, b in zip(q_vec, item["embedding"])))
                dist_sq = d_euclid**2
                linhas.append(
                    (
                        item["chunk_id"],
                        item["versao_publicacao"],
                        item["content_sha256"],
                        item["artigo_id"],
                        item["secao_id"],
                        item["secao"],
                        item["pagina"],
                        item["ordem_chunk"],
                        item["texto"],
                        item["licenca"],
                        item["tema"],
                        item["titulo"],
                        item["ano"],
                        item["doi"],
                        item["url"],
                        item["idioma"],
                        item["fonte"],
                        item["autores"],
                        item["revista"],
                        item["versao_chunker"],
                        item["metadados"],
                        dist_sq,
                    )
                )
            linhas.sort(key=lambda row: row[-1])
            return _ResultadoPgFake(linhas[:k])

        return _ResultadoPgFake()
