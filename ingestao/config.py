"""Configuração da esteira, lida de variáveis de ambiente (ver .env.example na raiz)."""

import os
from dataclasses import dataclass
from pathlib import Path

from ingestao.rotina import Ritmo

RAIZ = Path(__file__).resolve().parents[1]


def _carregar_env(caminho: Path) -> None:
    """Lê um .env simples (CHAVE=valor) sem sobrescrever o que já está no ambiente."""
    if not caminho.is_file():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]  # CHAVE="valor" e CHAVE='valor'
        os.environ.setdefault(chave.strip(), valor)


def _env(nome: str, padrao):
    valor = os.environ.get(nome, "")
    return type(padrao)(valor) if valor != "" else padrao


@dataclass(frozen=True)
class Config:
    database_url: str
    pdf_dir: Path
    contato_email: str
    openalex_api_key: str
    s2_api_key: str
    ollama_base_url: str
    ollama_embedding_model: str
    corte_relevancia: float
    max_bytes: int
    timeout: float
    intervalo: float  # segundos entre requisições ao mesmo servidor
    threads: int
    ritmo: Ritmo
    databricks_host: str
    databricks_token: str
    databricks_warehouse_id: str
    databricks_catalogo: str
    databricks_mlflow_experimento: str
    databricks_schema: str
    fontes_desativadas: frozenset[str]

    @property
    def databricks_ativo(self) -> bool:
        return bool(self.databricks_host and self.databricks_token and self.databricks_warehouse_id)

    @property
    def user_agent(self) -> str:
        base = "studybuddy-ingestao/0.1"
        return f"{base} (mailto:{self.contato_email})" if self.contato_email else base


def carregar() -> Config:
    _carregar_env(RAIZ / ".env")
    padrao = Ritmo()
    return Config(
        database_url=_env("INGESTAO_DATABASE_URL", "postgresql://studybuddy:studybuddy@localhost:5433/studybuddy"),
        pdf_dir=Path(_env("INGESTAO_PDF_DIR", str(RAIZ / "dados" / "pdfs"))),
        contato_email=_env("INGESTAO_CONTATO_EMAIL", ""),
        openalex_api_key=_env("INGESTAO_OPENALEX_API_KEY", ""),
        s2_api_key=_env("INGESTAO_S2_API_KEY", ""),
        ollama_base_url=_env("OLLAMA_BASE_URL", "http://localhost:11434"),
        ollama_embedding_model=_env("OLLAMA_EMBEDDING_MODEL", "bge-m3"),
        corte_relevancia=_env("INGESTAO_CORTE_RELEVANCIA", 0.6),
        max_bytes=_env("INGESTAO_MAX_BYTES", 25 * 1024 * 1024),
        timeout=_env("INGESTAO_TIMEOUT", 60.0),
        intervalo=_env("INGESTAO_INTERVALO", 1.0),
        threads=_env("INGESTAO_THREADS", 8),
        ritmo=Ritmo(
            paginas_por_rodada=_env("INGESTAO_PAGINAS_POR_RODADA", padrao.paginas_por_rodada),
            downloads_por_rodada=_env("INGESTAO_DOWNLOADS_POR_RODADA", padrao.downloads_por_rodada),
            lote=_env("INGESTAO_LOTE", padrao.lote),
            pausa_curta=(_env("INGESTAO_PAUSA_CURTA_MIN_S", padrao.pausa_curta[0]),
                         _env("INGESTAO_PAUSA_CURTA_MAX_S", padrao.pausa_curta[1])),
            pausa_longa=(_env("INGESTAO_PAUSA_LONGA_MIN_MIN", padrao.pausa_longa[0] / 60) * 60,
                         _env("INGESTAO_PAUSA_LONGA_MAX_MIN", padrao.pausa_longa[1] / 60) * 60),
            max_downloads_dia=_env("INGESTAO_MAX_DOWNLOADS_DIA", padrao.max_downloads_dia),
        ),
        databricks_host=_env("DATABRICKS_HOST", ""),
        databricks_token=_env("DATABRICKS_TOKEN", ""),
        databricks_warehouse_id=_env("DATABRICKS_WAREHOUSE_ID", ""),
        databricks_catalogo=_env("DATABRICKS_CATALOG", "studybuddy"),
        databricks_schema=_env("DATABRICKS_SCHEMA", "bronze"),
        # Experimento do MLflow do workspace onde cada publicação registra o portão de regressão
        databricks_mlflow_experimento=_env("DATABRICKS_MLFLOW_EXPERIMENTO", "/Shared/studybuddy/portao_publicacao"),
        fontes_desativadas=frozenset(
            f.strip() for f in _env("INGESTAO_FONTES_DESATIVADAS", "").split(",") if f.strip()
        ),
    )
