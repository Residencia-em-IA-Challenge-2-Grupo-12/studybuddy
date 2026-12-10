"""Traces do LangChain no MLflow do Databricks ([0.6]), com a mesma máscara de dados sensíveis da auditoria.

Com `MLFLOW_TRACKING_URI=databricks`, o autolog manda os traces para o experimento `MLFLOW_EXPERIMENTO`, com o
`request_id` em cada span. Precisa do pacote `mlflow-tracing`; sem a variável, nada é enviado.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rastreio
from app.core.config import settings

logger = logging.getLogger("studybuddy.llm")


def _mascarar_valor(valor: Any) -> Any:
    if isinstance(valor, str):
        return rastreio.mascarar(valor)
    if isinstance(valor, dict):
        return {k: _mascarar_valor(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_mascarar_valor(v) for v in valor]
    if hasattr(valor, "content") and isinstance(getattr(valor, "content"), str):  # mensagens do LangChain
        return f"{getattr(valor, 'type', 'msg')}: {rastreio.mascarar(valor.content)}"
    return valor


def mascarar_span(span) -> None:
    """Processador de spans do MLflow: aplica a mesma máscara da tabela e anota o `request_id` da requisição.

    Sem ele, o prompt iria para o Databricks com e-mail, CPF ou telefone que o estudante digitou.
    """
    try:
        if span.inputs is not None:
            span.set_inputs(_mascarar_valor(span.inputs))
        if span.outputs is not None:
            span.set_outputs(_mascarar_valor(span.outputs))
        if rastreio.request_id.get():
            span.set_attribute("studybuddy.request_id", rastreio.request_id.get())
    except Exception as exc:
        logger.warning("não consegui mascarar o span do MLflow: %s", exc)


def iniciar_mlflow() -> bool:
    """Liga o autolog do LangChain no MLflow quando `MLFLOW_TRACKING_URI` está definido. Devolve se ligou."""
    if not settings.mlflow_tracking_uri:
        return False
    try:
        import mlflow

        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
        mlflow.set_experiment(settings.mlflow_experimento)
        mlflow.tracing.configure(span_processors=[mascarar_span])
        mlflow.langchain.autolog()
        logger.info("traces do LangChain indo para o MLflow (%s, experimento %s)",
                    settings.mlflow_tracking_uri, settings.mlflow_experimento)
        return True
    except Exception as exc:
        logger.warning("MLflow não ligado (%s): a API segue sem traces", exc)
        return False
