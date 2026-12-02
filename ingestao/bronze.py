"""Camada bronze: baixa o PDF, valida e grava como veio, com hash SHA-256.

A bronze é imutável. Reencontrar a mesma (source_url, hash) só atualiza last_seen_at.
"""

import hashlib
import json
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Iterator, Protocol

import httpx

from ingestao.ritmo import Espacador, espera_nova_tentativa

FONTES = {"openalex", "arxiv", "europepmc", "unpaywall", "curada"}
ORIGENS = {"curada", "automatica"}
STATUS_REPETIR = {429, 500, 502, 503, 504}


class PdfInvalido(Exception):
    """O conteúdo baixado não pode entrar na bronze. `motivo` vai para o relatório."""

    def __init__(self, motivo: str, detalhe: str = ""):
        super().__init__(f"{motivo}: {detalhe}" if detalhe else motivo)
        self.motivo = motivo


@dataclass(frozen=True)
class Candidato:
    """Um PDF a baixar. Vem da lista gerada pela busca nas fontes (JSONL)."""

    fonte: str
    source_url: str
    doi: str | None = None
    licenca: str | None = None
    origem: str = "automatica"
    metadados: dict | None = None  # título, autores, ano, tema... como vieram da fonte

    def __post_init__(self):
        if self.fonte not in FONTES:
            raise ValueError(f"fonte desconhecida: {self.fonte!r}")
        if self.origem not in ORIGENS:
            raise ValueError(f"origem desconhecida: {self.origem!r}")
        if not self.source_url.startswith(("http://", "https://")):
            raise ValueError(f"source_url não é http(s): {self.source_url!r}")


@dataclass(frozen=True)
class PdfBaixado:
    conteudo: bytes
    content_type: str | None

    @property
    def sha256(self) -> str:
        return sha256(self.conteudo)


@dataclass
class Resumo:
    contagens: Counter = field(default_factory=Counter)
    rejeicoes: Counter = field(default_factory=Counter)

    def como_dict(self) -> dict:
        return {"contagens": dict(self.contagens), "rejeicoes": dict(self.rejeicoes)}


class Repositorio(Protocol):
    def url_conhecida(self, source_url: str) -> bool: ...
    def tocar_url(self, source_url: str) -> None: ...
    def gravar(self, candidato: Candidato, pdf: PdfBaixado, run_id: str) -> bool: ...


def sha256(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def ler_candidatos(caminho: Path) -> Iterator[Candidato]:
    """Lê um JSONL de candidatos. Linhas vazias e comentários (#) são ignorados."""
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
            with cliente.stream("GET", url, follow_redirects=True) as resposta:
                if resposta.status_code in STATUS_REPETIR and tentativa < tentativas:
                    retry_after = resposta.headers.get("retry-after")
                    time.sleep(espera_nova_tentativa(retry_after, tentativa, espera_base))
                    continue
                if resposta.status_code != 200:
                    raise PdfInvalido("http_erro", f"status {resposta.status_code}")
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
        except httpx.TransportError as erro:
            if tentativa < tentativas:
                time.sleep(espera_base * 2 ** (tentativa - 1))
                continue
            raise PdfInvalido("http_erro", type(erro).__name__) from erro
        validar_pdf(conteudo, content_type, max_bytes)
        return PdfBaixado(conteudo, content_type)
    raise PdfInvalido("http_erro", f"falhou após {tentativas} tentativas")


def ingerir(
    candidatos: Iterable[Candidato],
    repo: Repositorio,
    cliente: httpx.Client,
    run_id: str,
    max_bytes: int,
    limite: int | None = None,
    espacador: Espacador | None = None,
    revisitar: bool = False,
    log=print,
) -> Resumo:
    """Leva os candidatos para a bronze.

    Sem `revisitar`, uma URL já gravada não é baixada de novo: só tem last_seen_at atualizado.
    `limite` considera só os N primeiros candidatos da lista, para que repetir a execução
    trabalhe sobre os mesmos documentos.
    """
    resumo = Resumo()
    vistos: set[str] = set()
    for candidato in candidatos:
        if candidato.source_url in vistos:
            resumo.contagens["repetido_na_lista"] += 1
            continue
        if limite is not None and len(vistos) >= limite:
            break
        vistos.add(candidato.source_url)

        if candidato.origem == "automatica" and not candidato.licenca:
            resumo.rejeicoes["sem_licenca"] += 1
            log(f"  rejeitado sem_licenca: {candidato.source_url}")
            continue
        if not revisitar and repo.url_conhecida(candidato.source_url):
            repo.tocar_url(candidato.source_url)
            resumo.contagens["ja_na_bronze"] += 1
            continue

        try:
            pdf = baixar(cliente, candidato.source_url, max_bytes, espacador=espacador)
        except PdfInvalido as erro:
            resumo.rejeicoes[erro.motivo] += 1
            log(f"  rejeitado {erro}: {candidato.source_url}")
            continue

        if repo.gravar(candidato, pdf, run_id):
            resumo.contagens["gravados"] += 1
            log(f"  gravado {pdf.sha256[:12]} ({len(pdf.conteudo)} bytes): {candidato.source_url}")
        else:
            resumo.contagens["ja_na_bronze"] += 1
    return resumo
