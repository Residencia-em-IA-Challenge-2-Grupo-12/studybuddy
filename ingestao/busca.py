"""Busca de candidatos: lê consultas.yaml, consulta as fontes por tema e remove duplicados."""

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

import yaml

from ingestao.bronze import Candidato
from ingestao.fontes.base import ErroFonte

# fonte -> função (termo, tema) que gera candidatos sob demanda
Buscador = Callable[[str, str], Iterator[Candidato]]

FONTES_BUSCA = {"openalex", "europepmc"}


@dataclass(frozen=True)
class Tema:
    id: str
    nome: str
    meta: int
    termos: list[str]
    fontes: list[str]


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


def buscar(
    temas: Iterable[Tema],
    buscadores: dict[str, Buscador],
    limite: int | None = None,
    log=print,
) -> list[Candidato]:
    """Junta os candidatos de todos os temas, sem repetir DOI nem URL.

    A meta do tema é dividida entre os termos; cada termo consulta as fontes na ordem do tema.
    """
    escolhidos: list[Candidato] = []
    dois, urls = set(), set()

    def novo(candidato: Candidato) -> bool:
        if candidato.source_url in urls or (candidato.doi and candidato.doi in dois):
            return False
        urls.add(candidato.source_url)
        if candidato.doi:
            dois.add(candidato.doi)
        return True

    for tema in temas:
        cota = math.ceil(tema.meta / len(tema.termos))
        no_tema = 0
        for termo in tema.termos:
            no_termo = 0
            for fonte in tema.fontes:
                if fonte not in buscadores or no_termo >= cota or no_tema >= tema.meta:
                    continue
                try:
                    for candidato in buscadores[fonte](termo, tema.id):
                        if not novo(candidato):
                            continue
                        escolhidos.append(candidato)
                        no_termo += 1
                        no_tema += 1
                        if limite is not None and len(escolhidos) >= limite:
                            log(f"  {tema.id}: {no_tema}/{tema.meta} candidatos (limite atingido)")
                            return escolhidos
                        if no_termo >= cota or no_tema >= tema.meta:
                            break
                except ErroFonte as erro:  # uma fonte fora do ar não derruba a busca inteira
                    log(f"  {tema.id}: {fonte} falhou em {termo!r} ({erro}); seguindo")
        log(f"  {tema.id}: {no_tema}/{tema.meta} candidatos")
    return escolhidos


def gravar_jsonl(candidatos: Iterable[Candidato], caminho: Path) -> int:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with caminho.open("w", encoding="utf-8") as arquivo:
        for candidato in candidatos:
            arquivo.write(json.dumps(asdict(candidato), ensure_ascii=False) + "\n")
            total += 1
    return total
