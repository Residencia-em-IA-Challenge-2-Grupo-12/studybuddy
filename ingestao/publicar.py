"""Publicação versionada da camada Ouro (Databricks) para o índice local ChromaDB e rollback atômico.

Lê a versão aprovada em `studybuddy.gold.manifestos` e `studybuddy.gold.chunks`, grava os chunks com embeddings
em uma coleção nova do Chroma (sem tocar na coleção ativa) e atualiza atomicamente `<chroma_dir>/ativa.json`.
O rollback apenas aponta `<chroma_dir>/ativa.json` de volta para a coleção anterior, sem reiniciar os dados.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
from typing import Callable

import httpx

from ingestao import dados
from ingestao import mlflow_dbx
from ingestao import portao as modulo_portao
from ingestao.databricks import Databricks

TABELA_PORTAO = "gold.portao_recuperacao"  # portão de recuperação ([7.5]), uma linha por avaliação
DIMENSAO_EMBEDDING = 1024

ARQUIVO_ATIVA = "ativa.json"
COLECAO_LEGADA = "residencia_ia_semana2"
_VERSAO_RE = re.compile(r"^[\w.-]+$")
_COLECAO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,61}[A-Za-z0-9]$")


class ErroPublicacao(Exception):
    """Falha de validação, portão, escrita de coleção ou rollback na publicação."""


def _validar_versao(versao: str) -> str:
    limpa = versao.strip()
    if not _VERSAO_RE.fullmatch(limpa):
        raise ErroPublicacao(f"versão inválida: {versao!r}")
    return limpa


def _validar_colecao(nome: str) -> str:
    limpo = nome.strip()
    if not _COLECAO_RE.fullmatch(limpo):
        raise ErroPublicacao(f"nome de coleção Chroma inválido: {nome!r}")
    return limpo


def caminho_ativa(chroma_dir: Path) -> Path:
    return chroma_dir / ARQUIVO_ATIVA


def ler_ativa(chroma_dir: Path) -> dict | None:
    """Lê o ponteiro atômico `<chroma_dir>/ativa.json`, ou None se ainda não houver publicação."""
    arq = caminho_ativa(chroma_dir)
    if not arq.is_file():
        return None
    try:
        return json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError) as erro:
        raise ErroPublicacao(f"ponteiro inválido em {arq}: {erro}") from erro


def gravar_ativa_atomica(chroma_dir: Path, estado: dict) -> Path:
    """Grava `<chroma_dir>/ativa.json` via arquivo temporário + os.replace (troca atômica)."""
    chroma_dir.mkdir(parents=True, exist_ok=True)
    destino = caminho_ativa(chroma_dir)
    temporario = chroma_dir / f".{ARQUIVO_ATIVA}.{os.getpid()}.tmp"
    temporario.write_text(json.dumps(estado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporario, destino)
    return destino


def _bool_sql(valor) -> bool:
    if isinstance(valor, bool):
        return valor
    return str(valor or "").strip().lower() in {"true", "1", "t", "yes"}


def _float_opcional(valor) -> float | None:
    if valor is None or str(valor).strip() == "":
        return None
    return float(valor)


def _int_opcional(valor, padrao: int = 0) -> int:
    if valor is None or str(valor).strip() == "":
        return padrao
    return int(float(valor))


def obter_manifesto_aprovado(dbx: Databricks, versao: str | None = None) -> dict:
    """Busca o manifesto na camada Ouro e bloqueia se não tiver passado no portão `silver -> gold`."""
    tabela = f"`{dbx.catalogo}`.gold.manifestos"
    if versao:
        v = _validar_versao(versao)
        sql = (
            "SELECT versao_publicacao, embedding_model, chunk_size, chunk_overlap, versao_chunker, "
            "tau, metricas_avaliacao_json, aprovado_portao, motivo_bloqueio, "
            "total_docs_avaliados, total_docs_publicados, total_chunks_publicados, publicado_em "
            f"FROM {tabela} WHERE versao_publicacao = '{v}' LIMIT 1"
        )
    else:
        sql = (
            "SELECT versao_publicacao, embedding_model, chunk_size, chunk_overlap, versao_chunker, "
            "tau, metricas_avaliacao_json, aprovado_portao, motivo_bloqueio, "
            "total_docs_avaliados, total_docs_publicados, total_chunks_publicados, publicado_em "
            f"FROM {tabela} ORDER BY publicado_em DESC LIMIT 1"
        )

    linhas = dados.consultar(dbx, sql)
    if not linhas:
        alvo = f"versão {versao!r}" if versao else "nenhuma versão"
        raise ErroPublicacao(f"manifesto não encontrado em {tabela} ({alvo})")

    manifesto = linhas[0]
    if not _bool_sql(manifesto.get("aprovado_portao")):
        motivo = manifesto.get("motivo_bloqueio") or "aprovado_portao=false"
        raise ErroPublicacao(
            f"versão {manifesto['versao_publicacao']!r} não passou no portão da ouro ({motivo}); publicação bloqueada"
        )
    return manifesto


def baixar_chunks_ouro(dbx: Databricks, versao: str, limite: int | None = None) -> list[dict]:
    """Lê os chunks da versão aprovada em `studybuddy.gold.chunks`."""
    v = _validar_versao(versao)
    tabela = f"`{dbx.catalogo}`.gold.chunks"
    clausula_limite = f" LIMIT {int(limite)}" if limite and int(limite) > 0 else ""
    sql = (
        "SELECT chunk_id, versao_publicacao, content_sha256, artigo_id, secao_id, secao, "
        "pagina, ordem_chunk, texto, licenca, tema, titulo, ano, doi, source_url, idioma, fonte, versao_chunker, embedding "
        f"FROM {tabela} WHERE versao_publicacao = '{v}' "
        f"ORDER BY content_sha256, ordem_chunk{clausula_limite}"
    )
    linhas = dados.consultar(dbx, sql, links_externos=True)
    if not linhas:
        raise ErroPublicacao(f"nenhum chunk encontrado em {tabela} para a versão {v!r}")

    normalizados: list[dict] = []
    for linha in linhas:
        sha = str(linha.get("content_sha256") or "").strip()
        artigo_id = (linha.get("artigo_id") or "").strip() or f"artigo_{sha[:12]}"
        emb_bruto = linha.get("embedding")
        embedding = None
        if isinstance(emb_bruto, list) and emb_bruto:
            embedding = [float(x) for x in emb_bruto]
        elif isinstance(emb_bruto, str) and emb_bruto.strip().startswith("["):
            try:
                lista = json.loads(emb_bruto)
                if isinstance(lista, list) and lista:
                    embedding = [float(x) for x in lista]
            except ValueError:
                embedding = None

        normalizados.append({
            "chunk_id": str(linha["chunk_id"]),
            "versao_publicacao": str(linha.get("versao_publicacao") or v),
            "content_sha256": sha,
            "artigo_id": artigo_id,
            "secao_id": str(linha.get("secao_id") or ""),
            "secao": str(linha.get("secao") or ""),
            "pagina": _int_opcional(linha.get("pagina"), 0),
            "ordem_chunk": _int_opcional(linha.get("ordem_chunk"), 0),
            "texto": str(linha.get("texto") or ""),
            "licenca": str(linha.get("licenca") or ""),
            "tema": str(linha.get("tema") or ""),
            "titulo": str(linha.get("titulo") or ""),
            "ano": _int_opcional(linha.get("ano"), 0),
            "doi": str(linha.get("doi") or ""),
            "url": str(linha.get("source_url") or ""),
            "idioma": str(linha.get("idioma") or ""),
            "fonte": str(linha.get("fonte") or ""),
            "versao_chunker": str(linha.get("versao_chunker") or ""),
            "embedding": embedding,
        })
    return normalizados


def gerar_embeddings_ollama(
    cliente: httpx.Client,
    base_url: str,
    modelo: str,
    textos: list[str],
    lote: int = 32,
) -> list[list[float]]:
    """Calcula embeddings via `/api/embed` do Ollama local em lotes."""
    url = base_url.rstrip("/") + "/api/embed"
    vetores: list[list[float]] = []
    for i in range(0, len(textos), lote):
        try:
            resp = cliente.post(url, json={"model": modelo, "input": textos[i:i + lote]})
            resp.raise_for_status()
        except httpx.HTTPError as erro:
            raise ErroPublicacao(f"Ollama ({modelo}) indisponível em {url}: {erro}") from erro
        dados_resp = resp.json()
        vetores.extend(dados_resp["embeddings"])
    return vetores


def consultar_versao_modelo_ollama(cliente: httpx.Client, base_url: str, modelo: str) -> str | None:
    """Identifica o nome completo e o digest curto do modelo no Ollama (ex.: `bge-m3:latest@790764642607`)."""
    url = base_url.rstrip("/") + "/api/tags"
    try:
        resp = cliente.get(url)
        resp.raise_for_status()
        modelos = resp.json().get("models") or []
    except (httpx.HTTPError, ValueError):
        return None
    candidatos = {modelo, f"{modelo}:latest"} if ":" not in modelo else {modelo}
    for item in modelos:
        nome = str(item.get("name") or "")
        if nome in candidatos:
            digest = str(item.get("digest") or "").strip()
            return f"{nome}@{digest[:12]}" if digest else nome
    return None


def _validar_vetores(vetores: list[list[float]], esperado: int, dimensao: int) -> list[list[float]]:
    if len(vetores) != esperado:
        raise ErroPublicacao(f"quantidade de embeddings ({len(vetores)}) difere da de chunks ({esperado})")
    validados: list[list[float]] = []
    for idx, vetor in enumerate(vetores):
        if dimensao > 0 and len(vetor) != dimensao:
            raise ErroPublicacao(
                f"embedding #{idx} tem dimensão {len(vetor)}, esperado {dimensao}"
            )
        floats = [float(x) for x in vetor]
        if any(not math.isfinite(x) for x in floats):
            raise ErroPublicacao(f"embedding #{idx} contém valor não finito")
        validados.append(floats)
    return validados


def registrar_embedding_manifesto(
    dbx: Databricks,
    manifesto: dict,
    *,
    modelo: str,
    versao_modelo: str | None,
    dimensao: int,
    total_com_embedding: int,
    total_chunks: int,
) -> dict:
    """Atualiza `embedding_model` e grava metadados da geração em `gold.manifestos.metricas_avaliacao_json`."""
    versao = _validar_versao(str(manifesto["versao_publicacao"]))
    bruto = manifesto.get("metricas_avaliacao_json")
    try:
        metricas = json.loads(bruto) if isinstance(bruto, str) and bruto.strip() else {}
        if not isinstance(metricas, dict):
            metricas = {}
    except ValueError:
        metricas = {}

    registro = {
        "modelo": modelo,
        "versao_modelo": versao_modelo or modelo,
        "dimensao": dimensao,
        "metrica_distancia": "l2_quadrado",
        "tau_euclidiano": round(math.sqrt(float(manifesto["tau"])), 4)
        if manifesto.get("tau") not in (None, "") else None,
        "total_com_embedding": total_com_embedding,
        "total_chunks": total_chunks,
        "gerado_em": datetime.now(timezone.utc).isoformat(),
    }
    metricas["embedding_gerado"] = registro
    tabela = f"`{dbx.catalogo}`.gold.manifestos"
    dbx.sql(
        f"UPDATE {tabela} "
        f"SET embedding_model = {_sql_texto(modelo)}, "
        f"metricas_avaliacao_json = {_sql_texto(json.dumps(metricas, ensure_ascii=False))} "
        f"WHERE versao_publicacao = {_sql_texto(versao)}"
    )
    return registro


def embutir_ouro(
    dbx: Databricks,
    *,
    versao: str | None = None,
    modelo: str | None = None,
    dimensao_esperada: int = DIMENSAO_EMBEDDING,
    lote_ollama: int = 32,
    lote_merge: int = 500,
    recalcular: bool = False,
    limite: int | None = None,
    ollama_base_url: str = "http://localhost:11434",
    ollama_timeout: float = 120.0,
    embedder: Callable[[list[str], str], list[list[float]]] | None = None,
    versao_modelo: str | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    """Gera embeddings para os chunks sem vetor em `gold.chunks`, grava em lote via MERGE e registra no manifesto."""
    manifesto = obter_manifesto_aprovado(dbx, versao)
    versao_real = str(manifesto["versao_publicacao"])
    modelo_emb = str(modelo or manifesto.get("embedding_model") or "bge-m3").strip()
    tabela = f"`{dbx.catalogo}`.gold.chunks"

    filtro = "" if recalcular else " AND (embedding IS NULL OR size(embedding) = 0)"
    clausula_limite = f" LIMIT {int(limite)}" if limite and int(limite) > 0 else ""
    sql_pendentes = (
        "SELECT chunk_id, texto "
        f"FROM {tabela} WHERE versao_publicacao = '{versao_real}'{filtro} "
        f"ORDER BY content_sha256, ordem_chunk{clausula_limite}"
    )
    pendentes = dados.consultar(dbx, sql_pendentes, links_externos=True)
    log(
        f"embutir: versão {versao_real!r}, modelo={modelo_emb}, "
        f"{len(pendentes)} chunk(s) pendente(s) (recalcular={recalcular})"
    )

    versao_resolvida = versao_modelo
    gravados = 0
    dimensao_real = dimensao_esperada

    def _processar(cli_ollama: httpx.Client | None) -> None:
        nonlocal versao_resolvida, gravados, dimensao_real
        if versao_resolvida is None and cli_ollama is not None:
            versao_resolvida = consultar_versao_modelo_ollama(cli_ollama, ollama_base_url, modelo_emb)
        for inicio in range(0, len(pendentes), lote_merge):
            fatia = pendentes[inicio:inicio + lote_merge]
            textos = [str(c.get("texto") or "") for c in fatia]
            if embedder is not None:
                brutos = embedder(textos, modelo_emb)
            else:
                assert cli_ollama is not None
                brutos = gerar_embeddings_ollama(
                    cli_ollama, ollama_base_url, modelo_emb, textos, lote=lote_ollama
                )
            vetores = _validar_vetores(brutos, len(fatia), dimensao_esperada)
            if vetores:
                dimensao_real = len(vetores[0])
            linhas_merge = [
                {
                    "chunk_id": str(c["chunk_id"]),
                    "versao_publicacao": versao_real,
                    "embedding": vetor,
                }
                for c, vetor in zip(fatia, vetores)
            ]
            dbx.carregar_embeddings_ouro(linhas_merge)
            gravados += len(linhas_merge)
            log(f"embutir: {gravados}/{len(pendentes)} chunks gravados em {dbx.catalogo}.gold.chunks ({versao_real})")

    if embedder is not None:
        _processar(None)
    else:
        with httpx.Client(timeout=ollama_timeout) as cli_ollama:
            _processar(cli_ollama)

    contagem = dados.consultar(
        dbx,
        f"SELECT count(*) AS total, count(embedding) AS com_embedding "
        f"FROM {tabela} WHERE versao_publicacao = '{versao_real}'",
    )
    total_chunks = _int_opcional(contagem[0].get("total"), 0) if contagem else 0
    total_com_embedding = _int_opcional(contagem[0].get("com_embedding"), 0) if contagem else 0

    registro = registrar_embedding_manifesto(
        dbx,
        manifesto,
        modelo=modelo_emb,
        versao_modelo=versao_resolvida,
        dimensao=dimensao_real,
        total_com_embedding=total_com_embedding,
        total_chunks=total_chunks,
    )
    log(
        f"embutir: manifesto {versao_real!r} atualizado "
        f"(modelo={registro['modelo']}, versao={registro['versao_modelo']}, "
        f"com_embedding={total_com_embedding}/{total_chunks})"
    )

    return {
        "versao": versao_real,
        "embedding_model": modelo_emb,
        "versao_modelo": registro["versao_modelo"],
        "dimensao": dimensao_real,
        "pendentes_encontrados": len(pendentes),
        "gravados": gravados,
        "total_chunks": total_chunks,
        "total_com_embedding": total_com_embedding,
        "completo": total_chunks > 0 and total_com_embedding == total_chunks,
    }


def metadados_bronze(dbx: Databricks) -> dict[str, dict]:
    """Autores e revista de cada PDF (pelo hash), que a ouro não traz: vêm da bronze."""
    linhas = dados.consultar(dbx, (
        "SELECT content_sha256, first(autores) AS autores, "
        "first(get_json_object(metadados, '$.revista'), true) AS revista "
        f"FROM {dbx.tabela} GROUP BY content_sha256"
    ))
    resultado = {}
    for linha in linhas:
        try:
            autores = json.loads(linha.get("autores") or "[]")
        except ValueError:
            autores = []
        resultado[linha["content_sha256"]] = {
            "autores": "; ".join(a for a in autores if isinstance(a, str))[:500],
            "revista": (linha.get("revista") or "")[:300],
        }
    return resultado


def metadados_chroma(chunk: dict) -> dict:
    """Metadados gravados em cada chunk no ChromaDB (compatível com formatar_trechos e verificador).

    Além do que a busca e o verificador usam, leva o que a API mostra como referência ([7.1]): título,
    autores, ano, revista, DOI, URL, idioma, licença e tema. Campo vazio fica de fora (o Chroma não aceita None).
    """
    opcionais = {c: chunk.get(c) for c in ("doi", "url", "idioma", "fonte", "autores", "revista")}
    if chunk.get("ano"):
        opcionais["ano"] = int(chunk["ano"])
    return {
        **{c: v for c, v in opcionais.items() if v},
        "source": chunk["artigo_id"],
        "artigo_id": chunk["artigo_id"],
        "doc_id": chunk["content_sha256"],
        "chunk_id": chunk["chunk_id"],
        "secao_id": chunk["secao_id"],
        "secao": chunk["secao"],
        "pagina": int(chunk["pagina"]),
        "licenca": chunk["licenca"],
        "tema": chunk["tema"],
        "titulo": chunk["titulo"][:300],
        "versao_publicacao": chunk["versao_publicacao"],
    }


def _importar_chromadb():
    try:
        import chromadb
    except ImportError as erro:
        raise ErroPublicacao(
            "chromadb não está instalado neste ambiente (rode pelo venv de api/: .\\api\\.venv\\Scripts\\python.exe -m ingestao publicar)"
        ) from erro
    return chromadb


def colecao_existe_no_chroma(chroma_dir: Path, colecao: str) -> bool:
    if not chroma_dir.exists():
        return False
    chromadb = _importar_chromadb()
    cliente = chromadb.PersistentClient(path=str(chroma_dir))
    nomes = {c.name for c in cliente.list_collections()}
    return colecao in nomes


def gravar_colecao_chroma(
    chroma_dir: Path,
    colecao: str,
    chunks: list[dict],
    embeddings: list[list[float]],
    *,
    sobrescrever: bool = False,
    lote: int = 500,
) -> int:
    """Grava os chunks numa coleção nova do ChromaDB local, sem tocar na coleção ativa."""
    nome_colecao = _validar_colecao(colecao)
    if len(chunks) != len(embeddings):
        raise ErroPublicacao(f"quantidade de embeddings ({len(embeddings)}) difere da de chunks ({len(chunks)})")

    ativa_atual = ler_ativa(chroma_dir)
    if ativa_atual and ativa_atual.get("colecao") == nome_colecao:
        raise ErroPublicacao(
            f"a coleção {nome_colecao!r} é a coleção ativa no momento; publique em uma coleção nova"
        )

    chroma_dir.mkdir(parents=True, exist_ok=True)
    chromadb = _importar_chromadb()
    cliente = chromadb.PersistentClient(path=str(chroma_dir))
    existentes = {c.name for c in cliente.list_collections()}
    if nome_colecao in existentes:
        if not sobrescrever:
            raise ErroPublicacao(
                f"coleção {nome_colecao!r} já existe em {chroma_dir}; informe outro nome (--colecao) ou use --sobrescrever"
            )
        cliente.delete_collection(nome_colecao)

    col = cliente.create_collection(name=nome_colecao)
    for i in range(0, len(chunks), lote):
        fatia_chunks = chunks[i:i + lote]
        fatia_embs = embeddings[i:i + lote]
        col.add(
            ids=[c["chunk_id"] for c in fatia_chunks],
            documents=[c["texto"] for c in fatia_chunks],
            embeddings=fatia_embs,
            metadatas=[metadados_chroma(c) for c in fatia_chunks],
        )
    return len(chunks)


def ativar_colecao(
    chroma_dir: Path,
    colecao: str,
    *,
    versao: str,
    manifesto: dict,
    total_chunks_gravados: int,
    colecao_anterior_padrao: str = COLECAO_LEGADA,
    tau: float | None = None,
    portao: dict | None = None,
) -> dict:
    """Troca atomicamente `<chroma_dir>/ativa.json` para a nova coleção, preservando a anterior para rollback."""
    nome_colecao = _validar_colecao(colecao)
    atual = ler_ativa(chroma_dir)
    agora = datetime.now(timezone.utc).isoformat()

    if atual and atual.get("colecao") != nome_colecao:
        anterior = {
            "colecao": atual["colecao"],
            "versao": atual.get("versao"),
            "embedding_model": atual.get("embedding_model"),
            "tau": atual.get("tau"),
            "publicado_em": atual.get("publicado_em"),
        }
        historico = list(atual.get("historico") or [])
    elif not atual:
        anterior = {
            "colecao": colecao_anterior_padrao,
            "versao": "legado",
            "embedding_model": manifesto.get("embedding_model") or "bge-m3",
            "tau": _float_opcional(manifesto.get("tau")),
            "publicado_em": None,
        }
        historico = []
    else:
        anterior = atual.get("anterior")
        historico = list(atual.get("historico") or [])

    entrada = {
        "colecao": nome_colecao,
        "versao": versao,
        "embedding_model": manifesto.get("embedding_model") or "bge-m3",
        "chunk_size": _int_opcional(manifesto.get("chunk_size"), 0),
        "tau": tau if tau is not None else _float_opcional(manifesto.get("tau")),
        "tau_manifesto": _float_opcional(manifesto.get("tau")),
        "total_artigos": _int_opcional(manifesto.get("total_docs_publicados"), 0),
        "total_chunks": total_chunks_gravados,
        "publicado_em": agora,
    }
    historico.append(entrada)

    novo_estado = {
        **entrada,
        **({"portao": portao} if portao is not None else {}),
        "anterior": anterior,
        "historico": historico[-20:],
    }
    gravar_ativa_atomica(chroma_dir, novo_estado)
    return novo_estado


def rollback(
    chroma_dir: Path,
    *,
    verificar_colecao: Callable[[Path, str], bool] | None = None,
) -> dict:
    """Volta `<chroma_dir>/ativa.json` atomicamente para a coleção anterior sem tocar nos dados do Chroma."""
    atual = ler_ativa(chroma_dir)
    if not atual:
        raise ErroPublicacao(f"nenhuma publicação registrada em {caminho_ativa(chroma_dir)}")

    anterior = atual.get("anterior")
    if not anterior or not anterior.get("colecao"):
        raise ErroPublicacao("não há coleção anterior registrada para rollback")

    colecao_alvo = str(anterior["colecao"])
    checar = verificar_colecao or colecao_existe_no_chroma
    if not checar(chroma_dir, colecao_alvo):
        raise ErroPublicacao(f"coleção anterior {colecao_alvo!r} não encontrada em {chroma_dir}")

    agora = datetime.now(timezone.utc).isoformat()
    historico = list(atual.get("historico") or [])
    historico.append({
        "acao": "rollback",
        "de": atual.get("colecao"),
        "para": colecao_alvo,
        "versao": anterior.get("versao"),
        "em": agora,
    })

    novo_estado = {
        "colecao": colecao_alvo,
        "versao": anterior.get("versao"),
        "embedding_model": anterior.get("embedding_model") or atual.get("embedding_model"),
        "tau": anterior.get("tau"),
        "publicado_em": agora,
        "anterior": {
            "colecao": atual["colecao"],
            "versao": atual.get("versao"),
            "embedding_model": atual.get("embedding_model"),
            "tau": atual.get("tau"),
            "publicado_em": atual.get("publicado_em"),
        },
        "historico": historico[-20:],
    }
    gravar_ativa_atomica(chroma_dir, novo_estado)
    return novo_estado


def publicar(
    dbx: Databricks,
    chroma_dir: Path,
    *,
    versao: str | None = None,
    colecao: str | None = None,
    limite: int | None = None,
    ativar: bool = True,
    sobrescrever: bool = False,
    embedder: Callable[[list[str], str], list[list[float]]] | None = None,
    gravador: Callable[[Path, str, list[dict], list[list[float]], bool], int] | None = None,
    ollama_base_url: str = "http://localhost:11434",
    ollama_timeout: float = 120.0,
    portao: bool = True,
    tolerancia: float = modulo_portao.TOLERANCIA_PADRAO,
    gabarito: Path = modulo_portao.GABARITO_PADRAO,
    avaliador: Callable[[Path, str], dict] | None = None,
    verificar_colecao: Callable[[Path, str], bool] | None = None,
    experimento_mlflow: str | None = mlflow_dbx.EXPERIMENTO_PADRAO,
    tabela_portao: str | None = TABELA_PORTAO,
    log: Callable[[str], None] = print,
) -> dict:
    """Orquestra: manifesto aprovado -> chunks -> embeddings -> coleção nova -> portão de regressão -> ativa.

    O portão (`ingestao/portao.py`) compara a coleção nova com a ativa no gabarito; se ela piorar além da
    `tolerancia`, a coleção nova fica gravada mas a ativa não muda (`ativada: false` e os motivos no resumo).
    Cada avaliação do portão vira um run no MLflow do Databricks (`experimento_mlflow`; None desliga).
    """
    manifesto = obter_manifesto_aprovado(dbx, versao)
    versao_real = str(manifesto["versao_publicacao"])
    nome_colecao = _validar_colecao(colecao or f"artigos_{versao_real}")
    modelo_emb = str(manifesto.get("embedding_model") or "bge-m3")

    log(f"publicar: manifesto {versao_real!r} aprovado (embedding={modelo_emb}, tau={manifesto.get('tau')})")
    chunks = baixar_chunks_ouro(dbx, versao_real, limite=limite)
    log(f"publicar: {len(chunks)} chunks baixados da camada ouro ({versao_real})")
    da_bronze = metadados_bronze(dbx)
    for c in chunks:
        c.update(da_bronze.get(c["content_sha256"], {}))

    # Reaproveita embeddings já presentes no gold e só gera no Ollama os que faltarem
    faltantes_idx = [i for i, c in enumerate(chunks) if not c["embedding"]]
    embeddings: list[list[float]] = [c["embedding"] for c in chunks]  # type: ignore[list-item]
    embeddings_do_gold = len(chunks) - len(faltantes_idx)
    embeddings_gerados_local = len(faltantes_idx)
    if not faltantes_idx:
        log(f"publicar: usando {embeddings_do_gold} embeddings já presentes na camada ouro (sem chamar Ollama)")
    else:
        textos_faltantes = [chunks[i]["texto"] for i in faltantes_idx]
        if embedder is not None:
            novos = embedder(textos_faltantes, modelo_emb)
        else:
            with httpx.Client(timeout=ollama_timeout) as cli_ollama:
                novos = gerar_embeddings_ollama(cli_ollama, ollama_base_url, modelo_emb, textos_faltantes)
        if len(novos) != len(faltantes_idx):
            raise ErroPublicacao(
                f"quantidade de embeddings gerados ({len(novos)}) difere dos faltantes ({len(faltantes_idx)})"
            )
        for idx, vetor in zip(faltantes_idx, novos):
            embeddings[idx] = vetor
        log(
            f"publicar: {embeddings_do_gold} embeddings da ouro + "
            f"{embeddings_gerados_local} gerados localmente ({modelo_emb})"
        )

    if gravador is not None:
        gravados = gravador(chroma_dir, nome_colecao, chunks, embeddings, sobrescrever)
    else:
        gravados = gravar_colecao_chroma(chroma_dir, nome_colecao, chunks, embeddings, sobrescrever=sobrescrever)
    log(f"publicar: {gravados} chunks gravados na nova coleção {nome_colecao!r} em {chroma_dir}")

    resultado_portao = None
    if ativar and portao:
        if avaliador is None:
            def avaliador(dir_, col):
                return _avaliar_no_chroma(dir_, col, gabarito, modelo_emb, embedder, ollama_base_url, ollama_timeout)
        resultado_portao = avaliar_portao(chroma_dir, nome_colecao, avaliador, tolerancia,
                                          verificar_colecao or colecao_existe_no_chroma)
        _gravar_resultado_portao(chroma_dir, nome_colecao, versao_real, resultado_portao)
        if not resultado_portao["aprovado"]:
            log(f"publicar: portão de regressão barrou {nome_colecao!r}: {'; '.join(resultado_portao['motivos'])}")
            ativar = False
        else:
            log(f"publicar: portão de regressão aprovado (tau recalibrado: {resultado_portao['nova']['tau_calibrado']})")

    estado = None
    if ativar:
        estado = ativar_colecao(
            chroma_dir,
            nome_colecao,
            versao=versao_real,
            manifesto=manifesto,
            total_chunks_gravados=gravados,
            tau=(resultado_portao or {}).get("nova", {}).get("tau_calibrado"),
            portao=_resumo_portao(resultado_portao),
        )
        log(f"publicar: coleção ativa trocada atomicamente para {nome_colecao!r}")

    run_mlflow = None
    if resultado_portao is not None and experimento_mlflow:
        contexto = {
            "versao": versao_real, "colecao": nome_colecao,
            "colecao_ativa": (resultado_portao.get("ativa") or {}).get("colecao"),
            "embedding_model": modelo_emb, "versao_chunker": manifesto.get("versao_chunker"),
            "chunk_size": manifesto.get("chunk_size"), "chunk_overlap": manifesto.get("chunk_overlap"),
            "k": resultado_portao["nova"].get("k"), "tau_manifesto": manifesto.get("tau"),
            "chunks_gravados": gravados, "limite": limite,
        }
        try:
            run_mlflow = mlflow_dbx.registrar_portao(dbx, resultado_portao, contexto, ativada=ativar,
                                                     nome_experimento=experimento_mlflow)
            log(f"publicar: portão registrado no MLflow: {run_mlflow['url']}")
        except Exception as erro:  # o registro é acompanhamento: não desfaz a decisão do portão
            log(f"publicar: aviso: não registrei o portão no MLflow ({type(erro).__name__}: {erro})")

    if resultado_portao is not None and tabela_portao:
        try:
            registrar_portao_databricks(dbx, tabela_portao, versao_real, nome_colecao, resultado_portao,
                                        ativada=ativar, run_mlflow=run_mlflow)
            log(f"publicar: portão gravado em {dbx.catalogo}.{tabela_portao}")
        except Exception as erro:  # idem: acompanhamento, não muda a decisão
            log(f"publicar: aviso: não gravei o portão em {tabela_portao} ({type(erro).__name__}: {erro})")

    return {
        "versao": versao_real,
        "colecao": nome_colecao,
        "embedding_model": modelo_emb,
        "tau": _float_opcional(manifesto.get("tau")),
        "chunks_gravados": gravados,
        "embeddings_do_gold": embeddings_do_gold,
        "embeddings_gerados_local": embeddings_gerados_local,
        "ativada": ativar,
        "tau_ativo": (estado or {}).get("tau"),
        "portao": resultado_portao,
        "mlflow": run_mlflow,
        "anterior": (estado or {}).get("anterior"),
    }


def _resolver_embeddings(
    chunks: list[dict],
    modelo_emb: str,
    *,
    embedder: Callable[[list[str], str], list[list[float]]] | None,
    ollama_base_url: str,
    ollama_timeout: float,
    log: Callable[[str], None],
) -> tuple[list[list[float]], int, int]:
    """Reaproveita embeddings do gold e só aciona o Ollama para os chunks sem vetor."""
    faltantes_idx = [i for i, c in enumerate(chunks) if not c["embedding"]]
    embeddings: list[list[float]] = [c["embedding"] for c in chunks]  # type: ignore[list-item]
    do_gold = len(chunks) - len(faltantes_idx)
    locais = len(faltantes_idx)
    if not faltantes_idx:
        log(f"publicar: usando {do_gold} embeddings já presentes na camada ouro (sem chamar Ollama)")
    else:
        textos_faltantes = [chunks[i]["texto"] for i in faltantes_idx]
        if embedder is not None:
            novos = embedder(textos_faltantes, modelo_emb)
        else:
            with httpx.Client(timeout=ollama_timeout) as cli_ollama:
                novos = gerar_embeddings_ollama(cli_ollama, ollama_base_url, modelo_emb, textos_faltantes)
        if len(novos) != len(faltantes_idx):
            raise ErroPublicacao(
                f"quantidade de embeddings gerados ({len(novos)}) difere dos faltantes ({len(faltantes_idx)})"
            )
        for idx, vetor in zip(faltantes_idx, novos):
            embeddings[idx] = vetor
        log(f"publicar: {do_gold} embeddings da ouro + {locais} gerados localmente ({modelo_emb})")
    return embeddings, do_gold, locais


def avaliar_portao_pg(
    conexao,
    versao: str,
    avaliador: Callable[[object, str], dict],
    tolerancia: float,
    verificar_versao: Callable[[object, str], bool] | None = None,
) -> dict:
    """Métricas da versão nova contra a ativa em `rag.publicacao_ativa` (ou legada se existir)."""
    from ingestao import rag_pg

    atual = rag_pg.ler_publicacao_ativa(conexao)
    versao_ativa = (atual or {}).get("versao") or COLECAO_LEGADA
    checar = verificar_versao or rag_pg.versao_existe_pg
    metricas_ativa = None
    if versao_ativa != versao and checar(conexao, versao_ativa):
        metricas_ativa = {**avaliador(conexao, versao_ativa), "colecao": versao_ativa}
    metricas_nova = {**avaliador(conexao, versao), "colecao": versao}
    return modulo_portao.comparar(metricas_nova, metricas_ativa, tolerancia)


def _avaliar_no_pg(conexao, versao, gabarito, modelo, embedder, ollama_base_url, ollama_timeout) -> dict:
    from ingestao import rag_pg

    perguntas = modulo_portao.carregar_gabarito(gabarito)
    if embedder is not None:
        def embutir(textos):
            return embedder(textos, modelo)
    else:
        def embutir(textos):
            with httpx.Client(timeout=ollama_timeout) as cli_ollama:
                return gerar_embeddings_ollama(cli_ollama, ollama_base_url, modelo, textos)
    return modulo_portao.avaliar(rag_pg.busca_pgvector(conexao, versao, embutir), perguntas)


def publicar_pg(
    dbx: Databricks,
    conexao,
    *,
    versao: str | None = None,
    colecao: str | None = None,
    limite: int | None = None,
    ativar: bool = True,
    sobrescrever: bool = False,
    embedder: Callable[[list[str], str], list[list[float]]] | None = None,
    ollama_base_url: str = "http://localhost:11434",
    ollama_timeout: float = 120.0,
    portao: bool = True,
    tolerancia: float = modulo_portao.TOLERANCIA_PADRAO,
    gabarito: Path = modulo_portao.GABARITO_PADRAO,
    avaliador: Callable[[object, str], dict] | None = None,
    verificar_versao: Callable[[object, str], bool] | None = None,
    experimento_mlflow: str | None = mlflow_dbx.EXPERIMENTO_PADRAO,
    tabela_portao: str | None = TABELA_PORTAO,
    migrar: bool = True,
    log: Callable[[str], None] = print,
) -> dict:
    """Publica a versão aprovada do gold no Postgres + pgvector por COPY, com portão [7.5] e ponteiro SQL."""
    from ingestao import rag_pg

    if migrar:
        rag_pg.migrar_rag(conexao)

    manifesto = obter_manifesto_aprovado(dbx, versao)
    versao_real = str(manifesto["versao_publicacao"])
    nome_colecao = _validar_colecao(colecao or f"artigos_{versao_real}")
    modelo_emb = str(manifesto.get("embedding_model") or "bge-m3")

    log(f"publicar(pgvector): manifesto {versao_real!r} aprovado (embedding={modelo_emb}, tau={manifesto.get('tau')})")
    chunks = baixar_chunks_ouro(dbx, versao_real, limite=limite)
    log(f"publicar(pgvector): {len(chunks)} chunks baixados da camada ouro ({versao_real})")
    da_bronze = metadados_bronze(dbx)
    for c in chunks:
        c.update(da_bronze.get(c["content_sha256"], {}))

    embeddings, embeddings_do_gold, embeddings_gerados_local = _resolver_embeddings(
        chunks, modelo_emb, embedder=embedder,
        ollama_base_url=ollama_base_url, ollama_timeout=ollama_timeout, log=log,
    )

    try:
        gravados = rag_pg.copiar_chunks_pg(
            conexao, versao_real, chunks, embeddings, sobrescrever=sobrescrever
        )
    except rag_pg.ErroRagPg as erro:
        raise ErroPublicacao(str(erro)) from erro
    log(f"publicar(pgvector): {gravados} chunks gravados via COPY em rag.chunks (versao={versao_real!r})")

    resultado_portao = None
    if ativar and portao:
        if avaliador is None:
            def avaliador(conn_, ver_):
                return _avaliar_no_pg(conn_, ver_, gabarito, modelo_emb, embedder, ollama_base_url, ollama_timeout)
        resultado_portao = avaliar_portao_pg(conexao, versao_real, avaliador, tolerancia, verificar_versao)
        if not resultado_portao["aprovado"]:
            log(f"publicar(pgvector): portão de regressão barrou {versao_real!r}: {'; '.join(resultado_portao['motivos'])}")
            ativar = False
        else:
            log(f"publicar(pgvector): portão de regressão aprovado (tau recalibrado: {resultado_portao['nova']['tau_calibrado']})")

    estado = None
    if ativar:
        try:
            estado = rag_pg.ativar_publicacao_pg(
                conexao,
                versao=versao_real,
                colecao=nome_colecao,
                manifesto=manifesto,
                total_chunks_gravados=gravados,
                tau=(resultado_portao or {}).get("nova", {}).get("tau_calibrado"),
                portao=_resumo_portao(resultado_portao),
            )
        except rag_pg.ErroRagPg as erro:
            raise ErroPublicacao(str(erro)) from erro
        log(
            f"publicar(pgvector): rag.publicacao_ativa atualizada para {versao_real!r} "
            f"(tau={estado.get('tau')}, metrica={estado.get('metrica_distancia')})"
        )

    run_mlflow = None
    if resultado_portao is not None and experimento_mlflow:
        tau_ativo = (estado or {}).get("tau") or _float_opcional(manifesto.get("tau"))
        contexto = {
            "versao": versao_real, "colecao": nome_colecao, "destino": "pgvector",
            "metrica_distancia": rag_pg.METRICA_DISTANCIA,
            "tau_euclidiano": rag_pg.tau_euclidiano(tau_ativo),
            "colecao_ativa": (resultado_portao.get("ativa") or {}).get("colecao"),
            "embedding_model": modelo_emb, "versao_chunker": manifesto.get("versao_chunker"),
            "chunk_size": manifesto.get("chunk_size"), "chunk_overlap": manifesto.get("chunk_overlap"),
            "k": resultado_portao["nova"].get("k"), "tau_manifesto": manifesto.get("tau"),
            "chunks_gravados": gravados, "limite": limite,
        }
        try:
            run_mlflow = mlflow_dbx.registrar_portao(dbx, resultado_portao, contexto, ativada=ativar,
                                                     nome_experimento=experimento_mlflow)
            log(f"publicar(pgvector): portão registrado no MLflow: {run_mlflow['url']}")
        except Exception as erro:
            log(f"publicar(pgvector): aviso: não registrei o portão no MLflow ({type(erro).__name__}: {erro})")

    if resultado_portao is not None and tabela_portao:
        try:
            registrar_portao_databricks(dbx, tabela_portao, versao_real, nome_colecao, resultado_portao,
                                        ativada=ativar, run_mlflow=run_mlflow)
            log(f"publicar(pgvector): portão gravado em {dbx.catalogo}.{tabela_portao}")
        except Exception as erro:
            log(f"publicar(pgvector): aviso: não gravei o portão em {tabela_portao} ({type(erro).__name__}: {erro})")

    tau_final = (estado or {}).get("tau")
    return {
        "destino": "pgvector",
        "versao": versao_real,
        "colecao": nome_colecao,
        "embedding_model": modelo_emb,
        "metrica_distancia": rag_pg.METRICA_DISTANCIA,
        "tau": _float_opcional(manifesto.get("tau")),
        "tau_ativo": tau_final,
        "tau_euclidiano": rag_pg.tau_euclidiano(tau_final if tau_final is not None else _float_opcional(manifesto.get("tau"))),
        "chunks_gravados": gravados,
        "embeddings_do_gold": embeddings_do_gold,
        "embeddings_gerados_local": embeddings_gerados_local,
        "ativada": ativar,
        "portao": resultado_portao,
        "mlflow": run_mlflow,
        "anterior": (estado or {}).get("anterior"),
    }


def avaliar_portao(
    chroma_dir: Path,
    colecao: str,
    avaliador: Callable[[Path, str], dict],
    tolerancia: float,
    verificar_colecao: Callable[[Path, str], bool],
) -> dict:
    """Métricas da coleção nova contra a ativa (ou a legada, se ainda não houve publicação)."""
    atual = ler_ativa(chroma_dir)
    colecao_ativa = (atual or {}).get("colecao") or COLECAO_LEGADA
    metricas_ativa = None
    if colecao_ativa != colecao and verificar_colecao(chroma_dir, colecao_ativa):
        metricas_ativa = {**avaliador(chroma_dir, colecao_ativa), "colecao": colecao_ativa}
    metricas_nova = {**avaliador(chroma_dir, colecao), "colecao": colecao}
    return modulo_portao.comparar(metricas_nova, metricas_ativa, tolerancia)


def _resumo_portao(resultado: dict | None) -> dict | None:
    if resultado is None:
        return None
    campos = ("acerto_tema_at_k", "auc_separacao", "recusa_sem_erro", "tau_calibrado")
    return {
        "aprovado": resultado["aprovado"],
        "tolerancia": resultado["tolerancia"],
        "contra": (resultado.get("ativa") or {}).get("colecao"),
        **{c: resultado["nova"].get(c) for c in campos},
    }


_COLUNAS_PORTAO = (
    "versao_publicacao STRING, colecao STRING, colecao_ativa STRING, aprovado BOOLEAN, ativada BOOLEAN, "
    "motivos STRING, comparadas STRING, tolerancia DOUBLE, tau_calibrado DOUBLE, metricas_nova_json STRING, "
    "metricas_ativa_json STRING, mlflow_run_id STRING, avaliado_em TIMESTAMP"
)


def _sql_texto(valor) -> str:
    if valor is None:
        return "NULL"
    import base64

    return f"cast(unbase64('{base64.b64encode(str(valor).encode()).decode()}') AS STRING)"


def registrar_portao_databricks(dbx: Databricks, tabela: str, versao: str, colecao: str, resultado: dict, *,
                                ativada: bool, run_mlflow: dict | None = None) -> None:
    """Uma linha por avaliação do portão de recuperação ([7.5]) em `<catalogo>.gold.portao_recuperacao`.

    Fica ao lado do manifesto da versão (`gold.manifestos`, escrito pelo job da ouro) e da auditoria por
    documento (`gold.portao_auditoria`): esta tabela é o portão da BUSCA, por coleção publicada.
    """
    if not re.fullmatch(r"\w+\.\w+", tabela):
        raise ValueError(f"tabela inválida: {tabela!r}")
    alvo = f"`{dbx.catalogo}`.{tabela}"
    dbx.sql(f"CREATE TABLE IF NOT EXISTS {alvo} ({_COLUNAS_PORTAO}) "
            "COMMENT 'Portao de recuperacao do publicar: metricas da colecao nova contra a ativa'")
    nova, ativa = resultado.get("nova") or {}, resultado.get("ativa") or {}
    tau = nova.get("tau_calibrado")
    valores = ", ".join([
        _sql_texto(versao), _sql_texto(colecao), _sql_texto(ativa.get("colecao")),
        "true" if resultado["aprovado"] else "false", "true" if ativada else "false",
        _sql_texto("; ".join(resultado.get("motivos") or [])), _sql_texto(", ".join(resultado.get("comparadas") or [])),
        repr(float(resultado.get("tolerancia") or 0)), "NULL" if tau is None else repr(float(tau)),
        _sql_texto(json.dumps(nova, ensure_ascii=False)), _sql_texto(json.dumps(ativa, ensure_ascii=False) if ativa else None),
        _sql_texto((run_mlflow or {}).get("run_id")), "current_timestamp()",
    ])
    dbx.sql(f"INSERT INTO {alvo} VALUES ({valores})")


def _gravar_resultado_portao(chroma_dir: Path, colecao: str, versao: str, resultado: dict) -> Path:
    """Relatório completo do portão em <chroma_dir>/portoes/<colecao>.json (aprovado ou não)."""
    destino = chroma_dir / "portoes" / f"{colecao}.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    conteudo = {"versao": versao, "avaliado_em": datetime.now(timezone.utc).isoformat(), **resultado}
    destino.write_text(json.dumps(conteudo, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


def _avaliar_no_chroma(chroma_dir, colecao, gabarito, modelo, embedder, ollama_base_url, ollama_timeout) -> dict:
    _importar_chromadb()
    perguntas = modulo_portao.carregar_gabarito(gabarito)
    if embedder is not None:
        def embutir(textos):
            return embedder(textos, modelo)
    else:
        def embutir(textos):
            with httpx.Client(timeout=ollama_timeout) as cli_ollama:
                return gerar_embeddings_ollama(cli_ollama, ollama_base_url, modelo, textos)
    return modulo_portao.avaliar(modulo_portao.busca_chroma(chroma_dir, colecao, embutir), perguntas)
