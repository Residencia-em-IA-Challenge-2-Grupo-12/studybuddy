# Métricas do Analysis: deterministico

Gerado por `python -m metricas.agentes.analysis.runner` (a partir de `pesquisa/`), 29 cenários de `metricas/agentes/analysis/cenarios.json`.

| Métrica | Meta | Resultado | Atingiu? |
| :-- | :-- | --: | :-: |
| Validade do contrato | 100% | 100% | sim |
| Integridade (regras duras) | 100% | 100% | sim |
| Alta carga no vale sem justificativa | 0 blocos | 0 | sim |
| Blocos com fallback no vale | – | 1 | – |
| Blocos de alta carga que cruzam bordas do pico | – | 3 | – |
| Aderência circadiana | ≥ 80% | 85% | sim |
| Cobertura de prazos | 100% | 100% | sim |
| Uso das janelas (pior cenário) | ≤ 75% | 100% | **não** |
| Adequação das pausas | 100% | 100% | sim |
| Sucesso do reajuste | 100% | 100% | sim |
| Acerto da resposta esperada | 100% | 100% | sim |
| Validation: aprovado sem reajuste (informativa) | – | 100% | – |
| Validation: aprovado em até 3 reajustes (informativa) | – | 100% | – |
| Validation: cobertura de prazos depois do ciclo (informativa) | – | 100% | – |
| Justificativa: JSON válido | ≥ 95% | – | – |
| Justificativa: citação válida | ≥ 95% | – | – |
| Justificativa: precisão das citações | ≥ 95% | – | – |
| Justificativa: técnica adequada | ≥ 95% | – | – |
| Justificativa: fidelidade (juiz) | ≥ 85% | – | – |
