"""Adaptador LangChain para a interface de chat completions em desenvolvimento/avaliação."""

import json

import httpx
from jsonschema.exceptions import ValidationError as ErroEsquema
from jsonschema.validators import validator_for
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, convert_to_openai_messages
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field


def formato_estruturado(schema: dict) -> dict:
    return {
        "type": "json_schema",
        "json_schema": {"name": schema.get("title") or "resposta", "schema": schema},
    }


class ChatOpenAICompat(BaseChatModel):
    model: str
    base_url: str
    client: httpx.Client = Field(exclude=True, repr=False)
    response_format: dict | None = None
    max_tokens: int | None = None
    temperature: float = 0.0
    reasoning_effort: str | None = None

    @property
    def _llm_type(self) -> str:
        return "openai_compat"

    @property
    def _identifying_params(self) -> dict:
        return {
            "model": self.model,
            "response_format": self.response_format or {},
            "temperature": self.temperature,
            "reasoning_effort": self.reasoning_effort,
        }

    def _generate(
        self, messages: list[BaseMessage], stop: list[str] | None = None, run_manager=None,
        *, response_format: dict | None = None, **kwargs,
    ) -> ChatResult:
        payload = {
            "model": self.model,
            "messages": convert_to_openai_messages(messages, text_format="string"),
            "temperature": self.temperature,
            **kwargs,
        }
        if formato := response_format or self.response_format:
            payload["response_format"] = formato
        if self.max_tokens is not None:
            payload.setdefault("max_tokens", self.max_tokens)
        if self.reasoning_effort:
            payload.setdefault("reasoning_effort", self.reasoning_effort)
        if stop:
            payload["stop"] = stop
        resposta = self.client.post(f"{self.base_url.rstrip('/')}/chat/completions", json=payload)
        resposta.raise_for_status()
        dados = resposta.json()
        escolha = dados["choices"][0]
        content = escolha["message"]["content"]
        if not isinstance(content, str):
            if escolha.get("finish_reason") == "length":
                raise ValueError("O servidor encerrou a resposta por limite de tokens (finish_reason=length) sem conteúdo textual.")
            raise ValueError("O servidor retornou uma resposta de chat sem conteúdo textual.")
        uso = dados.get("usage") or {}
        metadados_uso = None
        if "prompt_tokens" in uso and "completion_tokens" in uso:
            entrada, saida = uso["prompt_tokens"], uso["completion_tokens"]
            metadados_uso = {"input_tokens": entrada, "output_tokens": saida, "total_tokens": entrada + saida}
        mensagem = AIMessage(
            content=content, usage_metadata=metadados_uso,
            response_metadata={"model_name": dados.get("model", self.model), "finish_reason": escolha.get("finish_reason")},
        )
        return ChatResult(generations=[ChatGeneration(message=mensagem)])

    def with_structured_output(self, schema: dict | type[BaseModel], *, include_raw: bool = False, **kwargs):
        if kwargs:
            raise TypeError(f"Opções de saída estruturada desconhecidas: {', '.join(kwargs)}")
        esquema = schema if isinstance(schema, dict) else schema.model_json_schema()
        validador = validator_for(esquema)(esquema)

        def analisar(raw: AIMessage):
            try:
                if isinstance(schema, dict):
                    parsed = json.loads(raw.content)
                    validador.validate(parsed)
                else:
                    parsed = schema.model_validate_json(raw.content)
            except (ValueError, ErroEsquema) as exc:
                if include_raw:
                    return {"raw": raw, "parsed": None, "parsing_error": exc}
                raise
            return {"raw": raw, "parsed": parsed, "parsing_error": None} if include_raw else parsed

        return self.bind(response_format=formato_estruturado(esquema)) | RunnableLambda(analisar)
