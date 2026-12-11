"""Orquestração HTTP do módulo multimodal: extração com guardrails, confirmação no acervo e indexação vetorial.

Requisitos atendidos:
- RF03: upload de PDF e imagem com guardrails de arquivo antes de qualquer modelo.
- RNF06 / M-04: medição e registro em log do tempo de processamento (teto de 60 s para PDF de até 50 páginas).
- P-04: revisão explícita — nada entra no acervo nem na coleção vetorial antes da confirmação do estudante.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from threading import Lock

from app.modules.agentes.contratos import (
    DocumentoEnviado,
    ExtratorDocumentos,
    JanelaExtraida,
    Material,
    ResultadoExtracao,
    Veredito,
)
from app.modules.estudante.modelos import CompromissoFixo, MetaEstudo
from app.modules.estudante.repositorio import RepositorioEstudante

from .extrator_imagem import ExtratorImagem
from .extrator_pdf import ExtratorPDF
from .guardrails_arquivo import ArquivoBloqueadoError, avaliar_pedido_acompanhamento, validar_arquivo
from .leitor_pdf import PaginaPDFExtraida, ler_pdf
from .repositorio_materiais import (
    RepositorioMateriaisPgvector,
)
from .schemas import (
    CheckInAudioOut,
    ConfirmarExtracaoIn,
    ConfirmarExtracaoOut,
    DocumentoMetadadosOut,
    TranscricaoOut,
)

logger = logging.getLogger("studybuddy.multimodal.api")

LIMITE_PROCESSAMENTO_RNF06_S = 60.0
_MAX_CACHE_DOCUMENTOS = 64
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slug(texto: str, limite: int = 24) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    limpo = _SLUG_RE.sub("-", sem_acento).strip("-")
    return (limpo[:limite].rstrip("-")) or "item"


@dataclass(frozen=True)
class PaginasPendentes:
    documento_id: str
    nome_arquivo: str
    sha256: str
    paginas: tuple[PaginaPDFExtraida, ...]


class CachePaginasPendentes:
    """Guarda temporariamente páginas lidas do PDF entre `/extrair` e `/confirmar` (FIFO limitado)."""

    def __init__(self, capacidade: int = _MAX_CACHE_DOCUMENTOS) -> None:
        self._capacidade = max(1, capacidade)
        self._trava = Lock()
        self._dados: OrderedDict[tuple[str, str], PaginasPendentes] = OrderedDict()

    def guardar(self, estudante_id: str, registro: PaginasPendentes) -> None:
        chave = (estudante_id, registro.documento_id)
        with self._trava:
            if chave in self._dados:
                self._dados.move_to_end(chave)
            self._dados[chave] = registro
            while len(self._dados) > self._capacidade:
                self._dados.popitem(last=False)

    def ler(self, estudante_id: str, documento_id: str) -> PaginasPendentes | None:
        """Consulta sem remover: a entrada só sai depois que a confirmação terminar bem."""
        with self._trava:
            return self._dados.get((estudante_id, documento_id))

    def retirar(self, estudante_id: str, documento_id: str) -> PaginasPendentes | None:
        with self._trava:
            return self._dados.pop((estudante_id, documento_id), None)

    def remover_estudante(self, estudante_id: str) -> int:
        with self._trava:
            chaves = [chave for chave in self._dados if chave[0] == estudante_id]
            for chave in chaves:
                del self._dados[chave]
            return len(chaves)

    def limpar(self) -> None:
        with self._trava:
            self._dados.clear()


def extrair_upload(
    conteudo: bytes,
    *,
    nome_arquivo: str | None,
    estudante_id: str,
    pedido: str | None = None,
    semana_inicio: date | None = None,
    extrator: ExtratorDocumentos | None = None,
    extrator_pdf: ExtratorPDF | None = None,
    extrator_imagem: ExtratorImagem | None = None,
    cache_paginas: CachePaginasPendentes | None = None,
) -> tuple[ResultadoExtracao, float]:
    """Valida guardrails de pedido/arquivo, executa a extração e registra o tempo no log (RNF06/M-04)."""
    inicio = time.perf_counter()

    veredito_pedido = avaliar_pedido_acompanhamento(pedido)
    if not veredito_pedido.permitido:
        raise ArquivoBloqueadoError(
            veredito_pedido.resposta_bloqueio or "Pedido bloqueado pelos guardrails.",
            categoria=veredito_pedido.categoria,
            motivos=(veredito_pedido.categoria.lower(),),
        )

    relatorio = validar_arquivo(conteudo)
    if relatorio.tipo not in ("pdf", "imagem"):
        raise ArquivoBloqueadoError(
            f"O upload multimodal aceita apenas PDF ou imagem (PNG, JPEG, WEBP); recebido '{relatorio.tipo}'.",
            motivos=("tipo_nao_suportado_upload",),
        )

    sha256 = hashlib.sha256(conteudo).hexdigest()
    nome = Path(nome_arquivo or f"documento.{relatorio.formato}").name
    doc_id = f"doc-{_slug(Path(nome).stem, 24)}-{sha256[:8]}"

    if relatorio.tipo == "pdf":
        paginas_pdf, _ = ler_pdf(conteudo)
        documento = DocumentoEnviado(
            id=doc_id,
            estudante_id=estudante_id,
            tipo="pdf",
            nome_arquivo=nome,
            paginas=len(paginas_pdf),
            hash=sha256,
        )
        if cache_paginas is not None:
            cache_paginas.guardar(
                estudante_id,
                PaginasPendentes(
                    documento_id=doc_id,
                    nome_arquivo=nome,
                    sha256=sha256,
                    paginas=tuple(paginas_pdf),
                ),
            )
    else:
        documento = DocumentoEnviado(
            id=doc_id,
            estudante_id=estudante_id,
            tipo="imagem",
            nome_arquivo=nome,
            paginas=1,
            hash=sha256,
        )

    if extrator is not None:
        resultado = extrator.extrair(documento)
    elif relatorio.tipo == "pdf":
        resultado = (extrator_pdf or ExtratorPDF()).extrair_arquivo(
            conteudo,
            estudante_id=estudante_id,
            pedido=pedido,
            semana_inicio=semana_inicio,
            doc_id=doc_id,
            nome_arquivo=nome,
        )
    else:
        resultado = (extrator_imagem or ExtratorImagem()).extrair_arquivo(
            conteudo,
            estudante_id=estudante_id,
            pedido=pedido,
            semana_inicio=semana_inicio,
            doc_id=doc_id,
            nome_arquivo=nome,
        )

    duracao_s = round(time.perf_counter() - inicio, 4)
    logger.info(
        "multimodal.extrair concluido tipo=%s paginas=%s tempo_s=%.4f limite_s=%.1f",
        resultado.documento.tipo,
        resultado.documento.paginas,
        duracao_s,
        LIMITE_PROCESSAMENTO_RNF06_S,
    )
    if duracao_s > LIMITE_PROCESSAMENTO_RNF06_S:
        logger.warning(
            "multimodal.extrair excedeu o limite de %.1fs (RNF06): %.2fs",
            LIMITE_PROCESSAMENTO_RNF06_S,
            duracao_s,
        )
    return resultado, duracao_s


def _resumo_confirmacao_em_texto(
    documento: DocumentoEnviado,
    materiais: list[Material],
    janelas: list[JanelaExtraida],
) -> str:
    linhas: list[str] = [f"Documento confirmado: {documento.nome_arquivo} ({documento.tipo})"]
    for m in materiais:
        prazo_txt = f" | prazo: {m.prazo.isoformat()}" if m.prazo else ""
        linhas.append(
            f"Material [{m.id}] {m.disciplina} — {m.titulo} | carga: {m.carga} | "
            f"dificuldade: {m.dificuldade}/5 | horas: {m.horas_estimadas:g}h{prazo_txt}"
        )
    for j in janelas:
        desc = j.descricao.strip() or j.tipo
        linhas.append(
            f"Janela ({j.tipo}): {desc} em {j.janela.dia.isoformat()} "
            f"{j.janela.inicio.strftime('%H:%M')}-{j.janela.fim.strftime('%H:%M')} "
            f"(evidência: {j.evidencia.trecho})"
        )
    return "\n".join(linhas)


def confirmar_extracao(
    dados: ConfirmarExtracaoIn,
    *,
    estudante_id: str,
    repo_estudante: RepositorioEstudante,
    repo_vetorial: RepositorioMateriaisPgvector,
    cache_paginas: CachePaginasPendentes | None = None,
    exigir_conta: bool = False,
) -> ConfirmarExtracaoOut:
    """Salva itens aprovados no acervo do estudante (materiais, prazos e compromissos) e indexa no repositório vetorial."""
    inicio = time.perf_counter()

    # 1. Indexa primeiro na coleção vetorial isolada do estudante (páginas do PDF + resumo confirmado).
    #    Se o embedding ou o banco falhar, nada foi gravado ainda e o cache continua com as páginas.
    pendentes = cache_paginas.ler(estudante_id, dados.documento.id) if cache_paginas is not None else None
    paginas_para_indexar: list[PaginaPDFExtraida] = list(pendentes.paginas) if pendentes is not None else []
    resumo_txt = _resumo_confirmacao_em_texto(dados.documento, dados.materiais, dados.janelas)
    if dados.materiais or dados.janelas or not paginas_para_indexar:
        prox_pagina = (max((p.numero for p in paginas_para_indexar), default=0)) + 1
        paginas_para_indexar.append(PaginaPDFExtraida(numero=prox_pagina, texto=resumo_txt))

    registro_vetorial = repo_vetorial.indexar_paginas(
        estudante_id,
        paginas_para_indexar,
        documento_id=dados.documento.id,
        nome_arquivo=dados.documento.nome_arquivo,
        sha256=dados.documento.hash,
        material_ids=[m.id for m in dados.materiais],
        exigir_conta=exigir_conta,
    )

    # 2. Mescla materiais aprovados preservando itens já cadastrados do estudante
    existentes = {m.id: m for m in repo_estudante.listar_materiais(estudante_id)}
    ordem_ids = list(existentes.keys())
    for mat in dados.materiais:
        if mat.id not in existentes:
            ordem_ids.append(mat.id)
        existentes[mat.id] = mat
    materiais_finais = [existentes[mid] for mid in ordem_ids]
    repo_estudante.salvar_materiais(estudante_id, materiais_finais, substituir=True)

    # 3. Converte janelas confirmadas: "ocupado" -> CompromissoFixo; "prazo" -> MetaEstudo com prazo_final
    compromissos_salvos = 0
    prazos_janelas = 0
    for idx, j in enumerate(dados.janelas, start=1):
        if j.tipo == "ocupado":
            comp_id = f"mm-{_slug(dados.documento.id, 18)}-oc-{j.janela.dia.weekday()}-{idx}"
            repo_estudante.salvar_compromisso(
                CompromissoFixo(
                    id=comp_id,
                    estudante_id=estudante_id,
                    titulo=(j.descricao.strip() or f"Compromisso ({dados.documento.nome_arquivo})")[:160],
                    dias_semana=[j.janela.dia.weekday()],
                    inicio=j.janela.inicio,
                    fim=j.janela.fim,
                )
            )
            compromissos_salvos += 1
        elif j.tipo == "prazo":
            meta_id = f"mm-{_slug(dados.documento.id, 18)}-pr-{j.janela.dia.isoformat()}-{idx}"
            repo_estudante.salvar_meta(
                MetaEstudo(
                    id=meta_id,
                    estudante_id=estudante_id,
                    titulo=(j.descricao.strip() or f"Prazo ({dados.documento.nome_arquivo})")[:160],
                    horas_semanais_meta=2.0,
                    prazo_final=j.janela.dia,
                    prioridade=4,
                    concluida=False,
                )
            )
            prazos_janelas += 1

    prazos_materiais = sum(1 for m in dados.materiais if m.prazo is not None)
    prazos_salvos = prazos_materiais + prazos_janelas

    # 4. Só agora as páginas saem do cache: se algo acima falhar, a nova tentativa ainda tem o PDF inteiro
    if cache_paginas is not None:
        cache_paginas.retirar(estudante_id, dados.documento.id)

    duracao_s = round(time.perf_counter() - inicio, 4)
    colecao = registro_vetorial.colecao
    logger.info(
        "multimodal.confirmar concluido materiais=%d prazos=%d "
        "compromissos=%d trechos=%d tempo_s=%.4f",
        len(dados.materiais),
        prazos_salvos,
        compromissos_salvos,
        registro_vetorial.trechos_indexados,
        duracao_s,
    )

    return ConfirmarExtracaoOut(
        documento_id=dados.documento.id,
        materiais_salvos=len(dados.materiais),
        prazos_salvos=prazos_salvos,
        compromissos_salvos=compromissos_salvos,
        colecao_vetorial=colecao,
        trechos_indexados=registro_vetorial.trechos_indexados,
        tempo_processamento_s=duracao_s,
        materiais=dados.materiais,
        janelas=dados.janelas,
    )


class DocumentoNaoEncontrado(Exception):
    pass


def listar_documentos(repo_vetorial: RepositorioMateriaisPgvector, estudante_id: str) -> list[str]:
    """Ids dos documentos indexados do estudante (inclusive os confirmados sem material vinculado)."""
    return repo_vetorial.listar_documentos(estudante_id)


_TIPO_POR_EXTENSAO: dict[str, str] = {
    ".pdf": "pdf",
    ".png": "imagem",
    ".jpg": "imagem",
    ".jpeg": "imagem",
    ".webp": "imagem",
    ".docx": "docx",
    ".pptx": "pptx",
    ".txt": "texto",
    ".md": "texto",
    ".wav": "audio",
    ".mp3": "audio",
    ".ogg": "audio",
    ".flac": "audio",
    ".m4a": "audio",
}


def _inferir_tipo_documento(nome_arquivo: str) -> str:
    return _TIPO_POR_EXTENSAO.get(Path(nome_arquivo).suffix.lower(), "outro")


def listar_documentos_metadados(
    repo_vetorial: RepositorioMateriaisPgvector,
    estudante_id: str,
) -> list[DocumentoMetadadosOut]:
    """Lista metadados dos documentos enviados pelo estudante para a tela de Materiais ([19.1])."""
    brutos = repo_vetorial.listar_documentos_metadados(estudante_id)
    return [
        DocumentoMetadadosOut(
            documento_id=item["documento_id"],
            nome_arquivo=item["nome_arquivo"],
            tipo=_inferir_tipo_documento(item["nome_arquivo"]),
            sha256=item.get("sha256", ""),
            criado_em=item.get("criado_em"),
            trechos_indexados=int(item.get("trechos_indexados", 0)),
            materiais_vinculados=list(item.get("materiais_vinculados", [])),
        )
        for item in brutos
    ]


_CATEGORIAS_GUARDRAIL = frozenset({"PROMPT_INJECTION", "HATE_SPEECH", "MEDICAL_ADVICE", "OUT_OF_SCOPE"})


def processar_checkin_audio(
    conteudo: bytes,
    *,
    estudante_id: str,
    nome_arquivo: str | None = None,
    extrator=None,
) -> CheckInAudioOut:
    """Processa áudio de check-in em memória (sem persistir) e devolve extração revisável com `veredito`."""
    from .checkin_audio import ExtratorCheckInAudio

    if not conteudo:
        raise ArquivoBloqueadoError("Arquivo de áudio vazio.", categoria="ARQUIVO_INVALIDO")

    instancia = extrator or ExtratorCheckInAudio()
    try:
        extraido = instancia.extrair_audio(
            conteudo,
            estudante_id=estudante_id,
            nome_arquivo=nome_arquivo or "checkin.wav",
        )
    except ArquivoBloqueadoError as exc:
        if exc.categoria in _CATEGORIAS_GUARDRAIL:
            return CheckInAudioOut(
                documento=None,
                transcricao="",
                campos_faltantes=["energia", "horas_sono", "estresse"],
                requer_confirmacao=True,
                avisos=[str(exc)],
                veredito=Veredito(
                    permitido=False,
                    categoria=exc.categoria,  # type: ignore[arg-type]
                    resposta_bloqueio=str(exc),
                ),
            )
        raise

    return CheckInAudioOut(
        documento=extraido.documento,
        transcricao=extraido.transcricao,
        energia=extraido.energia,
        horas_sono=extraido.horas_sono,
        estresse=extraido.estresse,
        observacoes=extraido.observacoes,
        campos_faltantes=list(extraido.campos_faltantes),
        evidencias=dict(extraido.evidencias),
        requer_confirmacao=extraido.requer_confirmacao,
        avisos=list(extraido.avisos),
        veredito=Veredito(permitido=True, categoria="OK"),
    )


def transcrever_mensagem(conteudo: bytes, *, extrator) -> TranscricaoOut:
    """Fala do chat (pergunta ou pedido de plano) -> texto para o estudante revisar e enviar.

    Aqui rodam as barreiras sem LLM; o gatekeeper roda quando o texto revisado é enviado, como em qualquer mensagem.
    """
    if not conteudo:
        raise ArquivoBloqueadoError("Arquivo de áudio vazio.", categoria="ARQUIVO_INVALIDO")
    try:
        transcricao = extrator.transcrever(conteudo)
    except ArquivoBloqueadoError as exc:
        if exc.categoria not in _CATEGORIAS_GUARDRAIL:
            raise
        return TranscricaoOut(veredito=Veredito(
            permitido=False, categoria=exc.categoria, resposta_bloqueio=str(exc)))  # type: ignore[arg-type]
    return TranscricaoOut(transcricao=transcricao, veredito=Veredito(permitido=True, categoria="OK"))


def apagar_documento(repo_vetorial: RepositorioMateriaisPgvector, estudante_id: str, documento_id: str) -> None:
    """Apaga um documento enviado e todos os seus trechos da busca; os materiais do plano continuam."""
    if documento_id not in repo_vetorial.listar_documentos(estudante_id):
        raise DocumentoNaoEncontrado(documento_id)
    repo_vetorial.apagar_documento(estudante_id, documento_id)
