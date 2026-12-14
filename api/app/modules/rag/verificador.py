"""Confere cada referência de uma resposta contra os trechos entregues ao modelo."""

import re
import unicodedata
from dataclasses import asdict, dataclass, field

from langchain_core.documents import Document

from .fontes import ID_ARTIGO as _ARTIGO
from .fontes import nome_fonte
from .prompts import FRASE_RECUSA

_CITACAO = re.compile(r"(\s*)\[([^\[\]]*?(?:Fonte\s*:|Fragmento\s*#)[^\[\]]*)(\]|(?=\[|\Z))", re.IGNORECASE)
_FONTE = re.compile(r"\bFonte\s*:\s*", re.IGNORECASE)
_CABECALHO = re.compile(r"^\s*Fragmento\s*#\s*\d+\s*:\s*", re.IGNORECASE)
_FRAGMENTO = re.compile(r"(?:Fragmento\s*)?#\s*(\d+)", re.IGNORECASE)
_IDENTIFICADOR = re.compile(r"card_[\w-]+|material_pagina_[\w-]+|[\w-]+:p\d+", re.IGNORECASE)
_EXTENSOES_MATERIAL = (".pdf", ".docx", ".pptx", ".txt", ".md")
_PAGINA = re.compile(r"p(?:[aá]g(?:ina)?\.?|\.)?\s*(\d+)", re.IGNORECASE)
_PAGINA_PARENTESES_FIM = re.compile(
    rf"\s*\(\s*({_PAGINA.pattern}(?:\s*[,;]\s*{_PAGINA.pattern})*)\s*\)$",
    re.IGNORECASE,
)
_SEPARADOR = re.compile(
    r"[()]|\s*[,;|]\s*|\s+e\s+(?=(?:artigo_|card_|material_pagina_|#|p\.\s*\d))", re.IGNORECASE,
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
    malformada: bool = False
    citadas: list[str] = field(default_factory=list)            # IDs citados e presentes nos trechos
    fora_do_contexto: list[str] = field(default_factory=list)   # referências removidas
    sem_citacao: bool = False                                    # não sobrou nenhuma citação válida
    normalizadas: int = 0                                        # citações reescritas para o formato padrão

    recusa_parcial: bool = False

    @property
    def alterou(self) -> bool:
        return bool(self.fora_do_contexto) or self.sem_citacao or bool(self.normalizadas)

    def resumo(self) -> str:
        if self.recusa:
            return "recusa: nada a conferir"
        partes = [f"{len(self.citadas)} fonte(s) citada(s) e presente(s) nos trechos"]
        if self.fora_do_contexto:
            partes.append(f"removida(s) referência(s) fora dos trechos: {', '.join(self.fora_do_contexto)}")
        if self.normalizadas:
            partes.append(f"{self.normalizadas} citação(ões) reescrita(s) no formato [Fonte: ...]")
        if self.sem_citacao:
            partes.append("sem citação válida: acrescentada a lista dos trechos consultados")
        return "; ".join(partes)

    def para_dict(self) -> dict:
        return {**asdict(self), "alterou": self.alterou}


def _id_fonte(rotulo: str) -> str | None:
    nome = nome_fonte(rotulo)
    if (artigo := _ARTIGO.match(nome)) and re.fullmatch(r"[\w.-]+", nome):
        return f"artigo_{artigo.group(1).lower()}"
    id_ = nome.removesuffix(".txt").lower()
    return id_ if _IDENTIFICADOR.fullmatch(id_) else None


def _separar_referencias(referencias: str) -> list[str]:
    tokens = []
    inicio = profundidade = 0
    for separador in _SEPARADOR.finditer(referencias):
        if separador.group() == "(":
            profundidade += 1
        elif separador.group() == ")":
            profundidade = max(0, profundidade - 1)
        elif profundidade == 0:
            tokens.append(referencias[inicio:separador.start()].strip())
            inicio = separador.end()
    tokens.append(referencias[inicio:].strip())
    return tokens


def _catalogar(trechos: list[Document]) -> tuple[dict[str, str], list[tuple[str, str] | None]]:
    recebidos: dict[str, str] = {}
    ordem = []
    for d in trechos:
        meta = d.metadata
        nome = nome_fonte(meta.get("arquivo") or meta.get("source") or "")
        id_ = _id_fonte(nome)
        principal = None
        if id_:
            principal = id_, nome if id_.startswith("artigo_") else id_
        elif nome.lower().endswith(_EXTENSOES_MATERIAL):
            recebidos.setdefault(nome.lower(), nome)
            pagina = meta.get("pagina")
            if pagina is None:
                principal = nome.lower(), nome
            else:
                rotulo = f"{nome}, p. {int(pagina)}"
                principal = rotulo.lower(), rotulo
                if meta.get("documento_id"):
                    id_pagina = f"{meta['documento_id']}:p{int(pagina)}".lower()
                    recebidos.setdefault(id_pagina, id_pagina)
        for extra in (meta.get("fonte_id"), meta.get("card_id"), d.id):
            if extra and _IDENTIFICADOR.fullmatch(extra):
                recebidos.setdefault(extra.lower(), extra)
                if principal is None:
                    principal = extra.lower(), extra
        if principal:
            recebidos.setdefault(*principal)
        ordem.append(principal)
    return recebidos, ordem


def verificar(resposta: str, trechos: list[Document], *, sem_evidencia: bool = False) -> tuple[str, Verificacao]:
    """Mantém referências resolvidas, incluindo IDs de artigo, cartão e arquivo/página."""
    tem_recusa = e_recusa(resposta)
    if tem_recusa and (sem_evidencia or not trechos):
        return resposta, Verificacao(recusa=True)

    v = Verificacao()
    recebidos, ordem = _catalogar(trechos)

    def conferir(m: re.Match) -> str:
        espaco, conteudo, fechamento = m.groups()
        if not fechamento or re.search(r"Fragmento\s*#(?!\s*\d+\b)|Fonte\s*:\s*(?:$|[,;])", conteudo, re.I):
            v.malformada = True
            v.fora_do_contexto.append(conteudo)
            return ""
        partes = _FONTE.split(conteudo, maxsplit=1)
        fonte_direta = len(partes) == 2 and not partes[0].strip()
        referencias = partes[-1].strip() if len(partes) == 2 else _CABECALHO.sub("", conteudo).strip()
        referencias = re.split(r"\s*\|\s*Chunk ID\s*:", referencias, maxsplit=1, flags=re.IGNORECASE)[0]
        rotulos = []

        def registrar(chave: str, rotulo: str | None) -> None:
            if rotulo is not None:
                identificador = _id_fonte(chave) or rotulo
                if identificador not in v.citadas:
                    v.citadas.append(identificador)
                rotulos.append(rotulo)
            elif chave not in v.fora_do_contexto:
                v.fora_do_contexto.append(chave)

        ultimo_arquivo = None
        tokens = _separar_referencias(referencias)
        for i, token in enumerate(tokens):
            if not token:
                continue
            if (frag := _FRAGMENTO.fullmatch(token)):
                n = int(frag.group(1))
                chave, rotulo = f"fragmento_{n}", None
                if 1 <= n <= len(ordem):
                    chave, rotulo = ordem[n - 1] or (chave, f"Fragmento #{n}")
            elif (pagina := _PAGINA.fullmatch(token)) and ultimo_arquivo:
                chave = f"{ultimo_arquivo}, p. {int(pagina.group(1))}"
                rotulo = recebidos.get(chave.lower())
            elif (artigos := list(_ARTIGO.finditer(token))) and (
                len(artigos) > 1 or artigos[0].start() == 0 or token[artigos[0].start() - 1] in "/\\"
            ):
                ultimo_arquivo = None
                for artigo in artigos:
                    chave = f"artigo_{artigo.group(1).lower()}"
                    rotulo = recebidos.get(chave)
                    if rotulo and fonte_direta and len(artigos) == 1:
                        rotulo = token[artigo.start():]
                    registrar(chave, rotulo)
                continue
            else:
                paginas_par = None
                if (m_par := _PAGINA_PARENTESES_FIM.search(token)):
                    candidato_base = token[:m_par.start()].strip()
                    if _id_fonte(candidato_base) is None and nome_fonte(candidato_base).lower().endswith(_EXTENSOES_MATERIAL):
                        token = candidato_base
                        paginas_par = [int(p.group(1)) for p in _PAGINA.finditer(m_par.group(1))]
                id_fonte = _id_fonte(token)
                chave = id_fonte or token
                nome = nome_fonte(token)
                ultimo_arquivo = nome if id_fonte is None and nome.lower().endswith(_EXTENSOES_MATERIAL) else None
                if ultimo_arquivo:
                    if paginas_par:
                        for num_pag in paginas_par:
                            chave_pag = f"{ultimo_arquivo}, p. {num_pag}"
                            registrar(chave_pag, recebidos.get(chave_pag.lower()))
                        continue
                    chave = ultimo_arquivo
                    if i + 1 < len(tokens) and _PAGINA.fullmatch(tokens[i + 1]):
                        continue
                rotulo = recebidos.get(chave.lower())
            registrar(chave, rotulo)

        if not referencias:
            if conteudo not in v.fora_do_contexto:
                v.fora_do_contexto.append(conteudo)
        if not rotulos:
            return ""
        # Uma fonte anexada à própria recusa não sustenta uma resposta parcial.
        if tem_recusa and not v.recusa_parcial:
            prefixo = resposta[:m.start()].strip()
            v.recusa_parcial = bool(prefixo) and not e_recusa(prefixo)
        if rotulos == [conteudo] and _FRAGMENTO.fullmatch(conteudo):
            return m.group(0)
        formatada = f"{espaco}[Fonte: {', '.join(dict.fromkeys(rotulos))}]"
        if formatada != m.group(0):
            v.normalizadas += 1
        return formatada

    texto = _CITACAO.sub(conferir, resposta).strip()
    if tem_recusa and not v.recusa_parcial:
        return resposta, Verificacao(recusa=True)
    fontes = list(dict.fromkeys(item[1] for item in ordem if item))
    if not v.citadas and fontes:
        v.sem_citacao = True
        nota = NOTA_SEM_EVIDENCIA if sem_evidencia else NOTA_SEM_CITACAO.format(fontes=", ".join(fontes))
        texto = f"{texto}\n\n{nota}"
    return texto, v
