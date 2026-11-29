"""Perguntas sobre o material enviado pelo estudante ([6.4]).

Fluxo:
1. Busca trechos apenas na coleção isolada `materiais_<estudante_id>` do ChromaDB.
2. Porteiro de distância L2: se não houver trechos ou se `d1 > tau`, recusa sem chamar LLM.
3. Gera resposta fundamentada citando `[Fonte: arquivo.pdf, p. N]`.
4. Passa pelo verificador determinístico de citações (`rag/verificador.py`), removendo qualquer
   citação de arquivo ou página que o modelo não recebeu.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage

from app.modules.rag import llm, repository
from app.modules.rag.classico import conferir_citacoes
from app.modules.rag.fontes import nome_fonte
from app.modules.rag.prompts import FRASE_RECUSA
from app.modules.rag.resultado import Cronometro, Evento, Resultado

from .repositorio_materiais import RepositorioMateriaisChroma

logger = logging.getLogger("studybuddy.multimodal.qa")

PROMPT_MATERIAL_SYSTEM = """Você é o assistente de estudos do StudyBuddy respondendo ESTRITAMENTE sobre os materiais enviados pelo estudante (PDFs de ementa, cronograma, apostila ou slides).

Regras obrigatórias:
1. Use APENAS as informações presentes nos fragmentos do CONTEXTO DO MATERIAL abaixo. Não invente tópicos, datas, horários nem utilize conhecimento externo.
2. Se a resposta não estiver contida nos trechos recuperados, responda exatamente:
   "Não encontrei informações suficientes na base de conhecimento para responder a essa pergunta."
3. Cite obrigatoriamente o arquivo e a página exatos no formato [Fonte: nome_arquivo.pdf, p. N] em cada afirmação ou tópico."""

PROMPT_MATERIAL_USER = """CONTEXTO DO MATERIAL DO ESTUDANTE:
{context}

PERGUNTA DO ESTUDANTE:
{question}

RESPOSTA FUNDAMENTADA COM CITAÇÕES [Fonte: arquivo.pdf, p. N]:"""

GeradorMaterial = Callable[[str, str], str]


def formatar_trechos_material(docs: list[Document]) -> str:
    """Formata os trechos recuperados exibindo explicitamente `[Fonte: arquivo.pdf, p. N]`."""
    partes: list[str] = []
    for idx, doc in enumerate(docs, start=1):
        arq = nome_fonte(doc.metadata.get("arquivo") or doc.metadata.get("source", "documento.pdf"))
        pag = doc.metadata.get("pagina", "?")
        chunk_id = doc.metadata.get("chunk_id", 0)
        partes.append(f"--- [Fragmento #{idx} | Fonte: {arq}, p. {pag} | Chunk ID: {chunk_id}] ---\n{doc.page_content}")
    return "\n\n".join(partes)


def gerar_resposta_material(contexto: str, pergunta: str) -> str:
    mensagens = [
        SystemMessage(content=PROMPT_MATERIAL_SYSTEM),
        HumanMessage(content=PROMPT_MATERIAL_USER.format(context=contexto, question=pergunta)),
    ]
    return llm.gerador().invoke(mensagens).content


def _barrada_material(d1: float, corte_tau: float | None) -> tuple[bool, float | None]:
    tau = corte_tau if corte_tau is not None else repository.corte_porteiro()
    return (tau is not None and d1 > tau), tau


def responder_sobre_material(
    estudante_id: str,
    pergunta: str,
    *,
    repositorio: RepositorioMateriaisChroma,
    gerador: GeradorMaterial | None = None,
    corte_tau: float | None = None,
    k: int | None = None,
) -> Resultado:
    """Responde uma pergunta buscando exclusivamente na coleção `materiais_<estudante_id>`."""
    inicio = time.perf_counter()
    r = Resultado(pipeline="materiais", pergunta=pergunta)

    with Cronometro() as c:
        pares = repositorio.buscar(estudante_id, pergunta, k=k)
    r.trechos = [d for d, _ in pares]
    r.d1 = pares[0][1] if pares else None

    if not pares:
        r.barrada_pelo_porteiro = True
        r.resposta = FRASE_RECUSA
        r.rastro.append(
            Evento(
                "Porteiro",
                "recusou por falta de material",
                f"nenhum trecho encontrado na coleção do estudante '{estudante_id}'; 0 chamadas ao LLM",
                c.segundos,
            )
        )
        r.latencia_s = round(time.perf_counter() - inicio, 2)
        return r

    barrada, tau = _barrada_material(r.d1, corte_tau)
    if barrada:
        r.barrada_pelo_porteiro = True
        r.resposta = FRASE_RECUSA
        r.rastro.append(
            Evento(
                "Porteiro",
                "recusou pelo porteiro",
                f"d1={r.d1:.3f} > tau={tau:.3f} (fora do material do estudante); 0 chamadas ao LLM",
                c.segundos,
            )
        )
        r.latencia_s = round(time.perf_counter() - inicio, 2)
        return r

    r.rastro.append(
        Evento(
            "BuscaMaterial",
            "recuperou trechos do material",
            f"d1={r.d1:.3f}; {len(r.trechos)} trecho(s) da coleção do estudante '{estudante_id}'",
            c.segundos,
        )
    )

    fn_gerar = gerador or gerar_resposta_material
    with Cronometro() as c:
        r.resposta = fn_gerar(formatar_trechos_material(r.trechos), pergunta)
    r.chamadas_llm = 1
    r.rastro.append(Evento("GeradorMaterial", "respondeu com citações do PDF", f"{len(r.resposta)} caracteres", c.segundos))

    conferir_citacoes(r)
    r.latencia_s = round(time.perf_counter() - inicio, 2)
    return r
