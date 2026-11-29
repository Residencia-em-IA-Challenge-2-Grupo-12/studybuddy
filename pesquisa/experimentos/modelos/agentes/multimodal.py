"""Plugin Multimodal na harness de modelos locais ([0.3] / [6.0]).

Avalia modelos locais de visão do Ollama na extração estruturada de documentos acadêmicos
(PDFs escaneados, PDFs híbridos e imagens: tabelas, fotos tortas, texto pequeno, grades e
comunicados) usando as fixtures da [6.1] (`api/tests/fixtures/multimodal/`).

Métricas medidas (além de JSON válido, latência média/p95 e RAM/VRAM da harness):
- precisao_campos / recall_campos / f1_campos: precisão, recall e F1 macro nos 4 campos
  (disciplina, prazo, tipo e horário) contra o gabarito;
- disc_p, disc_r, prazo_p, prazo_r, tipo_p, tipo_r, hor_p, hor_r: detalhamento por campo;
- datas_exatas: % dos prazos do gabarito extraídos com a data ISO exata (YYYY-MM-DD);
- evidencia_valida: % dos itens extraídos cuja evidência textual aparece no documento.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from ..rodar import API_DIR, Caso, Config  # coloca api/ no sys.path

from app.modules.multimodal.contratos import ExtracaoDocumento, ItemExtraido
from app.modules.multimodal.prompts import montar_prompt_extracao

FIXTURES = API_DIR / "tests" / "fixtures" / "multimodal"
GABARITO_PATH = Path(__file__).resolve().parents[1] / "fixtures_multimodal.json"

_DATA_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HORA = re.compile(r"(\d{1,2})\s*(?:h|:)\s*(\d{2})?", re.IGNORECASE)
_TOKENS_ALNUM = re.compile(r"[a-z0-9]{2,}")


def normalizar_texto(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    limpo = re.sub(r"[^a-z0-9:/\-\s]", " ", sem_acento)
    return " ".join(limpo.split())


def normalizar_horario(valor: str | None) -> str | None:
    if not valor:
        return None
    achados = _HORA.findall(valor)
    if not achados:
        return None
    horas = [f"{int(h):02d}:{int(m or '00'):02d}" for h, m in achados[:2]]
    if len(horas) == 2:
        return f"{horas[0]}-{horas[1]}"
    return horas[0]


def normalizar_data_exata(valor: str | None) -> str | None:
    if not valor:
        return None
    s = valor.strip()
    return s if _DATA_ISO.match(s) else None


def disciplina_coincide(pred: str | None, ref: str | None) -> bool:
    if not pred or not ref:
        return False
    p = normalizar_texto(pred)
    r = normalizar_texto(ref)
    if p == r:
        return True
    # Remove separadores comuns ou sufixos de observação mantendo o núcleo da disciplina
    if r in p or p in r:
        menor = min(len(p), len(r))
        maior = max(len(p), len(r))
        if menor >= 6 and (menor / maior) >= 0.70:
            return True
    tp = set(_TOKENS_ALNUM.findall(p))
    tr = set(_TOKENS_ALNUM.findall(r))
    if not tp or not tr:
        return False
    jaccard = len(tp & tr) / len(tp | tr)
    return jaccard >= 0.75


def tipo_coincide(pred: str | None, ref: str | None) -> bool:
    if not pred or not ref:
        return False
    return normalizar_texto(pred) == normalizar_texto(ref)


def prazo_coincide(pred: str | None, ref: str | None) -> bool:
    p = normalizar_data_exata(pred)
    r = normalizar_data_exata(ref)
    return p is not None and r is not None and p == r


def horario_coincide(pred: str | None, ref: str | None) -> bool:
    p = normalizar_horario(pred)
    r = normalizar_horario(ref)
    return p is not None and r is not None and p == r


def evidencia_existe_no_documento(evidencia: str, texto_documento: str) -> bool:
    """Confere se o trecho de evidência citado pelo modelo realmente existe no documento."""
    ev_norm = normalizar_texto(evidencia)
    doc_norm = normalizar_texto(texto_documento)
    if len(ev_norm) < 5:
        return False
    if ev_norm in doc_norm:
        return True

    # Para tabelas onde células podem ser concatenadas sem '|', verifica cobertura dos tokens no documento
    doc_sem_pont = re.sub(r"[^a-z0-9\s]", " ", doc_norm)
    ev_sem_pont = re.sub(r"[^a-z0-9\s]", " ", ev_norm)
    ev_compacta = " ".join(ev_sem_pont.split())
    doc_compacto = " ".join(doc_sem_pont.split())
    if len(ev_compacta) >= 5 and ev_compacta in doc_compacto:
        return True

    tokens_ev = _TOKENS_ALNUM.findall(ev_sem_pont)
    tokens_doc = set(_TOKENS_ALNUM.findall(doc_sem_pont))
    if len(tokens_ev) < 2:
        return False
    encontrados = sum(1 for t in tokens_ev if t in tokens_doc)
    return (encontrados / len(tokens_ev)) >= 0.85


def _pontuacao_par(pred: ItemExtraido, ref: dict) -> float:
    score = 0.0
    if disciplina_coincide(pred.disciplina, ref["disciplina"]):
        score += 3.0
    if prazo_coincide(pred.prazo, ref.get("prazo")):
        score += 2.5
    if tipo_coincide(pred.tipo, ref["tipo"]):
        score += 1.5
    if horario_coincide(pred.horario, ref.get("horario")):
        score += 1.5
    return score


def _parear_itens(preds: list[ItemExtraido], refs: list[dict]) -> list[tuple[ItemExtraido, dict]]:
    """Alinhamento guloso 1-para-1 entre itens previstos e itens do gabarito."""
    candidatos: list[tuple[float, int, int]] = []
    for i, pred in enumerate(preds):
        for j, ref in enumerate(refs):
            s = _pontuacao_par(pred, ref)
            if s > 0:
                candidatos.append((s, i, j))
    candidatos.sort(key=lambda x: x[0], reverse=True)
    usados_p: set[int] = set()
    usados_r: set[int] = set()
    pares: list[tuple[ItemExtraido, dict]] = []
    for _, i, j in candidatos:
        if i in usados_p or j in usados_r:
            continue
        usados_p.add(i)
        usados_r.add(j)
        pares.append((preds[i], refs[j]))
    return pares


def avaliar_extracao(objeto: ExtracaoDocumento | None, refs: list[dict], texto_documento: str) -> dict:
    """Calcula precisão/recall por campo, datas exatas e evidência válida."""
    zerado = {
        "precisao_campos": 0.0,
        "recall_campos": 0.0,
        "f1_campos": 0.0,
        "datas_exatas": 0.0,
        "evidencia_valida": 0.0,
        "disc_p": 0.0,
        "disc_r": 0.0,
        "prazo_p": 0.0,
        "prazo_r": 0.0,
        "tipo_p": 0.0,
        "tipo_r": 0.0,
        "hor_p": 0.0,
        "hor_r": 0.0,
    }
    if objeto is None or not objeto.itens:
        return zerado

    preds = objeto.itens
    pares = _parear_itens(preds, refs)

    tp_disc = sum(1 for p, r in pares if disciplina_coincide(p.disciplina, r["disciplina"]))
    tp_prazo = sum(1 for p, r in pares if prazo_coincide(p.prazo, r.get("prazo")))
    tp_tipo = sum(1 for p, r in pares if tipo_coincide(p.tipo, r["tipo"]))
    tp_hor = sum(1 for p, r in pares if horario_coincide(p.horario, r.get("horario")))

    n_pred = len(preds)
    n_ref = len(refs)
    n_pred_prazo = sum(1 for p in preds if p.prazo)
    n_ref_prazo = sum(1 for r in refs if r.get("prazo"))
    n_pred_hor = sum(1 for p in preds if p.horario)
    n_ref_hor = sum(1 for r in refs if r.get("horario"))

    disc_p = tp_disc / n_pred if n_pred else 0.0
    disc_r = tp_disc / n_ref if n_ref else 0.0
    prazo_p = tp_prazo / n_pred_prazo if n_pred_prazo else 0.0
    prazo_r = tp_prazo / n_ref_prazo if n_ref_prazo else 0.0
    tipo_p = tp_tipo / n_pred if n_pred else 0.0
    tipo_r = tp_tipo / n_ref if n_ref else 0.0
    hor_p = tp_hor / n_pred_hor if n_pred_hor else 0.0
    hor_r = tp_hor / n_ref_hor if n_ref_hor else 0.0

    precisao_macro = (disc_p + prazo_p + tipo_p + hor_p) / 4.0
    recall_macro = (disc_r + prazo_r + tipo_r + hor_r) / 4.0
    f1_macro = (2 * precisao_macro * recall_macro / (precisao_macro + recall_macro)) if (precisao_macro + recall_macro) else 0.0

    evidencias_ok = sum(1 for p in preds if evidencia_existe_no_documento(p.evidencia, texto_documento))
    evidencia_valida = evidencias_ok / n_pred if n_pred else 0.0

    return {
        "precisao_campos": round(precisao_macro, 4),
        "recall_campos": round(recall_macro, 4),
        "f1_campos": round(f1_macro, 4),
        "datas_exatas": round(prazo_r, 4),
        "evidencia_valida": round(evidencia_valida, 4),
        "disc_p": round(disc_p, 4),
        "disc_r": round(disc_r, 4),
        "prazo_p": round(prazo_p, 4),
        "prazo_r": round(prazo_r, 4),
        "tipo_p": round(tipo_p, 4),
        "tipo_r": round(tipo_r, 4),
        "hor_p": round(hor_p, 4),
        "hor_r": round(hor_r, 4),
    }


def _extrair_texto_pdf(caminho_pdf: Path | None) -> str:
    if not caminho_pdf or not caminho_pdf.exists():
        return ""
    try:
        from pypdf import PdfReader

        leitor = PdfReader(caminho_pdf)
        partes = [(p.extract_text() or "").strip() for p in leitor.pages]
        return "\n".join(p for p in partes if p)
    except Exception:  # noqa: BLE001
        return ""


class AgenteMultimodalExperimento:
    nome = "multimodal"
    contrato = ExtracaoDocumento
    configs_padrao = [
        # Modelos candidatos (4 famílias distintas: Qwen 3.5, Gemma 4, Ministral 3, IBM Granite 3.2 Vision)
        Config("qwen3.5:4b"),
        Config("qwen3.5:9b"),
        Config("gemma4:e4b"),
        Config("ministral-3:8b"),
        Config("granite3.2-vision:2b"),
    ]

    def __init__(self, caminho_gabarito: Path = GABARITO_PATH):
        self._caminho_gabarito = caminho_gabarito
        self._casos: list[Caso] | None = None

    def casos(self) -> list[Caso]:
        if self._casos is None:
            self._casos = self._montar()
        return self._casos

    def _montar(self) -> list[Caso]:
        dados = json.loads(self._caminho_gabarito.read_text(encoding="utf-8"))
        pasta = FIXTURES
        prompt_base = montar_prompt_extracao(None)
        casos = []
        for item in dados["casos"]:
            img_path = pasta / item["imagem"]
            pdf_path = (pasta / item["pdf"]) if item.get("pdf") else None
            texto_pdf = _extrair_texto_pdf(pdf_path)
            casos.append(
                Caso(
                    id=item["id"],
                    prompt=prompt_base,
                    contexto=item["texto_documento"],
                    dados={
                        "categoria": item["categoria"],
                        "tem_texto_pdf": bool(texto_pdf),
                        "texto_documento": item["texto_documento"],
                        "itens": item["itens"],
                    },
                    imagens=[str(img_path)],
                    texto_pdf=texto_pdf,
                )
            )
        return casos

    def montar_prompt(self, caso: Caso, cfg: Config) -> str:
        return montar_prompt_extracao(caso.texto_pdf if cfg.incluir_texto_pdf else None)

    def avaliar(self, caso: Caso, objeto: ExtracaoDocumento | None) -> dict:
        return avaliar_extracao(objeto, caso.dados["itens"], caso.dados["texto_documento"])

    def resposta(self, objeto: ExtracaoDocumento) -> str:
        return json.dumps(objeto.model_dump(), ensure_ascii=False)

    def metricas(self) -> list[str]:
        return [
            "precisao_campos",
            "recall_campos",
            "f1_campos",
            "datas_exatas",
            "evidencia_valida",
        ]
