"""Cliente HTTP do Ollama ([6.x]): sem servidor, `urlopen` é trocado por um falso."""

import io
import json
import urllib.error

import pytest

from app.infra import ollama_http


class _Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _urlopen_falso(enviados: list[dict], falhar_com_think: bool):
    def urlopen(req, timeout):
        corpo = json.loads(req.data)
        enviados.append(corpo)
        if falhar_com_think and "think" in corpo:
            raise urllib.error.HTTPError(req.full_url, 400, "think não suportado", {}, None)
        return _Resposta(json.dumps({"message": {"content": '  {"ok": true}  '}}).encode())
    return urlopen


def test_chat_devolve_o_conteudo_da_mensagem(monkeypatch):
    enviados: list[dict] = []
    monkeypatch.setattr(ollama_http.urllib.request, "urlopen", _urlopen_falso(enviados, falhar_com_think=False))
    assert ollama_http.chat("http://ollama:11434/", {"model": "m", "think": False}, timeout=1) == '{"ok": true}'
    assert len(enviados) == 1


def test_chat_repete_sem_think_quando_o_ollama_responde_400(monkeypatch):
    enviados: list[dict] = []
    monkeypatch.setattr(ollama_http.urllib.request, "urlopen", _urlopen_falso(enviados, falhar_com_think=True))
    assert ollama_http.chat("http://ollama:11434", {"model": "m", "think": False}, timeout=1) == '{"ok": true}'
    assert ["think" in e for e in enviados] == [True, False]


def test_chat_sem_think_nao_repete_o_erro(monkeypatch):
    def urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 400, "ruim", {}, None)

    monkeypatch.setattr(ollama_http.urllib.request, "urlopen", urlopen)
    with pytest.raises(urllib.error.HTTPError):
        ollama_http.chat("http://ollama:11434", {"model": "m"}, timeout=1)
