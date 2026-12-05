"""Verificador de citações: confere a resposta do LLM antes de ela sair. Só regras, sem LLM.

O prompt manda citar a fonte como [Fonte: artigo_NN_nome.txt], mas é só instrução: o modelo pode citar
um artigo que não recebeu (citação inventada) ou não citar nada. O verificador:
  - remove do texto cada [Fonte: ...] que só aponta para artigos fora dos trechos entregues ao LLM;
  - reconhece citações em outro formato que alguns modelos copiam do cabeçalho do trecho
    ("[Fragmento #1 | Fonte: ../api/data/artigo_03_x.txt]", "[Fragmento #1: ...artigo_03_x.txt]") e as
    reescreve no formato padrão [Fonte: artigo_03_x.txt]; as que já vêm no formato padrão ficam como estão;
  - resolve citações só pelo número do trecho ("[Fragmento #2]", "[Fonte: Fragmento #2]"): os trechos chegam
    numerados a partir de 1 (fontes.formatar_trechos), então #2 é o artigo do segundo trecho. Número que não
    existe nos trechos conta como citação inventada e sai;
  - quando não sobra nenhuma citação válida, acrescenta uma linha com os artigos consultados, para o
    estudante ainda poder conferir (sem o formato [Fonte: ...]: não finge que o modelo citou);
  - não mexe em recusas.
As regras são as mesmas das métricas de citação (pesquisa/metricas/geracao/metrics.py).
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field

from langchain_core.documents import Document

from .fontes import ID_ARTIGO as _ARTIGO
from .fontes import nome_fonte
from .prompts import FRASE_RECUSA

# Qualquer colchete com "Fonte:" ou "Fragmento #N:" dentro. Grupo 1: espaço antes; grupo 2: o conteúdo.
_CITACAO = re.compile(r"(\s*)\[([^\[\]]*?(?:Fonte\s*:|Fragmento\s*#\s*\d+)[^\[\]]*)\]", re.IGNORECASE)
_PADRAO = re.compile(r"^\s*Fonte\s*:", re.IGNORECASE)
_FRAGMENTO = re.compile(r"#\s*(\d+)")
_EXTENSOES_MATERIAL = (".pdf", ".docx", ".pptx", ".txt", ".md")
_DOC_PAGINA = re.compile(
    r"([^\s,;\[\]]+\.(?:pdf|docx|pptx|txt|md))(?:\s*,\s*p(?:[aá]g(?:ina)?|\.)?\s*(\d+))?",
    re.IGNORECASE,
)

NOTA_SEM_CITACAO = "Trechos consultados (a resposta não citou a fonte): {fontes}."
# Porteiro rebaixado ([4.7]): longe da base, os trechos mais próximos não sustentam a resposta; não os lista
NOTA_SEM_EVIDENCIA = "Não encontrei evidência na base de artigos para esta pergunta: a resposta acima não tem fonte."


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
    normalizadas: int = 0                                        # citações reescritas para o formato padrão

    @property
    def alterou(self) -> bool:
        return bool(self.fora_do_contexto) or self.sem_citacao or bool(self.normalizadas)

    def resumo(self) -> str:
        if self.recusa:
            return "recusa: nada a conferir"
        partes = [f"{len(self.citadas)} artigo(s) citado(s) e presente(s) nos trechos"]
        if self.fora_do_contexto:
            partes.append(f"removida(s) citação(ões) de artigo(s) fora dos trechos: {', '.join(self.fora_do_contexto)}")
        if self.normalizadas:
            partes.append(f"{self.normalizadas} citação(ões) reescrita(s) no formato [Fonte: ...]")
        if self.sem_citacao:
            partes.append("sem citação válida: acrescentada a lista dos trechos consultados")
        return "; ".join(partes)

    def para_dict(self) -> dict:
        return {**asdict(self), "alterou": self.alterou}


def verificar(resposta: str, trechos: list[Document], *, sem_evidencia: bool = False) -> tuple[str, Verificacao]:
    """(resposta conferida, o que foi encontrado). Suporta artigos (`artigo_NN`) e PDFs (`arquivo.pdf, p. N`)."""
    if e_recusa(resposta):
        return resposta, Verificacao(recusa=True)

    ordem = [nome_fonte(d.metadata.get("source", "")) for d in trechos]  # Fragmento #1 = ordem[0]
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
    por_numero = {m.group(1).lower(): f for f in fontes if (m := _ARTIGO.search(f))}
    recebidos = set(por_numero)

    v = Verificacao()

    def conferir(m: re.Match) -> str:
        espaco, conteudo = m.group(1), m.group(2)
        numeros = [n.lower() for n in _ARTIGO.findall(conteudo)]
        if numeros:
            validos = [n for n in numeros if n in recebidos]
            # Com pelo menos um artigo recebido, a citação fica (o estudante consegue conferir); sem nenhum, sai.
            destino = v.citadas if validos else v.fora_do_contexto
            for n in validos or numeros:
                if f"artigo_{n}" not in destino:
                    destino.append(f"artigo_{n}")
            if not validos:
                return ""
            if _PADRAO.match(conteudo):
                return m.group(0)
            v.normalizadas += 1
            return f"{espaco}[Fonte: {', '.join(dict.fromkeys(por_numero[n] for n in validos))}]"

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

        if "fragmento" in conteudo.lower():  # "[Fragmento #2]": resolve pelo número do trecho
            frags = [int(n) for n in _FRAGMENTO.findall(conteudo)]
            fora = [f"fragmento_{n}" for n in frags if not 1 <= n <= len(ordem)]
            numeros_frag = [a.group(1).lower() for n in frags if 1 <= n <= len(ordem) and (a := _ARTIGO.search(ordem[n - 1]))]
            if not numeros_frag:
                v.fora_do_contexto.extend(f for f in fora if f not in v.fora_do_contexto)
                return "" if fora else m.group(0)
            if fora:
                v.fora_do_contexto.extend(f for f in fora if f not in v.fora_do_contexto)
            validos = list(dict.fromkeys(numeros_frag))
            for n in validos:
                if f"artigo_{n}" not in v.citadas:
                    v.citadas.append(f"artigo_{n}")
            v.normalizadas += 1
            return f"{espaco}[Fonte: {', '.join(dict.fromkeys(por_numero[n] for n in validos))}]"

        # Título solto ou "[Fonte: livro X]": não rastreável, mas não é um artigo/PDF inventado
        return m.group(0)

    texto = _CITACAO.sub(conferir, resposta).strip()

    if not v.citadas and fontes:
        v.sem_citacao = True
        nota = NOTA_SEM_EVIDENCIA if sem_evidencia else NOTA_SEM_CITACAO.format(fontes=", ".join(fontes))
        texto = f"{texto}\n\n{nota}"
    return texto, v
