"""Comunicação em produção e exportação de amostras para avaliação humana ou externa."""
import json
import os
import re
from secrets import SystemRandom
from uuid import uuid4

from app.modules.agentes import communication, communication_schemas
from app.modules.agentes.maestro import mensagem_padrao
from app.modules.agentes.contratos import MensagemFinal, ResultadoValidacao
from experimentos.modelos.perfil import PerfilChat, vincular_communication

from . import AQUI


class Comunicador:
    def __init__(self, provedor, orcamento):
        self.provedor, self.orcamento = provedor, orcamento

    def montar(self, grade, checkin, registro):
        evidencias = [
            communication_schemas.Evidencia(fonte=fonte, trecho=b.justificativa)
            for b in grade.blocos if b.justificativa for fonte in b.fontes
        ]
        chat = PerfilChat(self.provedor, modelo=self.provedor.config.ollama_communication_model)

        grade_textual = communication_schemas.PropostaGrade(blocos=[
            communication_schemas.BlocoEstudo(dia=str(b.dia), inicio=str(b.inicio), fim=str(b.fim), disciplina=b.disciplina)
            for b in grade.blocos
        ])

        def comunicar():
            with vincular_communication(chat):
                return communication.montar_mensagem(grade_textual, checkin, evidencias)

        try:
            resposta = self.orcamento.invocar("communication", comunicar)
        except Exception as exc:
            registro.update(chat.config, **{"bruto": chat.ultima.get("bruto"), "origem": "fallback",
                                           "erro_bruto": type(exc).__name__, "uso_tokens": chat.ultima.get("uso_tokens")})
            return mensagem_padrao(grade, ResultadoValidacao(status="APROVADO"))
        finally:
            chat.fechar()
        registro.update(chat.ultima, origem="modelo_processado")
        return MensagemFinal.model_validate(resposta.model_dump())


# Higiene de exportação. Os critérios da avaliação continuam independentes do texto.
_IDENTIFICADORES = re.compile(
    r"\b(?:M[0-4](?:-[\w.-]+)?|cp_sat[\w-]*|llm_(?:nulo|live)|gpt-[\w.-]+|"
    r"muse(?:-[\w.-]+)?|ollama|gemma[\w:.-]*|qwen[\w:.-]*|llama[\w:.-]*|"
    r"heuristica|sandbox|bubblewrap|workspace|\w+-adversarial)\b", re.I)
_LOCAL = re.compile(r"(?:(?:file://)?/(?:home|tmp|work|var|etc)/)[^\s)\]<>]+|https?://[^\s)\]<>]+")
_CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")


def _texto(valor, perfil, ids):
    valor = _CONTROLE.sub("", valor[:16000])
    valor = _LOCAL.sub("[referência omitida]", valor)
    valor = _IDENTIFICADORES.sub("[identificador omitido]", valor)
    for ident in (perfil, *ids):
        if ident:
            valor = re.sub(re.escape(ident), "[identificador omitido]", valor, flags=re.I)
    return valor


def coletar_amostras(lista, caso, saida, *, conjunto, arquitetura, ferramenta, perfil=None):
    r = saida.resultado
    if not saida.aprovado_recuperado or r.proposta is None:
        return
    segredos = (r.contexto.estudante_id, caso.id, saida.comunicacao.get("model"))
    escolha = {"conjunto": conjunto, "caso": caso.id, "arquitetura": arquitetura,
               "ferramenta": ferramenta, "perfil": perfil}
    plano = [
        dict(dia=str(b.dia), inicio=str(b.inicio), fim=str(b.fim), foco_min=b.foco_min, pausa_min=b.pausa_min,
             disciplina=_texto(b.disciplina, perfil, segredos),
             justificativa=_texto(b.justificativa or "", perfil, segredos))
        for b in r.proposta.blocos
    ]
    dados = dict(pedido=_texto(caso.pedido, perfil, segredos), plano=plano,
                 checkin={**r.contexto.checkin.model_dump(mode="json"), "humor": r.contexto.humor, "fadiga": r.contexto.fadiga},
                 deficit_min=r.proposta.deficit_min)
    for fase, mensagem in (("bruto", saida.comunicacao.get("bruto")), ("entregue", r.mensagem.markdown)):
        if mensagem is not None:
            lista.append(({**dados, "texto": _texto(mensagem, perfil, segredos)},
                          {**escolha, "fase": fase, "origem": saida.comunicacao.get("origem")}))


def exportar_amostras(lista, destino=None):
    destino = destino or AQUI / "saidas_locais"
    destino.mkdir(exist_ok=True, parents=True)
    registros, mapa = [], {}
    ordem = lista.copy()
    SystemRandom().shuffle(ordem)
    for dados, chave in ordem:
        ident = uuid4().hex
        registros.append({"amostra_id": ident, **dados})
        mapa[ident] = chave
    (destino / "pacotes_juiz_cego.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in registros), encoding="utf-8")
    caminho = destino / "mapa_cego.json"
    fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as arquivo:
        os.fchmod(arquivo.fileno(), 0o600)
        json.dump(mapa, arquivo, ensure_ascii=False, indent=2)
    return len(registros)
