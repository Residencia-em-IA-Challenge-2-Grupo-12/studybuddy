"""Download da fila: pega os candidatos pendentes mais relevantes e baixa em paralelo.

As threads só fazem rede (página do artigo + PDF), respeitando o intervalo por servidor;
disco e banco ficam na thread principal.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable, Protocol
from urllib.parse import urlsplit

import httpx

from ingestao.armazem import ArmazemPdf
from ingestao.bronze import Candidato, PdfBaixado, PdfInvalido, baixar
from ingestao.fontes.base import ErroFonte
from ingestao.fontes.pagina import PaginaIndisponivel
from ingestao.ritmo import Espacador


@dataclass
class Resumo:
    contagens: Counter = field(default_factory=Counter)
    rejeicoes: Counter = field(default_factory=Counter)

    def como_dict(self) -> dict:
        return {"contagens": dict(self.contagens), "rejeicoes": dict(self.rejeicoes)}


# Servidores que bloqueiam download automático (desafio do Cloudflare). Não contornamos: buscamos a
# cópia aberta do mesmo artigo na revista pelo DOI (Unpaywall). Sem isso, o candidato espera na fila.
HOSTS_BLOQUEADOS = ("europepmc.org", "pmc.ncbi.nlm.nih.gov", "www.ncbi.nlm.nih.gov")


class FilaDownload(Protocol):
    def proximos(self, corte: float, limite: int | None,
                 excluir_hosts: tuple[str, ...] = (), tema: str | None = None) -> list[tuple[int, Candidato]]: ...
    def marcar(self, candidato_id: int, status: str, motivo: str | None = None) -> None: ...


class Bronze(Protocol):
    def gravar(self, candidato: Candidato, pdf: PdfBaixado, run_id: str,
               caminho: str | None = None, candidato_id: int | None = None) -> bool: ...


def _trabalho(
    candidato: Candidato,
    cliente: httpx.Client,
    max_bytes: int,
    espacador: Espacador,
    pdf_da_pagina: Callable[[str], str | None] | None,
    copia_pelo_doi: Callable[[str], str | None] | None = None,
) -> PdfBaixado:
    url = candidato.source_url
    try:
        if candidato.pdf_pendente:
            url = pdf_da_pagina(url) if pdf_da_pagina else None
            if not url:
                raise PdfInvalido("sem_pdf_na_pagina")
        if (urlsplit(url).hostname or "") in HOSTS_BLOQUEADOS:
            url = copia_pelo_doi(candidato.doi) if copia_pelo_doi and candidato.doi else None
            if not url:
                raise PdfInvalido("sem_copia_fora_do_servidor_bloqueado")
    except (PaginaIndisponivel, ErroFonte) as erro:  # servidor fora do ar agora: volta para a fila
        raise PdfInvalido("fonte_indisponivel", str(erro)[:120], transitorio=True) from erro
    return baixar(cliente, url, max_bytes, espacador=espacador)


def baixar_fila(
    fila: FilaDownload,
    bronze: Bronze,
    armazem: ArmazemPdf,
    cliente: httpx.Client,
    run_id: str,
    corte: float,
    max_bytes: int,
    espacador: Espacador,
    pdf_da_pagina: Callable[[str], str | None] | None = None,
    copia_pelo_doi: Callable[[str], str | None] | None = None,
    limite: int | None = None,
    threads: int = 8,
    log=print,
    tema: str | None = None,
) -> Resumo:
    resumo = Resumo()
    # sem como achar outra cópia, os candidatos de servidores bloqueados esperam na fila
    pendentes = fila.proximos(corte, limite, excluir_hosts=() if copia_pelo_doi else HOSTS_BLOQUEADOS,
                              tema=tema)
    log(f"  {len(pendentes)} candidatos na fila")
    executor = ThreadPoolExecutor(max_workers=threads)
    try:
        tarefas = {
            executor.submit(_trabalho, c, cliente, max_bytes, espacador, pdf_da_pagina, copia_pelo_doi): (i, c)
            for i, c in pendentes
        }
        for feita, futuro in enumerate(as_completed(tarefas), start=1):
            candidato_id, candidato = tarefas[futuro]
            try:
                pdf = futuro.result()
            except PdfInvalido as erro:
                fila.marcar(candidato_id, "transitorio" if erro.transitorio else "rejeitado", str(erro))
                resumo.rejeicoes[erro.motivo + (" (vai tentar de novo)" if erro.transitorio else "")] += 1
                continue
            except Exception as erro:  # um candidato com problema não derruba o lote nem trava a fila
                motivo = f"erro_inesperado: {type(erro).__name__}"
                fila.marcar(candidato_id, "transitorio", motivo)  # tenta até o limite e depois rejeita
                resumo.rejeicoes[motivo + " (vai tentar de novo)"] += 1
                continue
            caminho = armazem.salvar(pdf)
            metadados = {k: v for k, v in (candidato.metadados or {}).items() if k != "pdf_pendente"}
            if candidato.pdf_pendente:
                metadados["pagina"] = candidato.source_url
            gravado = bronze.gravar(
                Candidato(candidato.fonte, pdf.url, candidato.doi, candidato.licenca, candidato.origem, metadados),
                pdf, run_id, caminho=caminho, candidato_id=candidato_id,
            )
            fila.marcar(candidato_id, "baixado")
            resumo.contagens["gravados" if gravado else "ja_na_bronze"] += 1
            if feita % 100 == 0:
                log(f"  {feita}/{len(pendentes)}: {dict(resumo.contagens)} rejeicoes {dict(resumo.rejeicoes)}")
    except BaseException:  # Ctrl+C ou SIGTERM: cancela o que ainda não começou, em vez de esperar a fila toda
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    executor.shutdown(wait=True)
    return resumo
