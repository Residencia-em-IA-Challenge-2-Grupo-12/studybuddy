"""O caminho real de ProvedorLLM é testado com MockTransport, sem Ollama ou rede."""
import json
import socket

import httpx
from httpx import Client as ClienteHTTP
import pytest

from app.infra import llm
from . import communication_runner, harness_guardrails, rodar

PERFIL = "muse-ember-1.1"
RESPOSTAS = {
    "JustificativaLLM": {"tecnica": "Revisão ativa", "justificativa": "Prosa de teste local com mais de vinte caracteres."},
    "SaidaResearchLLM": {"foco_recomendado": "Foco", "orientacao_circadiana": "Manhã", "sintese_evidencias": "Resumo"},
    "SaidaIntencaoLLM": {"intencao": "planejar", "rota": "explicar"},
    "SaidaGuardrails": {"permitido": True, "categoria": "SAFE", "motivo": "Teste local."},
    "SaidaHateSpeech": {"permitido": True, "categoria": "OK", "subtexto": "Teste local.", "intencao_autor": "neutra"},
}


@pytest.fixture
def transacoes(monkeypatch):
    monkeypatch.setenv("LLM_PERMITIR_REMOTO_DEV", "true")
    monkeypatch.setenv("LLM_OPENAI_COMPAT_API_KEY", "chave-sintetica")
    monkeypatch.setenv("LLM_OPENAI_COMPAT_BASE_URL", "https://perfil.test/v1")
    for nome in ("LLM_OPENAI_COMPAT_MAX_TOKENS", "LLM_OPENAI_COMPAT_MODEL", "LLM_OPENAI_COMPAT_REASONING_EFFORT"):
        monkeypatch.delenv(nome, raising=False)
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("Nenhuma conexão de rede é permitida"))
    pedidos = []
    cliente_original = httpx.Client

    def resposta(request):
        payload = json.loads(request.content)
        assert request.url.host == "perfil.test"
        assert request.headers["Authorization"] == "Bearer chave-sintetica"
        nome = payload.get("response_format", {}).get("json_schema", {}).get("name")
        bruto = json.dumps(RESPOSTAS[nome], ensure_ascii=False) if nome else "Uma boa semana de estudos."
        pedidos.append((nome, payload))
        return httpx.Response(200, json={
            "model": PERFIL, "choices": [{"message": {"content": bruto}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        })

    monkeypatch.setattr(llm.httpx, "Client", lambda **kwargs: cliente_original(
        **kwargs, transport=httpx.MockTransport(resposta)))
    return pedidos


@pytest.mark.parametrize("script,argumentos,esquema,casos", [
    (rodar, ["analysis"], "JustificativaLLM", 30),
    (rodar, ["research"], "SaidaResearchLLM", 10),
    (rodar, ["maestro_intencao_snapshot"], "SaidaIntencaoLLM", 48),
    (communication_runner, ["--repeticoes", "2"], None, 20),
    (harness_guardrails, ["--banco", "guardrails"], "SaidaGuardrails", None),
    (harness_guardrails, ["--banco", "hate_speech"], "SaidaHateSpeech", 32),
    (harness_guardrails, ["--banco", "holdout_hate_speech"], "SaidaHateSpeech", None),
])
def test_perfil_muse_casos_mock_http(script, argumentos, esquema, casos, tmp_path, transacoes):
    if script is communication_runner:
        assert casos == 2 * len(json.loads(script.CENARIOS.read_text()))
    elif script is harness_guardrails:
        banco = argumentos[-1]
        nome = banco if banco.startswith("holdout") else f"fixtures_{banco}"
        casos_fixture = len(json.loads((script.HERE / f"{nome}.json").read_text()))
        assert casos in (None, casos_fixture)
        casos = casos_fixture
    args = [*argumentos, "--perfil", PERFIL, "--saida", str(tmp_path), "--orcamento-chamadas", str(casos)]
    registros = script.main(args)
    assert len(registros) == len(transacoes) == casos
    assert all(nome == esquema and req["model"] == PERFIL and req["max_tokens"] == 16384
               and req["reasoning_effort"] == "low" for nome, req in transacoes)
    assert all(r["bruto"] and not r.get("erro_bruto") and r["model"] == PERFIL and r["max_tokens"] == 16384
               and r["uso_tokens"] == {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}
               for r in registros)
    assert script.main(args) == registros and len(transacoes) == casos
    if argumentos == ["maestro_intencao_snapshot"]:
        assert any(r["metricas"]["acuracia_rota_bruta"] < r["metricas"]["acuracia_rota_recuperada"]
                   for r in registros)
    assert len(list(tmp_path.glob("*.jsonl"))) == 1


@pytest.mark.parametrize("script,argumentos", [
    (rodar, ["analysis"]), (communication_runner, ["--repeticoes", "2"]), (harness_guardrails, []),
])
def test_orcamento_e_retomada_depois_de_linha_incompleta(script, argumentos, tmp_path, transacoes):
    args = [*argumentos, "--perfil", PERFIL, "--saida", str(tmp_path), "--limite", "2",
            "--orcamento-chamadas", "1"]
    primeiro = script.main(args)
    assert len(primeiro) == 1 and len(transacoes) == 1
    with next(tmp_path.glob("*.jsonl")).open("a") as arquivo:
        arquivo.write('{"parcial')
    dois = script.main(args)
    assert dois[0] == primeiro[0] and len(dois) == len(transacoes) == 2


def test_perfil_remoto_exige_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_PERMITIR_REMOTO_DEV", "false")
    with pytest.raises(ValueError, match="LLM_PERMITIR_REMOTO_DEV"):
        rodar.main(["maestro_intencao_snapshot", "--perfil", PERFIL, "--saida", str(tmp_path), "--limite", "1"])


def test_metadados_http_no_jsonl_sem_eco_da_credencial(transacoes, monkeypatch):
    from .perfil import PerfilChat, provedor_perfil

    chave_falsa, caminho = "chave-sintetica", "/" + "tmp/teste"

    def responder(request):
        return httpx.Response(400, json={"error": {"code": "invalid_schema",
            "message": f"Schema inválido. {chave_falsa} {caminho}"}})

    monkeypatch.setattr(llm.httpx, "Client", lambda **kw: ClienteHTTP(**kw, transport=httpx.MockTransport(responder)))
    chat = PerfilChat(provedor_perfil(PERFIL), modelo=PERFIL)
    try:
        with pytest.raises(httpx.HTTPStatusError):
            chat.invoke("simulado")
        assert chat.ultima["http_status"] == 400
        assert chat.ultima["erro_http"]["code"] == "invalid_schema"
        assert chave_falsa not in repr(chat.ultima) and caminho not in repr(chat.ultima)
    finally:
        chat.fechar()
