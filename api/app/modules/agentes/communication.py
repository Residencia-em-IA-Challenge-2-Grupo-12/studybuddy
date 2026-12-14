"""Agente Communication: escolhe o tom pelo check-in e escreve uma mensagem sobre a grade aprovada.

Recebe somente a PropostaGrade aprovada, o CheckIn e as Evidencia citáveis. O tom sai de
uma tabela ordenada de regras; a grade nunca é alterada pelo agente.
"""

import re
from urllib.parse import urlparse

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage

from app.core import modelos_llm as llm
from app.modules.rag.verificador import verificar

from .communication_schemas import CheckIn, Evidencia, MensagemFinal, PropostaGrade, Tom
from .prompts_communication import INSTRUCOES_TOM, PROMPT_SISTEMA, PROMPT_USUARIO

ACOLHEDOR = "acolhedor"
EQUILIBRADO = "equilibrado"
DESAFIADOR = "desafiador"
TOM_PADRAO = EQUILIBRADO

REGRAS_TOM = (
    (ACOLHEDOR, lambda c: (c.fadiga or 0) >= 4 or (c.estresse or 0) >= 4 or (c.humor is not None and c.humor <= 2)),
    (DESAFIADOR, lambda c: c.humor is not None and c.humor >= 4 and (c.sono or 0) >= 4 and c.fadiga is not None and c.fadiga <= 2 and c.estresse is not None and c.estresse <= 2),
)


def escolher_tom(checkin: CheckIn) -> Tom:
    for tom, condicao in REGRAS_TOM:
        if condicao(checkin):
            return tom
    return TOM_PADRAO


_BLOCO_DE_RACIOCINIO = re.compile(r"<think\b[^>]*>.*?</think\b[^>]*>", re.DOTALL | re.IGNORECASE)
_FECHAMENTO_ORFAO = re.compile(r"^.*?</think\b[^>]*>", re.DOTALL | re.IGNORECASE)


def limpar_raciocinio(texto: str) -> str:
    """Remove o rastro de raciocínio que alguns modelos emitem mesmo com reasoning=False."""
    texto = _BLOCO_DE_RACIOCINIO.sub("", texto)
    texto = _FECHAMENTO_ORFAO.sub("", texto)
    return texto.strip()


def _eh_link_seguro(material: str) -> bool:
    """Só http/https sem espaços nem caracteres que quebrem o Markdown viram link (bloqueia javascript:, data:...)."""
    if re.search(r"[\s()<>\[\]]", material):
        return False
    partes = urlparse(material)
    return partes.scheme.lower() in ("http", "https") and bool(partes.netloc)


def montar_plano_markdown(grade: PropostaGrade) -> str:
    linhas = ["## Seu plano da semana"]
    for bloco in grade.blocos:
        linha = f"- {bloco.dia}, {bloco.inicio}-{bloco.fim}: {bloco.disciplina}"
        if bloco.material is not None:
            if _eh_link_seguro(bloco.material):
                linha += f". Material: [Material]({bloco.material})"
            else:
                texto = re.sub(r"[\[\]()<>\r\n]+", " ", bloco.material).strip()
                linha += f". Material: {texto}" if texto else "."
        else:
            linha += "."
        linhas.append(linha)
    return "\n".join(linhas)


def links_da_grade(grade: PropostaGrade) -> list[str]:
    return list(dict.fromkeys(b.material for b in grade.blocos if b.material and _eh_link_seguro(b.material)))


def formatar_checkin(checkin: CheckIn) -> str:
    return ", ".join(
        f"{nome} {valor}/5" for nome, valor in checkin.model_dump().items() if valor is not None
    )


def formatar_evidencias(evidencias: list[Evidencia]) -> str:
    return "\n".join(f"- [Fonte: {e.fonte}] {e.trecho}" for e in evidencias)


def montar_prompt(checkin: CheckIn, tom: str, evidencias: list[Evidencia]) -> str:
    return PROMPT_USUARIO.format(
        tom=tom,
        instrucao_tom=INSTRUCOES_TOM[tom],
        checkin=formatar_checkin(checkin),
        evidencias=formatar_evidencias(evidencias),
    )


def montar_mensagem(grade: PropostaGrade, checkin: CheckIn, evidencias: list[Evidencia]) -> MensagemFinal:
    if not any(valor is not None for valor in checkin.model_dump().values()):
        texto = "Não há check-in para este planejamento. Você pode registrar como está se sentindo quando quiser."
        return MensagemFinal(tom=EQUILIBRADO, markdown=f"{texto}\n\n{montar_plano_markdown(grade)}",
                             links=links_da_grade(grade))
    tom = escolher_tom(checkin)
    pedido = montar_prompt(checkin, tom, evidencias)
    resposta = llm.communication().invoke([SystemMessage(PROMPT_SISTEMA), HumanMessage(pedido)])
    abertura = limpar_raciocinio(resposta.content)
    plano = montar_plano_markdown(grade)
    texto = f"{abertura}\n\n{plano}"
    documentos = [Document(page_content=e.trecho, metadata={"source": e.fonte}) for e in evidencias]
    texto, _ = verificar(texto, documentos)
    return MensagemFinal(tom=tom, markdown=texto, links=links_da_grade(grade))
