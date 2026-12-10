"""Runner de métricas do módulo multimodal (saída em CSV, MD e JSON).

Uso (a partir de pesquisa/):
    python -m metricas.agentes.multimodal.runner                     # baseline determinístico (sem Ollama, < 1 s)
    python -m metricas.agentes.multimodal.runner --modo real --nome ollama_qwen35
    python -m metricas.agentes.multimodal.runner --modo real --com-perguntas --nome ollama_completo

Não depende de nenhum outro agente (Analysis, Validation, Communication, Research ou Maestro).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import time
import unicodedata
import urllib.request
from uuid import uuid4
from collections.abc import Callable
from pathlib import Path

from langchain_core.documents import Document

from . import metricas as mt
from .cenarios import (
    CasoExtracao,
    CasoPerguntaMaterial,
    carregar_casos_extracao,
    carregar_casos_perguntas,
)

# cenarios.py já garante `api/` no sys.path
from app.core.config import settings  # noqa: E402
from app.modules.agentes.contratos import ResultadoExtracao  # noqa: E402
from app.modules.multimodal.consulta_material import (  # noqa: E402
    PROMPT_MATERIAL_SYSTEM,
    PROMPT_MATERIAL_USER,
    responder_sobre_material,
)
from app.modules.multimodal.extrator_imagem import ExtratorImagem  # noqa: E402
from app.modules.multimodal.extrator_pdf import ExtratorPDF  # noqa: E402
from app.modules.multimodal.guardrails_arquivo import envolver_user_input  # noqa: E402
from app.modules.multimodal.repositorio_materiais import RepositorioMateriaisPgvector  # noqa: E402
from app.modules.rag.prompts import FRASE_RECUSA  # noqa: E402

RELATORIOS_DIR = Path(__file__).resolve().parents[2] / "relatorios"

ExtratorCasoFn = Callable[[CasoExtracao], ResultadoExtracao]
ResponderMaterialFn = Callable[[CasoPerguntaMaterial, CasoExtracao], tuple[str, list[Document]]]


class _EmbeddingHashLocal:
    """Embedding vetorial L2 determinístico por hashing de tokens/bigramas para ambiente sem bge-m3."""

    def __init__(self, dim: int = 1024) -> None:
        self._dim = dim

    def _vetor(self, texto: str) -> list[float]:
        norm = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
        tokens = [t for t in re.findall(r"[a-z0-9]{2,}", norm) if t not in {"de", "da", "do", "em", "na", "no", "para", "com", "que", "qual", "quais", "meu", "minha", "uma", "dos", "das"}]
        vec = [0.0] * self._dim
        for tk in tokens:
            idx = int(hashlib.md5(tk.encode("utf-8")).hexdigest(), 16) % self._dim
            vec[idx] += 1.0
        for i in range(len(tokens) - 1):
            bg = f"{tokens[i]}_{tokens[i + 1]}"
            idx = int(hashlib.md5(bg.encode("utf-8")).hexdigest(), 16) % self._dim
            vec[idx] += 1.5
        norma = math.sqrt(sum(v * v for v in vec))
        return [v / norma for v in vec] if norma > 0 else vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vetor(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vetor(text)


def _gerador_ollama_material(modelo: str) -> Callable[[str, str], str]:
    url = f"{settings.ollama_base_url.rstrip('/')}/api/chat"

    def _chamar(contexto: str, pergunta: str) -> str:
        payload = {
            "model": modelo,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.0, "num_predict": 384},
            "messages": [
                {"role": "system", "content": PROMPT_MATERIAL_SYSTEM},
                {
                    "role": "user",
                    "content": PROMPT_MATERIAL_USER.format(
                        context=envolver_user_input(contexto),
                        question=envolver_user_input(pergunta),
                    ),
                },
            ],
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            corpo = json.loads(resp.read().decode("utf-8"))
        return str(corpo.get("message", {}).get("content", "")).strip()

    return _chamar


def _extrator_fake(caso: CasoExtracao) -> ResultadoExtracao:
    """Baseline determinístico (sem LLM): devolve o gabarito versionado para exercitar todo o pipeline."""
    return ResultadoExtracao.model_validate_json(caso.esperado.model_dump_json())


def _extrator_real(caso: CasoExtracao) -> ResultadoExtracao:
    """Executa os extratores reais (`ExtratorPDF` [6.2] / `ExtratorImagem` [6.3]) no Ollama local."""
    if caso.tipo == "pdf":
        return ExtratorPDF().extrair_arquivo(
            caso.arquivo,
            estudante_id=caso.esperado.documento.estudante_id,
            semana_inicio=caso.referencia_data,
            nome_arquivo=caso.arquivo.name,
        )
    return ExtratorImagem().extrair_arquivo(
        caso.arquivo,
        estudante_id=caso.esperado.documento.estudante_id,
        semana_inicio=caso.referencia_data,
        nome_arquivo=caso.arquivo.name,
    )


def _responder_simulado(caso: CasoPerguntaMaterial, doc_caso: CasoExtracao) -> tuple[str, list[Document]]:
    """Baseline determinístico para QA sobre material (sem Ollama/pgvector)."""
    docs = [
        Document(
            page_content=texto,
            metadata={"arquivo": doc_caso.arquivo.name, "pagina": pag, "chunk_id": idx},
        )
        for idx, (pag, texto) in enumerate(sorted(doc_caso.texto_fonte.items()))
        if texto.strip()
    ]
    if caso.fora_do_material:
        return FRASE_RECUSA, []

    pag = caso.pagina_esperada or 1
    arq = caso.arquivo_esperado or doc_caso.arquivo.name
    fatos = ", ".join(caso.pontos_chave)
    resposta = f"Segundo o documento enviado, constam: {fatos} [Fonte: {arq}, p. {pag}]."
    docs_pag = [d for d in docs if d.metadata.get("pagina") == pag] or docs
    return resposta, docs_pag


def executar_extracao(
    casos: list[CasoExtracao],
    *,
    extrator_fn: ExtratorCasoFn = _extrator_fake,
    mostrar_progresso: bool = False,
) -> tuple[list[dict], dict]:
    linhas: list[dict] = []
    total = len(casos)
    for idx, caso in enumerate(casos, start=1):
        inicio = time.perf_counter()
        predito = extrator_fn(caso)
        lat_ms = (time.perf_counter() - inicio) * 1000.0
        avaliacao = mt.avaliar_extracao_caso(predito, caso, latencia_ms=lat_ms)
        linhas.append(avaliacao)
        if mostrar_progresso:
            print(
                f"  [{idx:02d}/{total:02d}] {caso.id:<36} F1={avaliacao['f1_caso']:.1%} "
                f"ANLS={avaliacao['anls_caso']:.1%} ({lat_ms:.1f} ms)",
                flush=True,
            )
    return linhas, mt.agregar_extracao(linhas)


def executar_perguntas_material(
    perguntas: list[CasoPerguntaMaterial],
    casos_extracao: list[CasoExtracao],
    *,
    modo_real: bool = False,
    responder_fn: ResponderMaterialFn | None = None,
) -> tuple[list[dict], dict]:
    por_id = {c.id: c for c in casos_extracao}
    linhas: list[dict] = []

    if responder_fn is not None or not modo_real:
        fn = responder_fn or _responder_simulado
        for p in perguntas:
            doc_caso = por_id[p.caso_extracao_id]
            inicio = time.perf_counter()
            resposta, docs = fn(p, doc_caso)
            lat_ms = (time.perf_counter() - inicio) * 1000.0
            linhas.append(mt.avaliar_resposta_material(resposta, p, docs, latencia_ms=lat_ms))
        return linhas, mt.agregar_respostas_material(linhas)

    # O modo real usa estudantes exclusivos desta execução no pgvector.
    # Usa bge-m3 se disponível no Ollama; caso contrário, usa embedding lexical local L2 (tau=1.80)
    usar_hash = True
    corte_tau = 1.80
    try:
        with urllib.request.urlopen(f"{settings.ollama_base_url.rstrip('/')}/api/tags", timeout=3) as resp:
            modelos = {m.get("name", "") for m in json.loads(resp.read().decode("utf-8")).get("models", [])}
        if any(m.startswith(settings.ollama_embedding_model) for m in modelos):
            usar_hash = False
            corte_tau = None
    except Exception:
        pass

    gerador_real = _gerador_ollama_material(settings.ollama_multimodal_model)
    repo = RepositorioMateriaisPgvector(
        database_url=settings.database_url,
        embedding_function=_EmbeddingHashLocal() if usar_hash else None,
    )
    execucao = uuid4().hex
    indexados: set[tuple[str, str]] = set()
    try:
        for p in perguntas:
            doc_caso = por_id[p.caso_extracao_id]
            est_id = f"eval_{execucao}_{doc_caso.id}"
            chave = (est_id, doc_caso.arquivo.name)
            if chave not in indexados:
                indexados.add(chave)
                repo.indexar_arquivo(est_id, doc_caso.arquivo, nome_arquivo=doc_caso.arquivo.name)

            inicio = time.perf_counter()
            res = responder_sobre_material(
                est_id,
                p.pergunta,
                repositorio=repo,
                gerador=gerador_real,
                corte_tau=corte_tau,
            )
            lat_ms = (time.perf_counter() - inicio) * 1000.0
            docs: list[Document] = []
            for t in getattr(res, "trechos", []):
                if isinstance(t, Document):
                    docs.append(t)
                else:
                    docs.append(Document(page_content=t.trecho, metadata={"arquivo": t.fonte, "pagina": t.pagina}))
            linhas.append(mt.avaliar_resposta_material(res.resposta, p, docs, latencia_ms=lat_ms))
    finally:
        for est_id in {estudante for estudante, _ in indexados}:
            repo.excluir_estudante(est_id)

    return linhas, mt.agregar_respostas_material(linhas)


def _fmt(meta: mt.Meta, valor) -> str:
    if valor is None:
        return "–"
    if meta.fmt == "pct":
        return f"{valor:.1%}"
    if meta.fmt == "pp":
        return f"{valor * 100:.1f} pp"
    if meta.fmt == "ms":
        return f"{valor:.2f} ms"
    return str(valor)


def tabela_resumo(metas: tuple[mt.Meta, ...], agregado: dict) -> str:
    linhas = ["| Métrica | Meta | Resultado | Atingiu? |", "| :-- | :-- | --: | :-: |"]
    for meta in metas:
        v = agregado.get(meta.chave)
        atingiu = "–" if v is None or meta.alvo == "–" else ("sim" if meta.ok(v) else "**não**")
        linhas.append(f"| {meta.nome} | {meta.alvo} | {_fmt(meta, v)} | {atingiu} |")
    return "\n".join(linhas)


def _salvar_csv(caminho: Path, linhas: list[dict], ignorar: tuple[str, ...] = ()) -> None:
    if not linhas:
        return
    campos = list(dict.fromkeys(k for row in linhas for k in row if k not in ignorar))
    with caminho.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)


def salvar_relatorios(
    *,
    nome: str,
    cmd: str,
    ext_linhas: list[dict],
    ext_agregado: dict,
    qa_linhas: list[dict] | None = None,
    qa_agregado: dict | None = None,
    pasta: Path = RELATORIOS_DIR,
) -> dict[str, Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    caminhos: dict[str, Path] = {}

    csv_ext = pasta / f"multimodal_{nome}.csv"
    _salvar_csv(csv_ext, ext_linhas, ignorar=("contagens", "scores_anls"))
    caminhos["csv_extracao"] = csv_ext

    if qa_linhas:
        csv_qa = pasta / f"multimodal_{nome}_perguntas.csv"
        _salvar_csv(csv_qa, qa_linhas)
        caminhos["csv_perguntas"] = csv_qa

    json_path = pasta / f"multimodal_{nome}.json"
    json_path.write_text(
        json.dumps(
            {
                "comando": cmd,
                "extracao": {"agregado": ext_agregado, "casos": ext_linhas},
                "perguntas_material": (
                    {"agregado": qa_agregado, "casos": qa_linhas} if qa_agregado is not None else None
                ),
            },
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    caminhos["json"] = json_path

    partes_md = [
        f"# Métricas do Módulo Multimodal: `{nome}`",
        "",
        f"Gerado por `{cmd}` (a partir de `pesquisa/`), sobre `casos_extracao.json` ({len(ext_linhas)} documentos/imagens)"
        + (f" e `casos_perguntas_material.json` ({len(qa_linhas)} perguntas)." if qa_linhas else "."),
        "",
        "## 1. Extração de Documentos e Imagens",
        "",
        tabela_resumo(mt.METAS_MULTIMODAL, ext_agregado),
        "",
        "### Desempenho por campo",
        "",
        "| Campo | Precisão | Recall | F1 |",
        "| :-- | --: | --: | --: |",
    ]
    for campo, stats in ext_agregado.get("por_campo", {}).items():
        partes_md.append(
            f"| `{campo}` | {stats['precisao']:.1%} | {stats['recall']:.1%} | {stats['f1']:.1%} |"
        )

    if qa_agregado:
        partes_md.extend(
            [
                "",
                "## 2. Perguntas sobre o Material Enviado ([6.4])",
                "",
                tabela_resumo(mt.METAS_PERGUNTAS_MATERIAL, qa_agregado),
            ]
        )

    md_path = pasta / f"multimodal_{nome}.md"
    md_path.write_text("\n".join(partes_md) + "\n", encoding="utf-8")
    caminhos["md"] = md_path
    return caminhos


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Runner de métricas do módulo multimodal.")
    parser.add_argument(
        "--modo",
        choices=("fake", "real"),
        default="fake",
        help="'fake' roda baseline determinístico sem Ollama; 'real' executa ExtratorPDF/ExtratorImagem no Ollama.",
    )
    parser.add_argument(
        "--com-perguntas",
        action="store_true",
        help="No modo real, também executa o RAG real de perguntas sobre material (no modo fake já roda simulado).",
    )
    parser.add_argument("--nome", default=None, help="Sufixo dos arquivos de relatório em pesquisa/metricas/relatorios/.")
    parser.add_argument("--quiet", action="store_true", help="Não imprime progresso por caso.")
    args = parser.parse_args(argv)

    nome = args.nome or ("baseline_fake" if args.modo == "fake" else "real")
    casos = carregar_casos_extracao()
    perguntas = carregar_casos_perguntas()

    extrator_fn = _extrator_fake if args.modo == "fake" else _extrator_real
    ext_linhas, ext_ag = executar_extracao(casos, extrator_fn=extrator_fn, mostrar_progresso=not args.quiet)

    qa_linhas = None
    qa_ag = None
    if args.modo == "fake" or args.com_perguntas:
        qa_linhas, qa_ag = executar_perguntas_material(
            perguntas,
            casos,
            modo_real=(args.modo == "real"),
        )

    cmd = f"python -m metricas.agentes.multimodal.runner --modo {args.modo}" + (
        " --com-perguntas" if args.com_perguntas else ""
    )
    caminhos = salvar_relatorios(
        nome=nome,
        cmd=cmd,
        ext_linhas=ext_linhas,
        ext_agregado=ext_ag,
        qa_linhas=qa_linhas,
        qa_agregado=qa_ag,
    )

    print("\n" + tabela_resumo(mt.METAS_MULTIMODAL, ext_ag))
    if qa_ag:
        print("\n" + tabela_resumo(mt.METAS_PERGUNTAS_MATERIAL, qa_ag))
    print("\nRelatórios gravados:")
    for k, p in caminhos.items():
        print(f"  - {k}: {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
