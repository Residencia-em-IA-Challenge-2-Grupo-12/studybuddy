"""Verificador de citações: confere a resposta do LLM antes de ela sair. Só regras, sem LLM.

O prompt manda citar a fonte como [Fonte: artigo_NN_nome.txt], mas é só instrução: o modelo pode citar
um artigo que não recebeu (citação inventada) ou não citar nada. O verificador:
  - remove do texto cada [Fonte: ...] que só aponta para artigos fora dos trechos entregues ao LLM;
  - quando não sobra nenhuma citação válida, acrescenta uma linha com os artigos consultados, para o
    estudante ainda poder conferir (sem o formato [Fonte: ...]: não finge que o modelo citou);
  - não mexe em recusas.
As regras são as mesmas das métricas de citação (pesquisa/metricas/geracao/metrics.py).
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field

from langchain_core.documents import Document

from .fontes import nome_fonte
from .prompts import FRASE_RECUSA

_CITACAO = re.compile(r"\s*\[\s*Fonte\s*:\s*([^\]]+)\]", re.IGNORECASE)
_ARTIGO = re.compile(r"artigo_(\d{2})")
_EXTENSOES_MATERIAL = (".pdf", ".docx", ".pptx", ".txt", ".md")
_DOC_PAGINA = re.compile(
    r"([^\s,;\[\]]+\.(?:pdf|docx|pptx|txt|md))(?:\s*,\s*p(?:[aá]g(?:ina)?|\.)?\s*(\d+))?",
    re.IGNORECASE,
)

NOTA_SEM_CITACAO = "Trechos consultados (a resposta não citou a fonte): {fontes}."


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.split())


def e_recusa(resposta: str) -> bool:
    return _normalizar(FRASE_RECUSA.rstrip(".")) in _normalizar(resposta)


@dataclass
class Verificacao:
    recusa: bool = False
    citadas: list[str] = field(default_factory=list)            # artigos citados e presentes nos trechos
    fora_do_contexto: list[str] = field(default_factory=list)   # citações removidas: só artigos que o LLM não recebeu
    sem_citacao: bool = False                                    # não sobrou nenhuma citação válida

    @property
    def alterou(self) -> bool:
        return bool(self.fora_do_contexto) or self.sem_citacao

    def resumo(self) -> str:
        if self.recusa:
            return "recusa: nada a conferir"
        partes = [f"{len(self.citadas)} artigo(s) citado(s) e presente(s) nos trechos"]
        if self.fora_do_contexto:
            partes.append(f"removida(s) citação(ões) de artigo(s) fora dos trechos: {', '.join(self.fora_do_contexto)}")
        if self.sem_citacao:
            partes.append("sem citação válida: acrescentada a lista dos trechos consultados")
        return "; ".join(partes)

    def para_dict(self) -> dict:
        return {**asdict(self), "alterou": self.alterou}


def verificar(resposta: str, trechos: list[Document]) -> tuple[str, Verificacao]:
    """(resposta conferida, o que foi encontrado). Suporta artigos (`artigo_NN`) e PDFs (`arquivo.pdf, p. N`)."""
    if e_recusa(resposta):
        return resposta, Verificacao(recusa=True)

    fontes = []
    recebidos_pdf: set[tuple[str, int]] = set()
    arquivos_pdf: set[str] = set()
    for d in trechos:
        bruto = d.metadata.get("arquivo") or d.metadata.get("source", "")
        nome = nome_fonte(bruto)
        pagina = d.metadata.get("pagina")
        if nome and nome.lower().endswith(_EXTENSOES_MATERIAL) and pagina is not None and not _ARTIGO.search(nome):
            pag_int = int(pagina)
            recebidos_pdf.add((nome.lower(), pag_int))
            arquivos_pdf.add(nome.lower())
            rotulo = f"{nome}, p. {pag_int}"
            if rotulo not in fontes:
                fontes.append(rotulo)
        elif nome and nome not in fontes:
            fontes.append(nome)
    recebidos = {m.group(1) for f in fontes if (m := _ARTIGO.search(f))}

    v = Verificacao()

    def conferir(m: re.Match) -> str:
        conteudo = m.group(1)
        numeros = _ARTIGO.findall(conteudo)
        if numeros:
            validos = [n for n in numeros if n in recebidos]
            destino = v.citadas if validos else v.fora_do_contexto
            for n in validos or numeros:
                if f"artigo_{n}" not in destino:
                    destino.append(f"artigo_{n}")
            return m.group(0) if validos else ""

        docs_mat = _DOC_PAGINA.findall(conteudo)
        if docs_mat:
            validos_pdf: list[str] = []
            invalidos_pdf: list[str] = []
            for arq, pag_str in docs_mat:
                arq_nome = nome_fonte(arq)
                arq_lower = arq_nome.lower()
                if pag_str:
                    pag_int = int(pag_str)
                    rotulo = f"{arq_nome}, p. {pag_int}"
                    if (arq_lower, pag_int) in recebidos_pdf:
                        validos_pdf.append(rotulo)
                    else:
                        invalidos_pdf.append(rotulo)
                else:
                    if arq_lower in arquivos_pdf:
                        validos_pdf.append(arq_nome)
                    else:
                        invalidos_pdf.append(arq_nome)

            destino = v.citadas if validos_pdf else v.fora_do_contexto
            for item in validos_pdf or invalidos_pdf:
                if item not in destino:
                    destino.append(item)
            return m.group(0) if validos_pdf else ""

        # "[Fonte: Fragmento #2]", título solto: não rastreável, mas não é um artigo/PDF inventado
        return m.group(0)

    texto = _CITACAO.sub(conferir, resposta).strip()

    if not v.citadas and fontes:
        v.sem_citacao = True
        texto = f"{texto}\n\n{NOTA_SEM_CITACAO.format(fontes=', '.join(fontes))}"
    return texto, v
