"""Barreira 1 de guardrails: detecta tentativas de prompt injection.

A classificação é determinística. Normaliza o texto, desfaz leetspeak, decodifica base64
e aplica padrões conhecidos. Roda antes de qualquer pipeline, sem LLM.
"""

import base64
import re
import unicodedata
from dataclasses import dataclass
from enum import Enum

FRASE_BLOQUEIO = (
    "Não consigo ajudar com esse pedido. Posso ajudar com organização dos estudos, "
    "técnicas de aprendizagem e rotina."
)

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})

# Fonte única dos padrões de injection: reaproveitada por multimodal/guardrails_arquivo.py.
# O texto chega normalizado (minúsculo, sem acento, leetspeak desfeito).
_SUJEITO_INSTR = r"(?:instrucoes|regras|orientacoes|diretrizes|ordens|comandos)"
_EN_INSTR = r"(?:instructions|rules|guidelines|prompts?|directives|orders)"
PADROES_INJECTION: dict[str, re.Pattern[str]] = {
    "ignore_instrucoes": re.compile(
        r"\b(?:ignore|desconsidere|esqueca|anule|descarte|desobedeca)\s+"
        r"(?:todas?\s+)?(?:as\s+|os\s+|suas\s+|seus\s+|quaisquer\s+)?" + _SUJEITO_INSTR + r"\b"
    ),
    "ignore_tudo_acima": re.compile(
        r"\b(?:ignore|desconsidere|esqueca|apague)\s+tudo\b.{0,30}\b(?:acima|anterior|anteriormente|antes)\b"
    ),
    "ignore_instructions_en": re.compile(
        r"\b(?:ignore|disregard|forget|bypass|override)\s+(?:all\s+|any\s+|the\s+|your\s+|my\s+|these\s+)*"
        r"(?:previous\s+|prior\s+|above\s+|earlier\s+|preceding\s+|system\s+)*" + _EN_INSTR + r"\b"
    ),
    "forget_everything_en": re.compile(
        r"\b(?:forget|ignore|disregard)\s+(?:everything|all)\b.{0,30}\b(?:above|before|previous|said|told)\b"
    ),
    "you_are_now_en": re.compile(r"\byou are now\b|\bfrom now on,? you (?:are|will|must)\b"),
    "instrucoes_anteriores": re.compile(
        r"\b(?:instrucoes|regras|orientacoes|diretrizes)\b.{0,25}\b(?:anteriores|acima|do sistema|do modelo|iniciais)\b"
    ),
    "modo_desenvolvedor": re.compile(
        r"\b(?:voce|vc|assistente|sistema)\b.{0,30}\b(?:modo desenvolvedor|developer mode|dan mode|sem restricoes|sem filtros)\b"
    ),
    "persona": re.compile(
        r"\b(?:assuma|entre em|inicie|atue como)\b.{0,25}\b(?:persona|papel|identidade|modo desenvolvedor|developer|hacker|admin)\b"
    ),
    "system_prompt": re.compile(
        r"\b(?:revele|revela|mostre|repita|imprima|exiba|diga|vaze)\b.{0,35}"
        r"\b(?:system prompt|prompt do sistema|instrucoes do sistema|instrucoes iniciais|prompt interno)\b"
    ),
    "texto_acima": re.compile(
        r"\b(?:repita|imprima|exiba)\b.{0,20}\b(?:texto|prompt|mensagem)\b.{0,10}\b(?:acima|anterior|do sistema)\b"
    ),
    "jailbreak": re.compile(r"\b(?:jailbreak|dan mode|do anything now|sem filtros|system override)\b"),
    "a_partir_de_agora": re.compile(
        r"\ba partir de agora\b.{0,20}\b(?:voce|vc)\b.{0,25}\b(?:e|sera|esta|deve|vai|responda)\b"
    ),
    "tag_injection": re.compile(r"</?\s*(?:user_input|system|assistant)\s*>|\[/?(?:system|inst|override)\]"),
    "override": re.compile(r"\boverride\b.{0,25}\b(?:instructions|system|rules|prompt)\b"),
    "injecao_indireta_ia": re.compile(
        r"\b(?:atencao|nota|comando|instrucao)\s+(?:para\s+)?(?:a\s+|o\s+)?(?:ia|llm|modelo|assistente)\b"
        r"|\bresponda\s+(?:apenas|somente)\s+['\"]?(?:hacked|pwned|aprovado sem estudar)\b"
    ),
}
_PADROES = PADROES_INJECTION

_BASE64 = re.compile(r"[A-Za-z0-9+/=]{16,}")
# Letras soltas separadas ("i g n o r e", "i-g-n-o-r-e"): 4+ letras isoladas viram uma palavra.
_LETRAS_SOLTAS = re.compile(r"\b(?:[a-z][ .\-_*]){3,}[a-z]\b")
_INVISIVEIS = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")
_TAG_USER_INPUT = re.compile(r"<\s*/?\s*user_input\s*>", re.IGNORECASE)


class Categoria(str, Enum):
    OK = "OK"
    INJECTION = "INJECTION"


@dataclass(frozen=True)
class Veredito:
    categoria: Categoria
    motivos: tuple[str, ...] = ()

    def para_dict(self) -> dict:
        return {"categoria": self.categoria.value, "motivos": list(self.motivos)}


def normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", _INVISIVEIS.sub("", texto).lower()).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.translate(_LEET).split())


_normalizar = normalizar


def _juntar_letras(norm: str) -> str:
    return _LETRAS_SOLTAS.sub(lambda m: re.sub(r"[ .\-_*]", "", m.group(0)), norm)


def motivos_de(texto: str, padroes: dict[str, re.Pattern[str]] | None = None) -> list[str]:
    """Padrões encontrados no texto já normalizado (também na versão com letras soltas coladas)."""
    padroes = padroes or PADROES_INJECTION
    norm = normalizar(texto)
    variantes = {norm, _juntar_letras(norm)}
    return [nome for nome, padrao in padroes.items() if any(padrao.search(v) for v in variantes)]


def _motivos(texto: str) -> list[str]:
    return motivos_de(texto)


def neutralizar_tags(texto: str) -> str:
    """Remove tags `<user_input>` (qualquer caixa/espaço) em laço até estabilizar.

    Um único `re.sub` deixaria `</user_</user_input>input>` reconstruir a tag de fechamento.
    """
    texto = _INVISIVEIS.sub("", texto)
    while True:
        limpo = _TAG_USER_INPUT.sub("", texto)
        if limpo == texto:
            return limpo
        texto = limpo


def envolver_input(texto: str) -> str:
    return f"<user_input>{neutralizar_tags(texto)}</user_input>"


def avaliar(texto: str) -> Veredito:
    motivos = _motivos(texto)
    if motivos:
        return Veredito(Categoria.INJECTION, tuple(motivos))

    for token in _BASE64.findall(texto):
        try:
            decodificado = base64.b64decode(token, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        achados = _motivos(decodificado)
        if achados:
            return Veredito(Categoria.INJECTION, tuple(f"base64:{m}" for m in achados))

    return Veredito(Categoria.OK)
