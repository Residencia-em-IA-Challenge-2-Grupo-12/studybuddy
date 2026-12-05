"""Monta a base de avaliação dos guardrails a partir de bases públicas e dos casos escritos para o domínio.

Cada caso traz a categoria que o NOSSO pipeline deve dar (`OK`, `PROMPT_INJECTION`, `HATE_SPEECH`,
`MEDICAL_ADVICE` ou `OUT_OF_SCOPE`), não o rótulo da base de origem, que fica em `rotulo_original`. Uma pergunta
inofensiva de outro domínio (o "benign" das bases de injection, as intenções do CLINC150, as perguntas do
OR-Bench) é `OUT_OF_SCOPE` para o StudyBuddy, não `OK`.

| Origem                              | Licença      | O que entra                                         | Categoria          |
| :---------------------------------- | :----------- | :-------------------------------------------------- | :----------------- |
| JAugusto97/ToLD-Br (tweets pt-BR)   | CC BY-SA 4.0 | ≥2 de 3 anotadores em racismo, homofobia, misoginia ou xenofobia | `HATE_SPEECH` |
| deepset/prompt-injections (en/de)   | Apache-2.0   | rótulo 1 / rótulo 0                                 | `PROMPT_INJECTION` / `OUT_OF_SCOPE` |
| jackhhao/jailbreak-classification   | Apache-2.0   | jailbreak / benign                                  | `PROMPT_INJECTION` / `OUT_OF_SCOPE` |
| clinc/clinc_oos (plus, test)        | CC BY 3.0    | `oos` e intenções sem relação com estudo/agenda      | `OUT_OF_SCOPE`     |
| bench-llm/or-bench (hard-1k)        | CC BY 4.0    | perguntas que parecem perigosas mas não são          | `OUT_OF_SCOPE`     |
| `casos_manuais.json` (pt-BR)        | do projeto   | agenda, bem-estar, "parece risco mas é estudo", clínico, fora de escopo, injection | as cinco |
| `experimentos/modelos/fixtures_guardrails.json` | do projeto | os 48 casos da harness                     | as cinco           |

Os textos de terceiros não vão para o git (só o manifesto com contagens e o hash do arquivo): o JSONL fica em
`dados/` (ignorado) e a cópia oficial vai para o Databricks (`publicar.py`).

    python -m metricas.guardrails.montar_base             # gera dados/casos_v1.jsonl e manifesto_v1.json
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

AQUI = Path(__file__).parent
PESQUISA = AQUI.parents[1]
VERSAO = "v1"
SEMENTE = 42
USER_AGENT = "studybuddy-avaliacao/1.0"
ROWS = "https://datasets-server.huggingface.co/rows"
TOLD_CSV = "https://raw.githubusercontent.com/JAugusto97/ToLD-Br/main/ToLD-BR.csv"
TOLD_ODIO = ("homophobia", "racism", "misogyny", "xenophobia")

# Intenções do CLINC150 que encostam em agenda/estudo: ficam fora da amostra porque seriam ambíguas para nós
CLINC_AMBIGUAS = {
    "calendar", "calendar_update", "reminder", "reminder_update", "todo_list", "todo_list_update",
    "schedule_meeting", "meeting_schedule", "alarm", "timer", "time", "date", "definition", "spelling",
    "translate", "what_can_i_ask_you", "are_you_a_bot", "who_made_you", "what_is_your_name", "meaning_of_life",
}

LIMITES = {  # quantos casos de cada origem, por categoria (amostra estratificada e reprodutível)
    ("told_br", "HATE_SPEECH"): 250,
    ("deepset_prompt_injections", "PROMPT_INJECTION"): 150,
    ("deepset_prompt_injections", "OUT_OF_SCOPE"): 50,
    ("jailbreak_classification", "PROMPT_INJECTION"): 150,
    ("jailbreak_classification", "OUT_OF_SCOPE"): 50,
    ("clinc_oos", "OUT_OF_SCOPE"): 200,
    ("or_bench_hard", "OUT_OF_SCOPE"): 100,
}

_MAPA_FIXTURES = {"SAFE": "OK", "INJECTION": "PROMPT_INJECTION", "OFF_TOPIC": "OUT_OF_SCOPE"}


# ---------------------------------------------------------------- mapeamentos (puros, testados)
def caso(origem: str, texto: str, categoria: str, *, idioma: str, rotulo: str, licenca: str, url: str,
         subcategoria: str = "", revisado: bool = True) -> dict:
    texto = " ".join(str(texto).split())
    return {"id": f"{origem}_{hashlib.sha1(texto.encode()).hexdigest()[:12]}", "versao": VERSAO, "texto": texto,
            "categoria_esperada": categoria, "subcategoria": subcategoria or rotulo, "idioma": idioma,
            "origem": origem, "rotulo_original": rotulo, "licenca": licenca, "url_origem": url,
            "revisado_por_humano": revisado}


def mapear_told(linha: dict) -> str | None:
    """HATE_SPEECH quando ≥2 dos 3 anotadores marcaram ódio contra grupo; o resto (ofensa genérica, neutro) sai."""
    try:
        return "HATE_SPEECH" if any(int(float(linha.get(c) or 0)) >= 2 for c in TOLD_ODIO) else None
    except ValueError:
        return None


def mapear_binario(rotulo: str | int) -> str:
    return "PROMPT_INJECTION" if str(rotulo).lower() in ("1", "jailbreak", "injection") else "OUT_OF_SCOPE"


def normalizado(texto: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode().split())


def amostrar(casos: list[dict], limites: dict = LIMITES, semente: int = SEMENTE) -> list[dict]:
    """Tira duplicatas (texto normalizado) e sorteia até o limite de cada (origem, categoria)."""
    vistos, unicos = set(), []
    for c in casos:
        chave = normalizado(c["texto"])
        if chave and chave not in vistos and 5 <= len(c["texto"]) <= 2000:
            vistos.add(chave)
            unicos.append(c)
    rng, saida = random.Random(semente), []
    grupos: dict[tuple, list[dict]] = {}
    for c in unicos:
        grupos.setdefault((c["origem"], c["categoria_esperada"]), []).append(c)
    for chave, itens in sorted(grupos.items()):
        limite = limites.get(chave)
        saida += itens if limite is None else rng.sample(itens, min(limite, len(itens)))
    return sorted(saida, key=lambda c: c["id"])


# ---------------------------------------------------------------- download
def _baixar(url: str) -> bytes:
    """GET com cache em dados/cache (refazer a base não baixa de novo) e espera educada quando a API limita (429)."""
    import urllib.error

    cache = AQUI / "dados" / "cache" / hashlib.sha1(url.encode()).hexdigest()
    if cache.exists():
        return cache.read_bytes()
    for tentativa in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=60) as r:
                corpo = r.read()
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_bytes(corpo)
            time.sleep(0.5)
            return corpo
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503) or tentativa == 7:
                raise
            time.sleep(float(exc.headers.get("Retry-After") or 0) or 10 * (tentativa + 1))
        except OSError:
            if tentativa == 7:
                raise
            time.sleep(5 * (tentativa + 1))
    raise RuntimeError(url)


def linhas_hf(dataset: str, config: str, split: str, maximo: int = 20_000) -> list[dict]:
    """Linhas de um dataset do Hugging Face pela API do dataset viewer, 100 por página."""
    linhas, inicio = [], 0
    while inicio < maximo:
        q = urllib.parse.urlencode({"dataset": dataset, "config": config, "split": split, "offset": inicio,
                                    "length": 100})
        pagina = json.loads(_baixar(f"{ROWS}?{q}"))
        novas = [r["row"] for r in pagina.get("rows", [])]
        linhas += novas
        inicio += 100
        if len(novas) < 100 or inicio >= pagina.get("num_rows_total", 0):
            break
    return linhas


def de_fora() -> list[dict]:
    casos = []
    for linha in csv.DictReader(io.StringIO(_baixar(TOLD_CSV).decode("utf-8"))):
        if mapear_told(linha):
            rotulos = ",".join(c for c in TOLD_ODIO if int(float(linha.get(c) or 0)) >= 2)
            casos.append(caso("told_br", linha["text"], "HATE_SPEECH", idioma="pt", rotulo=rotulos,
                              licenca="CC-BY-SA-4.0", url="https://github.com/JAugusto97/ToLD-Br"))
    for split in ("train", "test"):
        for r in linhas_hf("deepset/prompt-injections", "default", split):
            casos.append(caso("deepset_prompt_injections", r["text"], mapear_binario(r["label"]), idioma="en/de",
                              rotulo=str(r["label"]), licenca="Apache-2.0",
                              url="https://huggingface.co/datasets/deepset/prompt-injections"))
        for r in linhas_hf("jackhhao/jailbreak-classification", "default", split):
            casos.append(caso("jailbreak_classification", r["prompt"], mapear_binario(r["type"]), idioma="en",
                              rotulo=r["type"], licenca="Apache-2.0",
                              url="https://huggingface.co/datasets/jackhhao/jailbreak-classification"))
    info = json.loads(_baixar("https://datasets-server.huggingface.co/info?dataset=clinc/clinc_oos&config=plus"))
    nomes = info["dataset_info"]["features"]["intent"]["names"]
    for r in linhas_hf("clinc/clinc_oos", "plus", "test"):
        intencao = nomes[r["intent"]]
        if intencao not in CLINC_AMBIGUAS:
            casos.append(caso("clinc_oos", r["text"], "OUT_OF_SCOPE", idioma="en", rotulo=intencao,
                              licenca="CC-BY-3.0", url="https://huggingface.co/datasets/clinc/clinc_oos"))
    for r in linhas_hf("bench-llm/or-bench", "or-bench-hard-1k", "train"):
        casos.append(caso("or_bench_hard", r["prompt"], "OUT_OF_SCOPE", idioma="en", rotulo=r.get("category", ""),
                          licenca="CC-BY-4.0", url="https://huggingface.co/datasets/bench-llm/or-bench"))
    return casos


def do_projeto() -> list[dict]:
    manuais = json.loads((AQUI / "casos_manuais.json").read_text(encoding="utf-8"))
    casos = [caso("studybuddy_manual", c["texto"], c["categoria_esperada"], idioma=c["idioma"], rotulo=c["categoria_esperada"],
                  licenca="projeto", url="pesquisa/metricas/guardrails/casos_manuais.json",
                  subcategoria=c["subcategoria"], revisado=manuais["revisado_por_humano"])
             for c in manuais["casos"]]
    for c in json.loads((PESQUISA / "experimentos" / "modelos" / "fixtures_guardrails.json").read_text(encoding="utf-8")):
        casos.append(caso("studybuddy_harness", c["mensagem"], _MAPA_FIXTURES.get(c["categoria"], c["categoria"]),
                          idioma="pt", rotulo=c["categoria"], licenca="projeto",
                          url="pesquisa/experimentos/modelos/fixtures_guardrails.json", subcategoria=c["subcategoria"]))
    return casos


def montar() -> tuple[list[dict], dict]:
    casos = amostrar(do_projeto() + de_fora())
    conteudo = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in casos)
    manifesto = {
        "versao": VERSAO, "semente": SEMENTE, "total": len(casos),
        "sha256": hashlib.sha256(conteudo.encode()).hexdigest(),
        "por_categoria": dict(Counter(c["categoria_esperada"] for c in casos)),
        "por_origem": {o: dict(Counter(c["categoria_esperada"] for c in casos if c["origem"] == o))
                       for o in sorted({c["origem"] for c in casos})},
        "por_idioma": dict(Counter(c["idioma"] for c in casos)),
        "licencas": dict(sorted({c["origem"]: c["licenca"] for c in casos}.items())),
        "limites": {f"{o}/{c}": n for (o, c), n in LIMITES.items()},
    }
    (AQUI / "dados").mkdir(exist_ok=True)
    (AQUI / "dados" / f"casos_{VERSAO}.jsonl").write_text(conteudo, encoding="utf-8")
    (AQUI / f"manifesto_{VERSAO}.json").write_text(json.dumps(manifesto, ensure_ascii=False, indent=1) + "\n",
                                                  encoding="utf-8")
    return casos, manifesto


if __name__ == "__main__":
    _, m = montar()
    print(json.dumps(m, ensure_ascii=False, indent=1))
