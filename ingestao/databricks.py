"""Envio da bronze ao Databricks: PDFs num Volume do Unity Catalog e metadados numa tabela Delta.

A coleta roda local (APIs, Ollama); o Databricks é onde as 4 máquinas compartilham a bronze e onde
silver e gold serão processadas. Usa a REST API (Files API + SQL Statement Execution), sem SDK.
"""

import json
import re
import time
import uuid

import httpx

from ingestao.bronze import STATUS_REPETIR
from ingestao.ritmo import espera_nova_tentativa

COLUNAS = [
    ("id", "BIGINT"), ("fonte", "STRING"), ("source_url", "STRING"), ("doi", "STRING"), ("licenca", "STRING"),
    ("origem", "STRING"), ("tema", "STRING"), ("relevancia", "DOUBLE"), ("titulo", "STRING"),
    ("autores", "ARRAY<STRING>"), ("ano", "INT"), ("resumo", "STRING"), ("metadados", "STRING"),
    ("content_type", "STRING"), ("tamanho_bytes", "BIGINT"), ("content_sha256", "STRING"),
    ("caminho_volume", "STRING"), ("run_id", "STRING"), ("received_at", "TIMESTAMP"),
]


class ErroDatabricks(Exception):
    pass


class Databricks:
    def __init__(self, cliente: httpx.Client, host: str, token: str, warehouse_id: str, catalogo: str,
                 schema: str = "bronze", tentativas: int = 4, espera_base: float = 2.0):
        self.cliente = cliente
        self.host = host.rstrip("/")
        self.cabecalho = {"Authorization": f"Bearer {token}"}
        self.warehouse_id = warehouse_id
        if not re.fullmatch(r"[\w-]+", catalogo):  # entra em SQL por f-string: só letras, dígitos, _ e -
            raise ValueError(f"nome de catálogo inválido: {catalogo!r}")
        self.catalogo = catalogo
        if not re.fullmatch(r"[\w-]+", schema):  # idem: entra em SQL e no caminho do Volume
            raise ValueError(f"nome de schema inválido: {schema!r}")
        self.schema = schema
        self.tentativas = tentativas
        self.espera_base = espera_base

    @property
    def volume(self) -> str:
        return f"/Volumes/{self.catalogo}/{self.schema}/pdfs"

    @property
    def tabela(self) -> str:
        return f"`{self.catalogo}`.`{self.schema}`.documentos_brutos"

    def _pedir(self, metodo: str, caminho: str, aceitar: tuple[int, ...] = (), headers: dict | None = None,
               **kw) -> httpx.Response:
        cabecalho = {**self.cabecalho, **(headers or {})}
        for tentativa in range(1, self.tentativas + 1):
            try:
                resposta = self.cliente.request(metodo, self.host + caminho, headers=cabecalho, **kw)
            except httpx.TransportError as erro:
                if tentativa == self.tentativas:
                    raise ErroDatabricks(f"{metodo} {caminho}: {type(erro).__name__}") from erro
                time.sleep(espera_nova_tentativa(None, tentativa, self.espera_base))
                continue
            if resposta.is_success or resposta.status_code in aceitar:
                return resposta
            if resposta.status_code not in STATUS_REPETIR or tentativa == self.tentativas:
                raise ErroDatabricks(f"{metodo} {caminho}: status {resposta.status_code} {resposta.text[:300]}")
            time.sleep(espera_nova_tentativa(resposta.headers.get("retry-after"), tentativa, self.espera_base))
        raise ErroDatabricks(f"{metodo} {caminho}: falhou")

    def enviar_arquivo(self, caminho_volume: str, conteudo: bytes) -> None:
        """Files API. Já existir (409) não é erro: os PDFs são endereçados pelo hash."""
        self._pedir("PUT", f"/api/2.0/fs/files{caminho_volume}", aceitar=(409,),
                    params={"overwrite": "false"}, content=conteudo,
                    headers={"Content-Type": "application/octet-stream"})

    def ler_arquivo(self, caminho_volume: str) -> bytes:
        """Files API: baixa um arquivo do Volume."""
        return self._pedir("GET", f"/api/2.0/fs/files{caminho_volume}").content

    def pagina_de_resultado(self, link: str) -> dict:
        """Próximo pedaço de um resultado SQL grande (`next_chunk_internal_link`)."""
        return self._pedir("GET", link).json()

    def apagar_arquivo(self, caminho_volume: str) -> None:
        self._pedir("DELETE", f"/api/2.0/fs/files{caminho_volume}", aceitar=(404,))

    def baixar_link_externo(self, url: str) -> list:
        """Baixa um chunk JSON_ARRAY de URL pré-assinada (`EXTERNAL_LINKS`, sem Bearer header)."""
        for tentativa in range(1, self.tentativas + 1):
            try:
                resposta = self.cliente.get(url)
            except httpx.TransportError as erro:
                if tentativa == self.tentativas:
                    raise ErroDatabricks(f"GET external_link: {type(erro).__name__}") from erro
                time.sleep(espera_nova_tentativa(None, tentativa, self.espera_base))
                continue
            if resposta.is_success:
                return resposta.json()
            if resposta.status_code not in STATUS_REPETIR or tentativa == self.tentativas:
                raise ErroDatabricks(f"GET external_link: status {resposta.status_code} {resposta.text[:300]}")
            time.sleep(espera_nova_tentativa(resposta.headers.get("retry-after"), tentativa, self.espera_base))
        raise ErroDatabricks("GET external_link: falhou")

    def sql(self, comando: str, espera_max: float = 600, *, disposition: str = "INLINE") -> dict:
        """SQL Statement Execution API: executa e espera terminar."""
        corpo = {
            "warehouse_id": self.warehouse_id, "statement": comando, "wait_timeout": "30s",
            "on_wait_timeout": "CONTINUE",
        }
        if disposition != "INLINE":
            corpo["disposition"] = disposition
            corpo["format"] = "JSON_ARRAY"
        resposta = self._pedir("POST", "/api/2.0/sql/statements", json=corpo).json()
        inicio = time.monotonic()
        while resposta["status"]["state"] in ("PENDING", "RUNNING"):
            if time.monotonic() - inicio > espera_max:
                raise ErroDatabricks(f"SQL não terminou em {espera_max}s: {comando[:80]}")
            time.sleep(2)
            resposta = self._pedir("GET", f"/api/2.0/sql/statements/{resposta['statement_id']}").json()
        if resposta["status"]["state"] != "SUCCEEDED":
            erro = (resposta["status"].get("error") or {}).get("message", resposta["status"]["state"])
            raise ErroDatabricks(f"SQL falhou: {erro}")
        return resposta

    def preparar(self) -> None:
        """Schema, Volume e tabela Delta da bronze (IF NOT EXISTS: pode rodar sempre)."""
        colunas = ",\n  ".join(f"{nome} {tipo}" for nome, tipo in COLUNAS)
        self.sql(f"CREATE SCHEMA IF NOT EXISTS `{self.catalogo}`.`{self.schema}`")
        self.sql(f"CREATE VOLUME IF NOT EXISTS `{self.catalogo}`.`{self.schema}`.pdfs")
        self.sql(f"CREATE TABLE IF NOT EXISTS {self.tabela} (\n  {colunas},\n  sincronizado_em TIMESTAMP\n)"
                 " USING DELTA COMMENT 'PDFs brutos coletados pela ingestão local (arquitetura medalhão)'")

    def _merge_com_nova_tentativa(self, comando: str, tentativas: int = 3) -> None:
        """Várias máquinas fazendo MERGE na mesma Delta podem colidir (escrita concorrente): tenta de novo."""
        for tentativa in range(1, tentativas + 1):
            try:
                self.sql(comando)
                return
            except ErroDatabricks as erro:
                if tentativa == tentativas or "CONCURRENT" not in str(erro).upper():
                    raise
                time.sleep(espera_nova_tentativa(None, tentativa, self.espera_base))

    def carregar_lote(self, linhas: list[dict]) -> None:
        """Sobe o lote como JSON no Volume e faz um MERGE só. Casa pelo hash: o mesmo PDF vindo por outra URL,
        de outra máquina ou no mesmo lote, não vira outra linha (fica a primeira URL)."""
        manifesto = f"{self.volume}/_manifestos/{uuid.uuid4()}.json"
        corpo = "\n".join(json.dumps(linha, ensure_ascii=False) for linha in linhas).encode("utf-8")
        self.enviar_arquivo(manifesto, corpo)
        esquema = ", ".join(f"{nome} {'STRING' if tipo == 'TIMESTAMP' else tipo}" for nome, tipo in COLUNAS)
        selecao = ", ".join(f"to_timestamp({nome}) AS {nome}" if tipo == "TIMESTAMP" else nome for nome, tipo in COLUNAS)
        nomes = ", ".join(nome for nome, _ in COLUNAS)
        try:
            self._merge_com_nova_tentativa(f"""
                MERGE INTO {self.tabela} AS t
                USING (SELECT {selecao}, current_timestamp() AS sincronizado_em
                       FROM read_files('{manifesto}', format => 'json', schema => '{esquema}')
                       QUALIFY row_number() OVER (PARTITION BY content_sha256 ORDER BY id) = 1) AS s
                ON t.content_sha256 = s.content_sha256
                WHEN NOT MATCHED THEN INSERT ({nomes}, sincronizado_em) VALUES ({nomes}, sincronizado_em)
            """)
        finally:
            self.apagar_arquivo(manifesto)

    def carregar_embeddings_ouro(self, linhas: list[dict]) -> None:
        """Grava um lote de embeddings em `<catalogo>.gold.chunks` via Volume + MERGE idempotente."""
        if not linhas:
            return
        arquivo = f"{self.volume}/_embeddings/{uuid.uuid4()}.json"
        corpo = "\n".join(json.dumps(linha, ensure_ascii=False) for linha in linhas).encode("utf-8")
        self.enviar_arquivo(arquivo, corpo)
        tabela_ouro = f"`{self.catalogo}`.gold.chunks"
        esquema = "chunk_id STRING, versao_publicacao STRING, embedding ARRAY<FLOAT>"
        try:
            self._merge_com_nova_tentativa(f"""
                MERGE INTO {tabela_ouro} AS t
                USING (SELECT chunk_id, versao_publicacao, embedding
                       FROM read_files('{arquivo}', format => 'json', schema => '{esquema}')
                       QUALIFY row_number() OVER (PARTITION BY versao_publicacao, chunk_id ORDER BY chunk_id) = 1) AS s
                ON t.versao_publicacao = s.versao_publicacao AND t.chunk_id = s.chunk_id
                WHEN MATCHED THEN UPDATE SET t.embedding = s.embedding
            """)
        finally:
            self.apagar_arquivo(arquivo)


def linha_para_delta(linha: dict, caminho_volume: str) -> dict:
    meta = linha.get("metadados") or {}
    return {
        "id": linha["id"], "fonte": linha["fonte"], "source_url": linha["source_url"], "doi": linha["doi"],
        "licenca": linha["licenca"], "origem": linha["origem"], "tema": linha.get("tema") or meta.get("tema"),
        "relevancia": linha.get("relevancia"), "titulo": meta.get("titulo"), "autores": meta.get("autores"),
        "ano": meta.get("ano"), "resumo": meta.get("resumo"),
        "metadados": json.dumps(meta, ensure_ascii=False),
        "content_type": linha["content_type"], "tamanho_bytes": linha["tamanho_bytes"],
        "content_sha256": linha["content_sha256"], "caminho_volume": caminho_volume,
        "run_id": str(linha["run_id"]), "received_at": linha["received_at"].isoformat(),
    }


def sincronizar(conexao, armazem, dbx: Databricks, lote: int = 200, max_lotes: int | None = None, log=print) -> dict:
    """Envia ao Databricks as linhas da bronze local que ainda não foram (sincronizado_em IS NULL)."""
    dbx.preparar()
    enviados = lotes = 0
    ignorados: list[int] = []  # PDF sumiu do disco: não trava os demais, e fica para o relatório
    while max_lotes is None or lotes < max_lotes:
        cursor = conexao.execute(
            """
            SELECT d.id, d.fonte, d.source_url, d.doi, d.licenca, d.origem, d.metadados, d.content_type,
                   d.tamanho_bytes, d.content_sha256, d.run_id, d.received_at, d.caminho, d.pdf,
                   c.tema, c.relevancia
            FROM bronze.documentos_brutos d LEFT JOIN bronze.candidatos c ON c.id = d.candidato_id
            WHERE d.sincronizado_em IS NULL AND NOT (d.id = ANY(%s)) ORDER BY d.id LIMIT %s
            """,
            (ignorados, lote),
        )
        nomes = [coluna.name for coluna in cursor.description]
        linhas = [dict(zip(nomes, valores)) for valores in cursor.fetchall()]
        if not linhas:
            break
        para_delta = []
        for linha in linhas:
            sha = linha["content_sha256"]
            caminho_volume = f"{dbx.volume}/{sha[:2]}/{sha}.pdf"
            try:
                conteudo = armazem.ler(linha["caminho"]) if linha["caminho"] else bytes(linha["pdf"])
            except OSError as erro:
                ignorados.append(linha["id"])
                log(f"  databricks: documento {linha['id']} sem PDF em disco ({erro}); ignorado")
                continue
            dbx.enviar_arquivo(caminho_volume, conteudo)
            para_delta.append(linha_para_delta(linha, caminho_volume))
        if para_delta:
            dbx.carregar_lote(para_delta)
            conexao.execute("UPDATE bronze.documentos_brutos SET sincronizado_em = now() WHERE id = ANY(%s)",
                            ([linha["id"] for linha in linhas if linha["id"] not in ignorados],))
        enviados += len(para_delta)
        lotes += 1
        log(f"  databricks: {enviados} documentos enviados")
    resultado = {"enviados": enviados}
    if ignorados:
        resultado["ignorados"] = len(ignorados)
    return resultado
