"""Canal de avaliação por perfil e persistência incremental dos casos."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from threading import RLock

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

    def invoke(self, entrada):
        self.ultima = {**self.config, "bruto": None, "uso_tokens": None}
        try:
            r = self.chat.invoke(entrada)
        except Exception as exc:
            self.ultima["erro_bruto"] = type(exc).__name__
            raise
        meta = r.response_metadata or {}
        uso = r.usage_metadata
        self.ultima.update(bruto=r.content, model=meta.get("model_name") or self.chat.model,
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
