"""Coleta de candidatos: consulta as fontes por tema, página a página, guarda tudo em bronze.candidatos
e dá a nota de relevância. Retoma de onde parou (bronze.cursores)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

import yaml

from ingestao.bronze import Candidato
from ingestao.fontes.base import ErroFonte
from ingestao.relevancia import ErroRelevancia

# (termo, tema, cursor) -> (candidatos da página, cursor da próxima ou None se acabou)
Paginador = Callable[[str, str, str | None], tuple[list[Candidato], str | None]]
# nota de relevância (quanto maior, mais adequado) de cada candidato para o tema
Avaliador = Callable[["Tema", list[Candidato]], list[float]]

FONTES_BUSCA = {"openalex", "europepmc", "doaj", "semanticscholar"}


@dataclass(frozen=True)
class Tema:
    id: str
    nome: str
    meta: int
    termos: list[str]
    fontes: list[str]
    descricao: str = ""


def carregar_consultas(caminho: Path) -> list[Tema]:
    dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    temas = [Tema(**t) for t in dados["temas"]]
    for tema in temas:
        desconhecidas = set(tema.fontes) - FONTES_BUSCA
        if desconhecidas:
            raise ValueError(f"tema {tema.id}: fontes desconhecidas {sorted(desconhecidas)}")
        if tema.meta <= 0 or not tema.termos:
            raise ValueError(f"tema {tema.id}: precisa de meta > 0 e ao menos um termo")
    return temas


class Fila(Protocol):
    def inserir(self, candidatos: list[Candidato], tema: str, run_id: str | None = None) -> int: ...
    def cursor(self, fonte: str, tema: str, termo: str): ...
    def salvar_cursor(self, fonte: str, tema: str, termo: str, proximo: str | None) -> None: ...
    def sem_nota(self, tema: str, limite: int = 512) -> list[tuple[int, Candidato]]: ...
    def salvar_notas(self, notas: list[tuple[int, float]]) -> None: ...
    def contar(self, tema: str, corte: float) -> tuple[int, int]: ...


def avaliar_pendentes(tema: Tema, fila: Fila, avaliador: Avaliador, lote: int = 512) -> int:
    total = 0
    while pendentes := fila.sem_nota(tema.id, lote):
        notas = avaliador(tema, [c for _, c in pendentes])
        fila.salvar_notas([(i, nota) for (i, _), nota in zip(pendentes, notas)])
        total += len(pendentes)
    return total


def coletar(
    temas: list[Tema],
    paginadores: dict[str, Paginador],
    fila: Fila,
    avaliador: Avaliador | None,
    corte: float,
    fator: int = 4,
    max_paginas: int | None = None,
    run_id: str | None = None,
    log=print,
) -> dict:
    """Para cada tema, pede uma página de cada (termo, fonte) por rodada, até ter `meta` candidatos
    acima do corte, juntar `meta * fator` candidatos no total ou esgotar as buscas.

    Sem avaliador (Ollama fora do ar), coleta até `meta * fator` e deixa a nota para a próxima execução.
    `max_paginas` limita as páginas desta execução (o resto fica para a próxima) e é dividido
    igualmente entre os temas, para nenhum ficar sem busca.
    """
    resumo = {"paginas": 0, "novos": 0, "avaliados": 0, "por_tema": {}}
    cota = -(-max_paginas // len(temas)) if max_paginas is not None and temas else None
    for tema in temas:
        buscas = [(t, f) for t in tema.termos for f in tema.fontes if f in paginadores]
        paginas_tema = 0

        def sem_cota() -> bool:
            return cota is not None and (paginas_tema >= cota or resumo["paginas"] >= max_paginas)

        while True:
            if avaliador:
                try:
                    resumo["avaliados"] += avaliar_pendentes(tema, fila, avaliador)
                except ErroRelevancia as erro:  # Ollama caiu no meio: segue sem nota, o download não perde a rodada
                    log(f"  {tema.id}: {erro}; seguindo sem nota até a próxima execução")
                    avaliador = None
            total, relevantes = fila.contar(tema.id, corte)
            if relevantes >= tema.meta or total >= tema.meta * fator:
                break
            if sem_cota():
                break
            andou = False
            for termo, fonte in buscas:
                estado = fila.cursor(fonte, tema.id, termo)
                if estado.esgotado:
                    continue
                if sem_cota():
                    break
                try:
                    candidatos, proximo = paginadores[fonte](termo, tema.id, estado.cursor)
                except ErroFonte as erro:  # uma fonte fora do ar não derruba a coleta
                    log(f"  {tema.id}: {fonte} falhou em {termo!r} ({erro}); seguindo")
                    continue
                resumo["novos"] += fila.inserir(candidatos, tema.id, run_id)
                fila.salvar_cursor(fonte, tema.id, termo, proximo)
                resumo["paginas"] += 1
                paginas_tema += 1
                andou = True
            if not andou:
                break
        total, relevantes = fila.contar(tema.id, corte)
        resumo["por_tema"][tema.id] = {"candidatos": total, "relevantes": relevantes, "meta": tema.meta}
        log(f"  {tema.id}: {relevantes}/{tema.meta} relevantes ({total} candidatos)")
    return resumo
