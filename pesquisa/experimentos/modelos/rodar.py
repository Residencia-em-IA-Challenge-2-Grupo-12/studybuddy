"""Harness de experimentação com modelos locais do Ollama ([0.3]). Serve a qualquer agente (texto e visão).

Uso (a partir de pesquisa/):
    python -m experimentos.modelos.rodar analysis                     # roda as configurações padrão do agente
    python -m experimentos.modelos.rodar analysis --modelos qwen3:8b gemma3:12b --limite 3
    python -m experimentos.modelos.rodar analysis --modelos qwen3:8b --reasoning --rotulo qwen3_8b_think
    python -m experimentos.modelos.rodar analysis --juiz               # fidelidade (LLM-juiz) do que já rodou
    python -m experimentos.modelos.rodar multimodal                   # configurações padrão de visão
    python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b gemma4:e4b --limite 3
    python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --resolucao-max 768 --com-texto-pdf
    python -m experimentos.modelos.rodar multimodal --resumo          # só refaz o CSV e o Markdown

Fase 1 (gerar): para cada configuração × caso, salva a saída bruta, o tempo, tokens/s (metadados do
Ollama), se o JSON validou no contrato e o erro. Um JSONL por configuração em resultados/<agente>/.
A primeira chamada de cada modelo é de aquecimento (carrega o modelo) e não entra na latência.
Fase 2 (--juiz): fidelidade de cada resposta ao contexto, com o juiz de metricas/geracao/juiz.py.
O juiz nunca é da mesma família do julgado (padrão gemma3:12b; para os gemma, OLLAMA_JUIZ_ALT=qwen3:8b).
Fase 3 (resumo): <agente>.csv e <agente>.md em experimentos/modelos/, uma linha por configuração.

Plugar um agente novo: criar agentes/<nome>.py com uma classe que segue o Protocol `Agente` abaixo e
registrá-la em `_agentes()`.
"""

from __future__ import annotations

import argparse
import base64
import csv
import ctypes
import io
import json
import os
import platform
import re
import statistics
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol

AQUI = Path(__file__).resolve().parent
API_DIR = AQUI.parents[2] / "api"
RESULTADOS = AQUI / "resultados"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


# ---------------------------------------------------------------- o que cada agente fornece
@dataclass
class Caso:
    id: str
    prompt: str
    contexto: str = ""                         # o que o juiz usa para conferir a fidelidade
    dados: dict = field(default_factory=dict)  # o que o avaliador do agente precisa
    imagens: list[str] = field(default_factory=list)  # caminhos de imagens para modelos de visão
    texto_pdf: str = ""                        # texto extraído do PDF (usado com incluir_texto_pdf=True)


@dataclass
class Config:
    modelo: str
    temperature: float = 0.0
    reasoning: bool = False
    formato: bool = True  # True: JSON Schema do contrato como `format`; False: JSON só pedido no prompt
    rotulo: str = ""
    resolucao_max: int | None = None    # lado máximo em pixels ao redimensionar imagens (None = original)
    incluir_texto_pdf: bool = False     # envia o texto extraído da camada digital do PDF junto com a imagem

    def __post_init__(self):
        if not self.rotulo:
            r = self.modelo.replace(":", "_").replace("/", "_")
            r += f"_t{self.temperature:g}" if self.temperature else ""
            r += "_think" if self.reasoning else ""
            r += "" if self.formato else "_sem_format"
            r += f"_res{self.resolucao_max}" if self.resolucao_max else ""
            r += "_com_pdf" if self.incluir_texto_pdf else ""
            self.rotulo = r


class Agente(Protocol):
    nome: str
    contrato: Any                       # modelo Pydantic que a saída precisa validar
    configs_padrao: list[Config]

    def casos(self) -> list[Caso]: ...
    def avaliar(self, caso: Caso, objeto: Any | None) -> dict: ...   # métricas do agente (hook)
    def resposta(self, objeto: Any) -> str: ...                      # texto que o juiz confere
    def metricas(self) -> list[str]: ...                             # colunas do resumo, na ordem


def _agentes() -> dict[str, Callable[[], Agente]]:
    disponiveis: dict[str, Callable[[], Agente]] = {}
    try:
        from .agentes.analysis import AgenteAnalysisExperimento

        disponiveis["analysis"] = AgenteAnalysisExperimento
    except ImportError:
        pass
    try:
        from .agentes.multimodal import AgenteMultimodalExperimento

        disponiveis["multimodal"] = AgenteMultimodalExperimento
    except ImportError:
        pass
    try:
        from .agentes.research import AgenteResearchExperimento

        disponiveis["research"] = AgenteResearchExperimento
    except ImportError:
        pass
    from .agentes.maestro_intencao_snapshot import AgenteMaestroIntencaoSnapshot

    disponiveis["maestro_intencao_snapshot"] = AgenteMaestroIntencaoSnapshot
    return disponiveis


# ---------------------------------------------------------------- Ollama
def ollama_url() -> str:
    from app.core.config import settings

    return os.getenv("OLLAMA_BASE_URL", settings.ollama_base_url).rstrip("/")


def _get(caminho: str) -> dict:
    with urllib.request.urlopen(f"{ollama_url()}{caminho}", timeout=10) as r:
        return json.loads(r.read())


def _post(caminho: str, payload: dict, timeout: float = 300.0) -> dict:
    corpo = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{ollama_url()}{caminho}",
        data=corpo,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def modelos_disponiveis() -> set[str]:
    nomes = {m["name"] for m in _get("/api/tags").get("models", [])}
    return nomes | {n.removesuffix(":latest") for n in nomes}


def garantir_modelos(modelos: list[str], baixar: bool) -> None:
    faltam = [m for m in dict.fromkeys(modelos) if m not in modelos_disponiveis()]
    if faltam and not baixar:
        raise SystemExit(f"Modelos ausentes no Ollama: {faltam}. Rode `ollama pull <modelo>` ou use --pull.")
    for m in faltam:
        print(f"ollama pull {m} ...")
        subprocess.run(["ollama", "pull", m], check=True)


def memoria_gb(modelo: str) -> tuple[float | None, float | None]:
    """(RAM total, parte em VRAM) do modelo carregado, pelo /api/ps. Em Apple Silicon a memória é unificada."""
    try:
        for m in _get("/api/ps").get("models", []):
            if m["name"] in (modelo, f"{modelo}:latest"):
                return round(m["size"] / 1e9, 2), round(m.get("size_vram", 0) / 1e9, 2)
    except OSError:
        pass
    return None, None


def descarregar_modelo(modelo: str) -> None:
    """Solicita ao Ollama que descarregue o modelo da RAM/VRAM entre execuções."""
    try:
        _post("/api/generate", {"model": modelo, "prompt": "", "keep_alive": 0}, timeout=15.0)
    except OSError:
        pass


def carregar_imagem_base64(caminho: str, resolucao_max: int | None = None) -> str:
    """Lê a imagem do disco, redimensiona opcionalmente pelo lado maior e devolve base64 PNG."""
    arq = Path(caminho)
    if resolucao_max is None:
        return base64.b64encode(arq.read_bytes()).decode("ascii")

    from PIL import Image

    with Image.open(arq) as im:
        rgb = im.convert("RGB")
        largura, altura = rgb.size
        maior = max(largura, altura)
        if maior > resolucao_max:
            escala = resolucao_max / maior
            nova = (max(1, int(round(largura * escala))), max(1, int(round(altura * escala))))
            rgb = rgb.resize(nova, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="PNG", optimize=True)
        return base64.b64encode(buf.getvalue()).decode("ascii")


class _OllamaChatNativo:
    """Cliente leve sobre /api/chat do Ollama com suporte nativo a imagens, format e think."""

    def __init__(self, cfg: Config, esquema: dict, timeout: float):
        self.cfg = cfg
        self.esquema = esquema
        self.timeout = timeout

    def invoke(self, entrada: Any) -> SimpleNamespace:
        if isinstance(entrada, dict):
            texto = entrada["prompt"]
            imagens = entrada.get("imagens") or []
        else:
            texto = str(entrada)
            imagens = []

        mensagem: dict[str, Any] = {"role": "user", "content": texto}
        if imagens:
            mensagem["images"] = imagens

        payload: dict[str, Any] = {
            "model": self.cfg.modelo,
            "messages": [mensagem],
            "stream": False,
            "think": self.cfg.reasoning,
            "options": {
                "temperature": self.cfg.temperature,
                "num_predict": 2048,
            },
        }
        if self.cfg.formato and self.esquema:
            payload["format"] = self.esquema

        try:
            resp = _post("/api/chat", payload, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            # Modelos sem suporte ao campo `think` retornam 400; tenta novamente sem `think`.
            if exc.code == 400 and "think" in payload:
                payload.pop("think", None)
                resp = _post("/api/chat", payload, timeout=self.timeout)
            else:
                raise

        msg = resp.get("message") or {}
        conteudo = msg.get("content", "")
        meta = {
            "eval_count": resp.get("eval_count"),
            "eval_duration": resp.get("eval_duration"),
            "prompt_eval_count": resp.get("prompt_eval_count"),
            "prompt_eval_duration": resp.get("prompt_eval_duration"),
        }
        return SimpleNamespace(content=conteudo, response_metadata=meta)


def chat_ollama(cfg: Config, esquema: dict):
    from app.core.config import settings

    return _OllamaChatNativo(cfg, esquema, timeout=settings.ollama_timeout_llm)


def _gpu_nvidia() -> str:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip()
        if out:
            return out.splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def hardware() -> str:
    sistema = platform.system()
    if sistema == "Darwin":
        try:
            cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
            ram = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2**30
            return f"{cpu}, {ram:.0f} GB de memória unificada, macOS {platform.release()}"
        except (OSError, ValueError):
            pass
    if sistema == "Windows":
        ram_txt = ""
        try:
            buf = ctypes.create_string_buffer(64)
            struct.pack_into("<I", buf, 0, 64)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(buf)
            _, _, total_bytes, _ = struct.unpack_from("<IIQQ", buf.raw, 0)
            ram_txt = f"{total_bytes / 1024**3:.1f} GB RAM"
        except Exception:  # noqa: BLE001
            pass
        gpu = _gpu_nvidia()
        partes = [
            f"{platform.processor() or platform.machine()} ({os.cpu_count()} threads)",
            ram_txt,
            f"GPU {gpu}" if gpu else "",
            f"Windows {platform.release()}",
        ]
        return ", ".join(p for p in partes if p)
    return f"{platform.processor() or platform.machine()}, {sistema} {platform.release()}"


# ---------------------------------------------------------------- fase 1: gerar
def _arquivo(agente: Agente, cfg: Config) -> Path:
    return RESULTADOS / agente.nome / f"{cfg.rotulo}.jsonl"


def _preparar_entrada(agente: Agente, caso: Caso, cfg: Config) -> Any:
    prompt = caso.prompt
    if cfg.incluir_texto_pdf and caso.texto_pdf:
        montador = getattr(agente, "montar_prompt", None)
        if callable(montador):
            prompt = montador(caso, cfg)
        else:
            prompt = f"{prompt}\n\nTEXTO DO PDF:\n{caso.texto_pdf}"
    if caso.imagens:
        imagens_b64 = [carregar_imagem_base64(p, cfg.resolucao_max) for p in caso.imagens]
        return {"prompt": prompt, "imagens": imagens_b64}
    return prompt


def rodar_config(agente: Agente, cfg: Config, casos: list[Caso], fabrica_chat=chat_ollama) -> list[dict]:
    chat = fabrica_chat(cfg, agente.contrato.model_json_schema())
    usando_ollama_real = fabrica_chat is chat_ollama
    try:
        versao = _get("/api/version").get("version", "") if usando_ollama_real else ""
    except OSError:
        versao = ""  # sem Ollama (testes com chat falso)
    try:
        chat.invoke("Responda apenas: ok")  # aquecimento: carregar o modelo não conta na latência
    except Exception as exc:  # noqa: BLE001 - modelo sem suporte a reasoning, por exemplo: registra e segue
        print(f"  [{cfg.rotulo}] aquecimento falhou: {exc}")

    registros = []
    for caso in casos:
        reg = {"rotulo": cfg.rotulo, "config": asdict(cfg), "caso": caso.id, "ollama": versao}
        entrada = _preparar_entrada(agente, caso, cfg)
        inicio = time.perf_counter()
        try:
            r = chat.invoke(entrada)
            reg["segundos"] = round(time.perf_counter() - inicio, 2)
            reg["bruto"] = r.content
            meta = getattr(r, "response_metadata", {}) or {}
            if meta.get("eval_count") and meta.get("eval_duration"):
                reg["tokens_s"] = round(meta["eval_count"] / (meta["eval_duration"] / 1e9), 1)
        except Exception as exc:  # noqa: BLE001
            reg.update(segundos=round(time.perf_counter() - inicio, 2), bruto="", erro=f"{type(exc).__name__}: {exc}")

        objeto = None
        if reg.get("bruto"):
            try:
                objeto = agente.contrato.model_validate_json(reg["bruto"].strip())
            except Exception as exc:  # noqa: BLE001
                reg["erro"] = f"contrato: {str(exc).splitlines()[0]}"
        reg["json_valido"] = objeto is not None
        reg["metricas"] = agente.avaliar(caso, objeto)
        reg["resposta"] = agente.resposta(objeto) if objeto else ""
        registros.append(reg)
        print(f"  [{cfg.rotulo}] {caso.id}: {reg['segundos']}s json={'ok' if objeto else 'X'} {reg['metricas']}")

    ram, vram = memoria_gb(cfg.modelo)
    for reg in registros:
        reg["ram_gb"], reg["vram_gb"] = ram, vram
    if usando_ollama_real:
        descarregar_modelo(cfg.modelo)
    return registros


def salvar(agente: Agente, cfg: Config, registros: list[dict]) -> Path:
    caminho = _arquivo(agente, cfg)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in registros), encoding="utf-8")
    return caminho


def carregar(caminho: Path) -> list[dict]:
    return [json.loads(linha) for linha in caminho.read_text(encoding="utf-8").splitlines() if linha.strip()]


def reavaliar(agente: Agente, casos: list[Caso]) -> None:
    """Recalcula as métricas do agente sobre as saídas já salvas (ex.: depois de mudar o verificador)."""
    por_caso = {c.id: c for c in casos}
    for caminho in sorted((RESULTADOS / agente.nome).glob("*.jsonl")):
        registros = carregar(caminho)
        for reg in registros:
            if reg["caso"] not in por_caso:
                continue
            objeto = agente.contrato.model_validate_json(reg["bruto"].strip()) if reg.get("json_valido") else None
            reg["metricas"] = agente.avaliar(por_caso[reg["caso"]], objeto)
        caminho.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in registros), encoding="utf-8")
        print(f"  reavaliado: {caminho.name}")


# ---------------------------------------------------------------- fase 2: juiz
def familia(modelo: str) -> str:
    """gemma3:12b e gemma4:e4b -> 'gemma': o juiz não julga modelos da própria família."""
    return re.match(r"[a-z]+", modelo.lower()).group(0)


def julgar(agente: Agente, casos: list[Caso], juiz_padrao: str, juiz_alt: str, so: list[str] | None = None,
           juiz_unico: str | None = None, chave: str = "fidelidade") -> None:
    """Grava cada veredito na hora: interromper não perde nada, e rodar de novo continua de onde parou.
    `so` escolhe e ordena as configurações (rótulos); sem isso, julga todas.
    Calibração: `juiz_unico` julga todas com o mesmo modelo e grava em `chave` (ex.: fidelidade_ministral),
    sem mexer na fidelidade do juiz padrão. O juiz único não pode ser da família de nenhum julgado."""
    from metricas.geracao.juiz import Juiz

    por_caso = {c.id: c for c in casos}
    juizes: dict[str, Juiz] = {}
    pasta = RESULTADOS / agente.nome
    caminhos = [pasta / f"{r}.jsonl" for r in so] if so else sorted(pasta.glob("*.jsonl"))
    for caminho in caminhos:
        if not caminho.exists():
            print(f"  {caminho.name}: não existe, pulando")
            continue
        registros = carregar(caminho)
        modelo = registros[0]["config"]["modelo"] if registros else ""
        if juiz_unico:
            if familia(modelo) == familia(juiz_unico):
                print(f"  {caminho.name}: mesma família do juiz {juiz_unico}, pulando")
                continue
            nome_juiz = juiz_unico
        else:
            nome_juiz = juiz_alt if familia(modelo) == familia(juiz_padrao) else juiz_padrao
        juiz = juizes.setdefault(nome_juiz, Juiz(nome_juiz))
        mudou = False
        for reg in registros:
            if chave in reg or not reg.get("resposta") or reg["caso"] not in por_caso:
                continue
            afirmacoes = juiz.fidelidade(por_caso[reg["caso"]].contexto, reg["resposta"])
            reg[chave] = (sum(bool(a["sustentada"]) for a in afirmacoes) / len(afirmacoes)) if afirmacoes else 0.0
            sufixo = "" if chave == "fidelidade" else chave.removeprefix("fidelidade")
            reg[f"juiz{sufixo}"], reg[f"afirmacoes{sufixo}"] = nome_juiz, afirmacoes
            mudou = True
            caminho.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in registros), encoding="utf-8")
        print(f"  juiz {nome_juiz} -> {caminho.name}{'' if mudou else ' (já julgado)'}")


# ---------------------------------------------------------------- fase 3: resumo
def _media(v: list[float]) -> float | None:
    return round(statistics.fmean(v), 3) if v else None


def _p95(v: list[float]) -> float | None:
    if not v:
        return None
    s = sorted(v)
    return round(s[min(len(s) - 1, max(0, int(round(0.95 * len(s))) - 1))], 2)


def resumir(agente: Agente) -> tuple[Path, Path]:
    linhas = []
    for caminho in sorted((RESULTADOS / agente.nome).glob("*.jsonl")):
        regs = carregar(caminho)
        if not regs:
            continue
        cfg = regs[0]["config"]
        # latência só de chamadas que responderam (JSON fora do contrato conta; Ollama fora do ar, não)
        tempos = [r["segundos"] for r in regs if not r.get("erro") or r["erro"].startswith("contrato")]
        linha = {
            "rotulo": cfg["rotulo"], "modelo": cfg["modelo"], "temperature": cfg["temperature"],
            "reasoning": cfg["reasoning"], "format": cfg["formato"],
            "resolucao_max": cfg.get("resolucao_max"),
            "incluir_texto_pdf": cfg.get("incluir_texto_pdf", False),
            "n": len(regs),
            "json_valido": _media([float(r["json_valido"]) for r in regs]),
            "fidelidade": _media([r["fidelidade"] for r in regs if "fidelidade" in r]),
            "juiz": next((r["juiz"] for r in regs if "juiz" in r), ""),
            "fidelidade_ministral": _media([r["fidelidade_ministral"] for r in regs if "fidelidade_ministral" in r]),
        }
        for m in agente.metricas():
            linha[m] = _media([float(r["metricas"][m]) for r in regs if r["metricas"].get(m) is not None])
        linha.update(
            latencia_media_s=_media(tempos),
            latencia_p95_s=_p95(tempos),
            tokens_s=_media([r["tokens_s"] for r in regs if r.get("tokens_s")]),
            ram_gb=regs[0].get("ram_gb"),
            vram_gb=regs[0].get("vram_gb"),
            ollama=regs[0].get("ollama", ""),
        )
        linhas.append(linha)

    csv_path, md_path = AQUI / f"{agente.nome}.csv", AQUI / f"{agente.nome}.md"
    if linhas:
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(linhas[0]))
            w.writeheader()
            w.writerows(linhas)

    tem_juiz = any(l.get("fidelidade") is not None for l in linhas)
    tem_juiz_min = any(l.get("fidelidade_ministral") is not None for l in linhas)
    colunas = ["rotulo", "json_valido"]
    if tem_juiz:
        colunas.append("fidelidade")
    if tem_juiz_min:
        colunas.append("fidelidade_ministral")
    colunas.extend([*agente.metricas(), "latencia_media_s", "latencia_p95_s", "tokens_s", "ram_gb", "vram_gb", "ollama"])

    numericas = {"latencia_media_s", "latencia_p95_s", "tokens_s", "ram_gb", "vram_gb"}

    def fmt(v):
        if v is None:
            return "–"
        if isinstance(v, float) and v <= 1 and not isinstance(v, bool):
            return f"{v:.1%}"
        return str(v)

    tabela = ["| " + " | ".join(colunas) + " |", "|" + "|".join([" :-- "] + [" --: "] * (len(colunas) - 1)) + "|"]
    for linha in linhas:
        tabela.append("| " + " | ".join(
            str(linha[c] or "–") if c == "ollama" else
            fmt(linha[c]) if c not in numericas else
            ("–" if linha[c] is None else f"{linha[c]:g}") for c in colunas) + " |")
    md_path.write_text(
        f"# Comparação de modelos locais: {agente.nome}\n\n"
        f"Gerado por `python -m experimentos.modelos.rodar {agente.nome}`. Hardware: {hardware()}. "
        f"A latência só é comparável entre linhas com a mesma versão do Ollama.\n\n"
        + "\n".join(tabela) + "\n", encoding="utf-8")
    return csv_path, md_path


# ---------------------------------------------------------------- CLI
def rodar_perfil(agente, casos, perfil, saida, orcamento, *, refazer=False, formato=True):
    from .perfil import PerfilChat, SAIDAS, executar_jsonl, provedor_perfil

    provedor = provedor_perfil(perfil)
    esquema = agente.contrato.model_json_schema() if formato else None
    modelos_por_papel = {"analysis": provedor.config.ollama_analysis_model, "research": provedor.config.ollama_research_model,
              "maestro_intencao_snapshot": provedor.config.ollama_triagem_model}
    chat = PerfilChat(provedor, modelo=modelos_por_papel[agente.nome], esquema=esquema)
    def executar(caso):
        inicio = time.perf_counter()
        objeto = None
        try:
            bruto = chat.invoke(caso.prompt).content
            objeto = agente.contrato.model_validate_json(bruto)
        except Exception as exc:
            chat.ultima.setdefault("erro_bruto", type(exc).__name__)
        return {**chat.ultima, "caso": caso.id, "segundos": round(time.perf_counter() - inicio, 3),
                "json_valido": objeto is not None, "metricas": agente.avaliar(caso, objeto),
                "resposta": agente.resposta(objeto) if objeto else ""}

    destino = (saida or SAIDAS) / f"{agente.nome}_{perfil}{'' if formato else '_sem_format'}.jsonl"
    try:
        registros, novas = executar_jsonl(destino, casos, executar, orcamento=orcamento,
                                          chave=lambda caso: caso.id, refazer=refazer)
    finally:
        chat.fechar()
    resumo = {nome: _media([r["metricas"][nome] for r in registros if r["metricas"][nome] is not None])
              for nome in agente.metricas()}
    print(json.dumps({"arquivo": str(destino), "casos": len(registros), "novas_chamadas": novas,
                      "falhas_brutas": sum(bool(r.get("erro_bruto")) for r in registros), "metricas": resumo},
                     ensure_ascii=False))
    return registros


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("agente", choices=sorted(_agentes()))
    p.add_argument("--modelos", nargs="*", help="sem isto, roda as configurações padrão do agente")
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--reasoning", action="store_true")
    p.add_argument("--sem-format", action="store_true", help="não passa o JSON Schema como format")
    p.add_argument("--resolucao-max", type=int, default=None, help="lado máximo (px) ao redimensionar imagens")
    p.add_argument("--com-texto-pdf", action="store_true", help="envia texto extraído do PDF junto com a imagem")
    p.add_argument("--rotulo", default="")
    p.add_argument("--limite", type=int, help="só os N primeiros casos (rodada rápida)")
    p.add_argument("--pull", action="store_true", help="baixa os modelos que faltarem")
    p.add_argument("--refazer", action="store_true", help="roda de novo configurações que já têm resultado")
    p.add_argument("--juiz", action="store_true", help="fase 2: fidelidade com o LLM-juiz")
    p.add_argument("--so", nargs="*", help="com --juiz: só estes rótulos, nesta ordem")
    p.add_argument("--juiz-unico", help="com --juiz: calibração com este juiz para todos (grava em fidelidade_<nome>)")
    p.add_argument("--resumo", action="store_true", help="só refaz o CSV e o Markdown")
    p.add_argument("--reavaliar", action="store_true", help="recalcula as métricas do agente sobre as saídas salvas")
    p.add_argument("--perfil")
    p.add_argument("--orcamento-chamadas", type=int)
    p.add_argument("--saida", type=Path)
    a = p.parse_args(argv)
    if any(n is not None and n < 1 for n in (a.limite, a.orcamento_chamadas)):
        p.error("--limite e --orcamento-chamadas devem ser positivos")
    if not a.perfil and (a.orcamento_chamadas is not None or a.saida):
        p.error("--orcamento-chamadas e --saida acompanham --perfil")

    fabrica = _agentes()[a.agente]
    agente = fabrica(busca_offline=True) if a.perfil and a.agente in {"analysis", "research"} else fabrica()
    casos = agente.casos()[: a.limite] if a.limite else agente.casos()
    if a.perfil:
        if a.agente == "multimodal" or any((a.modelos, a.juiz, a.reavaliar, a.resumo, a.pull, a.rotulo,
                                          a.temperature, a.reasoning, a.resolucao_max, a.com_texto_pdf)):
            p.error("--perfil usa os benchmarks de texto e as configurações do perfil")
        return rodar_perfil(agente, casos, a.perfil, a.saida, a.orcamento_chamadas or len(casos),
                            refazer=a.refazer, formato=not a.sem_format)
    if a.reavaliar:
        reavaliar(agente, casos)
    elif a.juiz:
        julgar(agente, casos, os.getenv("OLLAMA_JUIZ_MODEL", "gemma3:12b"), os.getenv("OLLAMA_JUIZ_ALT", "qwen3:8b"), a.so,
               juiz_unico=a.juiz_unico, chave=f"fidelidade_{familia(a.juiz_unico)}" if a.juiz_unico else "fidelidade")
    elif not a.resumo:
        configs = ([
            Config(
                m,
                a.temperature,
                a.reasoning,
                not a.sem_format,
                a.rotulo if len(a.modelos) == 1 else "",
                resolucao_max=a.resolucao_max,
                incluir_texto_pdf=a.com_texto_pdf,
            )
            for m in a.modelos
        ] if a.modelos else agente.configs_padrao)
        garantir_modelos([c.modelo for c in configs], a.pull)
        print(f"{len(casos)} casos × {len(configs)} configurações. Hardware: {hardware()}")
        for cfg in configs:
            if _arquivo(agente, cfg).exists() and not a.refazer:
                print(f"  [{cfg.rotulo}] já rodado (use --refazer)")
                continue
            print(f"  [{cfg.rotulo}] salvo em {salvar(agente, cfg, rodar_config(agente, cfg, casos))}")
    for caminho in resumir(agente):
        print(f"resumo: {caminho}")


if __name__ == "__main__":
    main()
