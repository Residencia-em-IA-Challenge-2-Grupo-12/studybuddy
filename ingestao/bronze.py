"""Camada bronze: valida e baixa o PDF como veio da fonte, com hash SHA-256.

A bronze é imutável. A fila de download (bronze.candidatos) e a gravação ficam em download.py e db.py.
"""

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import httpx

from ingestao import rede
from ingestao.ritmo import Espacador, espera_nova_tentativa

FONTES = {"openalex", "arxiv", "europepmc", "unpaywall", "doaj", "semanticscholar", "curada"}
ORIGENS = {"curada", "automatica"}
STATUS_REPETIR = {429, 500, 502, 503, 504}


def normalizar_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip().lower()
    for prefixo in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefixo):
            doi = doi[len(prefixo):]
    return doi or None


class PdfInvalido(Exception):
    """O conteúdo baixado não pode entrar na bronze. `motivo` vai para o relatório.

    `transitorio`: falha que pode passar (servidor fora do ar, 5xx); o candidato volta para a fila.
    """

    def __init__(self, motivo: str, detalhe: str = "", transitorio: bool = False):
        super().__init__(f"{motivo}: {detalhe}" if detalhe else motivo)
        self.motivo = motivo
        self.transitorio = transitorio


@dataclass(frozen=True)
class Candidato:
    """Um PDF a baixar, como a busca encontrou."""

    fonte: str
    source_url: str
    doi: str | None = None
    licenca: str | None = None
    origem: str = "automatica"
    metadados: dict | None = None  # título, autores, ano, resumo, tema... como vieram da fonte

    def __post_init__(self):
        if self.fonte not in FONTES:
            raise ValueError(f"fonte desconhecida: {self.fonte!r}")
        if self.origem not in ORIGENS:
            raise ValueError(f"origem desconhecida: {self.origem!r}")
        if not self.source_url.startswith(("http://", "https://")):
            raise ValueError(f"source_url não é http(s): {self.source_url!r}")
        object.__setattr__(self, "doi", normalizar_doi(self.doi))  # 10.1/ABC e 10.1/abc são o mesmo artigo

    @property
    def tema(self) -> str | None:
        return (self.metadados or {}).get("tema")

    @property
    def pdf_pendente(self) -> bool:
        return bool((self.metadados or {}).get("pdf_pendente"))


@dataclass(frozen=True)
class PdfBaixado:
    conteudo: bytes
    content_type: str | None
    url: str  # de onde veio de fato (pode diferir da página do candidato)

    @property
    def sha256(self) -> str:
        return sha256(self.conteudo)


def sha256(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def ler_candidatos(caminho: Path) -> Iterator[Candidato]:
    """Lê um JSONL de candidatos (lista curada à mão). Linhas vazias e comentários (#) são ignorados."""
    with caminho.open(encoding="utf-8") as arquivo:
        for numero, linha in enumerate(arquivo, start=1):
            linha = linha.strip()
            if not linha or linha.startswith("#"):
                continue
            try:
                yield Candidato(**json.loads(linha))
            except (TypeError, ValueError) as erro:
                raise ValueError(f"{caminho}:{numero}: candidato inválido ({erro})") from erro


def validar_pdf(conteudo: bytes, content_type: str | None, max_bytes: int) -> None:
    if not conteudo:
        raise PdfInvalido("arquivo_invalido", "resposta vazia")
    if len(conteudo) > max_bytes:
        raise PdfInvalido("arquivo_invalido", f"maior que {max_bytes} bytes")
    if not conteudo.lstrip()[:5].startswith(b"%PDF-"):
        # O cabeçalho manda: muitos repositórios servem PDF como octet-stream, e HTML como pdf
        tipo = (content_type or "").split(";")[0].strip()
        raise PdfInvalido("arquivo_invalido", f"não começa com %PDF (content-type {tipo or 'ausente'})")


def baixar(
    cliente: httpx.Client,
    url: str,
    max_bytes: int,
    tentativas: int = 3,
    espera_base: float = 2.0,
    espacador: Espacador | None = None,
) -> PdfBaixado:
    """Baixa em streaming, cortando no limite de tamanho, com nova tentativa e espera crescente.

    Toda tentativa passa pelo `espacador`, que segura o intervalo mínimo por servidor.
    """
    for tentativa in range(1, tentativas + 1):
        if espacador:
            espacador.esperar(url)
        try:
            with rede.abrir(cliente, url) as resposta:
                if resposta.status_code in STATUS_REPETIR and tentativa < tentativas:
                    retry_after = resposta.headers.get("retry-after")
                    time.sleep(espera_nova_tentativa(retry_after, tentativa, espera_base))
                    continue
                if resposta.status_code != 200:
                    raise PdfInvalido(
                        "http_erro",
                        f"status {resposta.status_code}",
                        transitorio=resposta.status_code in STATUS_REPETIR,
                    )
                declarado = resposta.headers.get("content-length")
                if declarado and declarado.isdigit() and int(declarado) > max_bytes:
                    raise PdfInvalido("arquivo_invalido", f"maior que {max_bytes} bytes")
                partes, total = [], 0
                for parte in resposta.iter_bytes():
                    total += len(parte)
                    if total > max_bytes:
                        raise PdfInvalido("arquivo_invalido", f"maior que {max_bytes} bytes")
                    partes.append(parte)
                conteudo = b"".join(partes)
                content_type = resposta.headers.get("content-type")
        except (rede.DestinoBloqueado, httpx.TooManyRedirects) as erro:
            raise PdfInvalido("destino_bloqueado", str(erro)) from erro  # definitivo: não adianta repetir
        except httpx.TransportError as erro:
            if tentativa < tentativas:
                time.sleep(espera_base * 2 ** (tentativa - 1))
                continue
            raise PdfInvalido("http_erro", type(erro).__name__, transitorio=True) from erro
        validar_pdf(conteudo, content_type, max_bytes)
        return PdfBaixado(conteudo, content_type, url)
    raise PdfInvalido("http_erro", f"falhou após {tentativas} tentativas", transitorio=True)
