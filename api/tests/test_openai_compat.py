"""Adaptador textual e auditoria em um servidor simulado, sem rede."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.documents import Document
from langchain_ollama import ChatOllama
from pydantic import SecretStr, ValidationError

from app.core import config as config_app, rastreio
from app.core.config import Settings, settings
from app.core.rastreio import RegistradorChamadas
from app.modules.agentes.analysis import AgenteAnalysis
from app.modules.agentes.analysis.justificativa import JustificativaLLM, justificar_material
from app.modules.agentes.contratos import ContextoEstudante
from app.modules.guardrails.gatekeeper import PROMPT_HATE_SPEECH, verificar_hate_speech
from app.infra import auditoria, llm
from app.infra.openai_compat import ChatOpenAICompat

BOA = {
    "tecnica": "Recuperação ativa",
    "justificativa": "Recupere a definição antes de consultar o material [Fonte: artigo_05].",
    "preset_id": "pomodoro_25_5",
    "card_id": "card_recuperacao_ativa",
}


@pytest.fixture
def servidor():
    pedidos, respostas = [], []

    def atender(req):
        pedidos.append((req, json.loads(req.content)))
        return httpx.Response(200, json={
            "model": "teste",
            "choices": [{"message": {"content": respostas.pop(0)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4},
        })

    with httpx.Client(transport=httpx.MockTransport(atender)) as client:
        yield client, pedidos, respostas


def test_chat_texto_e_saida_estruturada(servidor):
    client, pedidos, respostas = servidor
    respostas.extend(["Olá", json.dumps(BOA)])
    chat = ChatOpenAICompat(model="teste", base_url="https://invalido.test/v1/", client=client)
    texto = chat.invoke("Cumprimente")
    assert texto.content == "Olá" and texto.usage_metadata["total_tokens"] == 7
    assert "response_format" not in pedidos[0][1]

    parsed = chat.with_structured_output(JustificativaLLM).invoke("Sugira uma técnica")
    assert parsed == JustificativaLLM.model_validate(BOA)
    req, corpo = pedidos[1]
    assert req.method == "POST" and req.url.path == "/v1/chat/completions"
    assert corpo["messages"] == [{"role": "user", "content": "Sugira uma técnica"}]
    assert corpo["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "JustificativaLLM", "schema": JustificativaLLM.model_json_schema()},
    }


def test_auditoria_distingue_json_malformado_esquema_e_fallback(servidor, monkeypatch):
    client, pedidos, respostas = servidor
    monkeypatch.setattr(settings, "auditoria_ativa", True)
    chat = ChatOpenAICompat(
        model="teste", base_url="https://invalido.test/v1", client=client, callbacks=[RegistradorChamadas("analysis")],
    )
    estruturado = chat.with_structured_output(JustificativaLLM, include_raw=True)
    respostas.extend(['{"tecnica":', '{"tecnica": "incompleta"}'])
    for _ in range(2):
        obtido = estruturado.invoke("Sugira uma técnica")
        assert obtido["parsed"] is None and isinstance(obtido["parsing_error"], ValidationError)
    colunas = ("agente", "modelo", "json_valido", "erro", "tokens_entrada", "tokens_saida")
    assert [tuple(linha[c] for c in colunas) for linha in auditoria.armazem().linhas] == [
        ("analysis", "teste", 0, "json_malformado", 3, 4),
        ("analysis", "teste", 1, "resposta_fora_do_esquema", 3, 4),
    ]

    ctx = ContextoEstudante.model_validate_json(
        (Path(__file__).parent / "fixtures/contexto/matutino.json").read_text(encoding="utf-8")
    )
    m = ctx.materiais[0]
    blocos = [b for b in AgenteAnalysis().propor(ctx).blocos if b.material_id == m.id]
    chat = chat.model_copy(update={"response_format": pedidos[0][1]["response_format"]})
    respostas.append('{"tecnica": "incompleta"}')
    novos, relato = justificar_material(
        m, blocos, ctx, chat=chat,
        buscar=lambda _: [Document(page_content="evidência", metadata={"source": "artigo_05"})],
    )
    assert novos == blocos and not relato.usou_llm and relato.motivo_padrao.startswith("JSON fora do esquema")
    _, sem_busca = justificar_material(m, blocos, ctx, chat=chat, buscar=lambda _: [])
    assert not sem_busca.usou_llm and sem_busca.motivo_padrao
    assert len(pedidos) == 3
    assert len(auditoria.armazem().linhas) == 3


def test_provedor_exige_opt_in_e_usa_ollama_por_padrao():
    assert Settings.model_fields["llm_provedor"].default == "ollama"
    with pytest.raises(ValueError, match="exige LLM_PERMITIR_REMOTO_DEV=true"):
        llm.ProvedorLLM(Settings(_env_file=None, llm_provedor="openai_compat", llm_permitir_remoto_dev=False))
    config = Settings(_env_file=None)
    assert isinstance(llm.ProvedorLLM(config).chat("ollama", timeout=1), ChatOllama)


def test_provedor_nao_envia_authorization_com_segredo_vazio(monkeypatch):
    def responder(req):
        assert "Authorization" not in req.headers
        return httpx.Response(200, json={"choices": [{"message": {"content": "Olá"}}]})

    def cliente(**kwargs):
        return httpx.Client(transport=httpx.MockTransport(responder), **kwargs)

    monkeypatch.setattr(llm, "httpx", SimpleNamespace(Client=cliente))
    config = Settings(_env_file=None, llm_provedor="openai_compat", llm_permitir_remoto_dev=True,
                      llm_openai_compat_api_key=SecretStr(""))
    chat = llm.ProvedorLLM(config).chat("teste", timeout=1)
    with chat.client:
        assert chat.invoke("Cumprimente").content == "Olá"


def test_selecao_do_provedor_so_se_aplica_aos_nove_papeis_textuais(monkeypatch, servidor):
    client, _, _ = servidor
    monkeypatch.setattr(llm, "settings", Settings(
        _env_file=None, llm_provedor="openai_compat", llm_permitir_remoto_dev=True,
        llm_openai_compat_model="remoto", llm_openai_compat_api_key=SecretStr("teste"),
    ))
    clientes = []

    def cliente(**kwargs):
        clientes.append(kwargs)
        return client

    monkeypatch.setattr(llm, "httpx", SimpleNamespace(Client=cliente))
    texto = (llm.gerador, llm.communication, llm.triagem, llm.analysis, llm.research, llm.guardrails,
             llm.guardrails_fallback, llm.guardrails_veredito, llm.moderacao)
    multimodal = (llm.multimodal, llm.multimodal_fallback)
    for criar in (*texto, *multimodal):
        criar.cache_clear()
    try:
        for criar in texto:
            chat = criar()
            assert isinstance(chat, ChatOpenAICompat) and chat.model == "remoto"
        assert all(c["headers"] == {"Authorization": "Bearer teste"} for c in clientes)
        assert llm.analysis("modelo-do-experimento").model == "modelo-do-experimento"
        for criar in multimodal:
            assert isinstance(criar(), ChatOllama)
    finally:
        for criar in (*texto, *multimodal):
            criar.cache_clear()


@pytest.fixture
def fabricas_guardrails():
    fabricas = (llm.guardrails_veredito, llm.moderacao)
    for criar in fabricas:
        criar.cache_clear()
    yield fabricas
    for criar in fabricas:
        criar.cache_clear()


@pytest.mark.parametrize(("opcoes", "limite"), [({}, 160), ({"ollama_guardrails_max_tokens": 200}, 200)])
def test_perfil_ollama_limite_guardrails(monkeypatch, fabricas_guardrails, opcoes, limite):
    config = Settings(_env_file=None, llm_perfil="ollama", **opcoes)
    monkeypatch.setattr(llm, "settings", config)
    for criar in fabricas_guardrails:
        assert criar().num_predict == limite


def test_openai_compat_preserva_limite_do_papel(monkeypatch, servidor, fabricas_guardrails):
    client, pedidos, respostas = servidor
    respostas.extend(["ok", "ok"])
    monkeypatch.setattr(llm, "httpx", SimpleNamespace(Client=lambda **_: client))
    monkeypatch.setattr(llm, "settings", Settings(
        _env_file=None, llm_provedor="openai_compat", llm_permitir_remoto_dev=True,
    ))
    for criar in fabricas_guardrails:
        chat = criar()
        assert chat.max_tokens == 160 and chat.reasoning_effort is None
        assert chat.invoke("Teste").content == "ok"
        _, corpo = pedidos[-1]
        assert corpo["max_tokens"] == 160
        assert "reasoning_effort" not in corpo
        assert corpo["temperature"] == 0.0


def test_perfil_muse_exige_opt_in_e_configura_guardrails(monkeypatch, servidor, fabricas_guardrails):
    client, pedidos, respostas = servidor
    respostas.extend(["ok", '{"permitido": true, "categoria": "OK"}'])
    monkeypatch.setattr(llm, "httpx", SimpleNamespace(Client=lambda **_: client))
    config = Settings(_env_file=None, llm_perfil="muse-ember-1.1")
    with pytest.raises(ValueError, match="exige LLM_PERMITIR_REMOTO_DEV=true"):
        llm.ProvedorLLM(config)

    config = Settings(
        _env_file=None, llm_perfil="muse-ember-1.1", llm_permitir_remoto_dev=True,
        ollama_moderacao_model="llama-guard3:1b",
    )
    monkeypatch.setattr(llm, "settings", config)
    monkeypatch.setattr(config_app, "settings", config)
    for criar in fabricas_guardrails:
        chat = criar()
        assert isinstance(chat, ChatOpenAICompat)
        assert chat.base_url == "https://api.meta.ai/v1"
        assert chat.model == "muse-ember-1.1"
        assert chat.max_tokens == 16384
        assert chat.reasoning_effort == "low"
        assert chat.temperature == 0.0
    assert llm.guardrails_veredito().invoke("Teste").content == "ok"
    req, corpo = pedidos[0]
    assert str(req.url) == "https://api.meta.ai/v1/chat/completions"
    assert corpo["max_tokens"] == 16384
    assert corpo["reasoning_effort"] == "low"
    mensagem = "Como estudar física?"
    assert verificar_hate_speech(mensagem).permitido
    _, corpo_moderacao = pedidos[1]
    assert corpo_moderacao["messages"][0]["content"] == PROMPT_HATE_SPEECH.format(mensagem=mensagem)


@pytest.mark.parametrize("origem", ["settings", "monkeypatch", "dotenv"])
def test_config_explicita_sobrescreve_perfil(origem, tmp_path, monkeypatch, servidor):
    client, pedidos, respostas = servidor
    respostas.append("ok")
    monkeypatch.setattr(llm, "httpx", SimpleNamespace(Client=lambda **_: client))
    perfil = dict(llm_perfil="muse-ember-1.1", llm_permitir_remoto_dev=True)
    overrides = dict(
        llm_openai_compat_max_tokens=4096, llm_openai_compat_reasoning_effort="minimal",
        llm_openai_compat_model="outro", llm_temperature=0.3,
    )
    if origem == "settings":
        config = Settings(_env_file=None, **perfil, **overrides)
    elif origem == "monkeypatch":
        config = Settings(_env_file=None, **perfil)
        for campo, valor in overrides.items():
            monkeypatch.setattr(config, campo, valor)
    else:
        env = tmp_path / ".env"
        env.write_text("\n".join(f"{campo.upper()}={valor}" for campo, valor in overrides.items()), encoding="utf-8")
        config = Settings(_env_file=env, **perfil)

    chat = llm.ProvedorLLM(config).chat("local", timeout=1, max_tokens=160)
    assert chat.invoke("Teste").content == "ok"
    _, corpo = pedidos[0]
    assert corpo["model"] == "outro"
    assert corpo["max_tokens"] == 4096
    assert corpo["reasoning_effort"] == "minimal"
    assert corpo["temperature"] == 0.3


def test_provedor_explicito_igual_ao_padrao_sobrescreve_perfil_remoto():
    config = Settings(_env_file=None, llm_perfil="muse-ember-1.1", llm_provedor="ollama")
    assert isinstance(llm.ProvedorLLM(config).chat("local", timeout=1), ChatOllama)


@pytest.mark.parametrize(("campo", "valor"), [
    ("llm_perfil", "nao-existe"), ("llm_openai_compat_reasoning_effort", "typo"),
])
def test_settings_rejeita_config_invalida(campo, valor):
    with pytest.raises(ValidationError, match=campo):
        Settings(_env_file=None, **{campo: valor})


@pytest.mark.parametrize("vazio", ["", " \t "])
def test_settings_normaliza_opcoes_vazias(vazio):
    config = Settings(
        _env_file=None, llm_perfil=vazio, llm_openai_compat_reasoning_effort=vazio,
        llm_openai_compat_max_tokens=vazio, ollama_guardrails_max_tokens=vazio,
    )
    assert config.llm_perfil is None
    assert config.llm_openai_compat_reasoning_effort is None
    assert config.llm_openai_compat_max_tokens is None
    assert config.ollama_guardrails_max_tokens is None


def test_finish_reason_length_sem_texto_explica_limite():
    def responder(_):
        return httpx.Response(200, json={
            "model": "muse-ember-1.1",
            "choices": [{"message": {"role": "assistant", "content": None}, "finish_reason": "length"}],
        })

    with httpx.Client(transport=httpx.MockTransport(responder)) as client:
        chat = ChatOpenAICompat(model="muse-ember-1.1", base_url="https://invalido.test/v1", client=client)
        with pytest.raises(ValueError, match="finish_reason=length"):
            chat.invoke("Olá")


def test_perfil_nao_trunca_max_tokens_maior_do_chamador(monkeypatch, servidor):
    client, pedidos, respostas = servidor
    respostas.extend(["ok", "ok", "ok", "ok"])
    monkeypatch.setattr(llm, "httpx", SimpleNamespace(Client=lambda **_: client))
    base = dict(llm_perfil="muse-ember-1.1", llm_permitir_remoto_dev=True)

    c_padrao = Settings(_env_file=None, **base)
    assert llm.ProvedorLLM(c_padrao).chat("local", timeout=1, max_tokens=20000).invoke("1").content == "ok"
    assert pedidos[-1][1]["max_tokens"] == 20000

    assert llm.ProvedorLLM(c_padrao).chat("local", timeout=1, max_tokens=160).invoke("2").content == "ok"
    assert pedidos[-1][1]["max_tokens"] == 16384

    c_override = Settings(_env_file=None, **base, llm_openai_compat_max_tokens=4096)
    assert llm.ProvedorLLM(c_override).chat("local", timeout=1, max_tokens=20000).invoke("3").content == "ok"
    assert pedidos[-1][1]["max_tokens"] == 4096

    c_vazio = Settings(_env_file=None, **base, llm_openai_compat_max_tokens="")
    assert llm.ProvedorLLM(c_vazio).chat("local", timeout=1, max_tokens=160).invoke("4").content == "ok"
    assert pedidos[-1][1]["max_tokens"] == 160
