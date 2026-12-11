"""Canal de avaliação por perfil e persistência incremental dos casos."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
from threading import RLock
from time import perf_counter


from app.core.config import Settings, carregar_perfis
from app.infra.llm import ProvedorLLM

SAIDAS = Path(__file__).resolve().parent / "saidas_locais"


def provedor_perfil(nome):
    perfis = carregar_perfis()
    if nome not in perfis:
        raise ValueError(f"Perfil desconhecido: {nome}")
    config = Settings(llm_perfil=nome, llm_provedor=perfis[nome]["provedor"])
    return ProvedorLLM(config)


class PerfilChat:
    def __init__(self, provedor, *, modelo, esquema=None, timeout=None, max_tokens=None):
        self.chat = provedor.chat(modelo, formato=esquema, max_tokens=max_tokens,
                                  timeout=timeout if timeout is not None else provedor.config.ollama_timeout_llm)
        self.config = dict(perfil=provedor.config.llm_perfil, model=self.chat.model,
                           max_tokens=getattr(self.chat, "max_tokens", getattr(self.chat, "num_predict", None)),
                           reasoning_effort=getattr(self.chat, "reasoning_effort", None))
        self.ultima = {}
        segredo = provedor.config.llm_openai_compat_api_key
        self._segredo = segredo.get_secret_value() if segredo else ""
        cliente = getattr(self.chat, "client", None)
        if ganchos := getattr(cliente, "event_hooks", None):
            ganchos["response"].append(self._registrar_http)

    def _sanitizar(self, texto):
        if self._segredo:
            texto = texto.replace(self._segredo, "[credencial omitida]")
        return re.sub(r"(?:(?:file://)?/tmp/|t3-thread://)[^\s\"'<>]+", "[referência omitida]", texto)

    def _registrar_http(self, resposta):
        self.ultima["http_status"] = resposta.status_code
        self.ultima["model_servido"] = None
        resposta.read()
        try:
            dados = resposta.json()
        except ValueError:
            return
        if not isinstance(dados, dict):
            return
        if isinstance(dados.get("model"), str):
            self.ultima["model_servido"] = self._sanitizar(dados["model"])
        if resposta.is_error:
            erro = dados.get("error", dados)
            if isinstance(erro, dict):
                detalhe = {k: self._sanitizar(v)[:500] for k in ("code", "type", "message")
                           if isinstance(v := erro.get(k), str)}
                if detalhe:
                    self.ultima["erro_http"] = detalhe
        elif isinstance(uso := dados.get("usage"), dict):
            self.ultima["uso_http"] = {k: v for k, v in uso.items() if type(v) is int}

    def invoke(self, entrada):
        self.ultima = {**self.config, "bruto": None, "uso_tokens": None}
        inicio = perf_counter()
        try:
            r = self.chat.invoke(entrada)
        except Exception as exc:
            self.ultima["erro_bruto"] = type(exc).__name__
            raise
        finally:
            self.ultima["latencia_ms"] = round((perf_counter() - inicio) * 1000, 3)
        meta = r.response_metadata or {}
        uso = r.usage_metadata
        if isinstance(r.content, str):
            r = r.model_copy(update={"content": self._sanitizar(r.content)})
        self.ultima.update(bruto=r.content, model=self._sanitizar(meta.get("model_name") or self.chat.model),
                           uso_tokens=uso, finish_reason=meta.get("finish_reason"))
        return r

    def fechar(self):
        cliente = getattr(self.chat, "client", None)
        if cliente is not None:
            cliente.close()


@contextmanager
def vincular_communication(modelo):
    """A função real resolve seu modelo por uma porta global. Limita a troca à chamada."""
    from unittest.mock import patch
    from app.modules.agentes import communication

    with _lock_communication, patch.object(communication.llm, "communication", return_value=modelo):
        yield


_lock_communication = RLock()


def executar_jsonl(caminho, casos, executar, *, orcamento, chave, refazer=False):
    """Um caso equivale a uma tentativa. Retoma pela chave e repara apenas a última linha incompleta."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a+b") as arq:
        fcntl.flock(arq, fcntl.LOCK_EX)
        arq.seek(0)
        anteriores = {}
        if refazer:
            arq.truncate(0)
        while linha := arq.readline():
            if not linha.endswith(b"\n"):
                arq.truncate(arq.tell() - len(linha))
                break
            registro = json.loads(linha)
            anteriores[registro["chave"]] = registro
        novos = 0
        resultados = []
        for caso in casos:
            ident = chave(caso)
            if ident in anteriores:
                resultados.append(anteriores[ident])
                continue
            if novos >= orcamento:
                continue
            novos += 1
            registro = {**executar(caso), "chave": ident}
            arq.write((json.dumps(registro, ensure_ascii=False) + "\n").encode())
            arq.flush()
            os.fsync(arq.fileno())
            resultados.append(registro)
    return resultados, novos
