# Métricas do Módulo Multimodal: `baseline_fake`

Gerado por `python -m metricas.agentes.multimodal.runner --modo fake` (a partir de `pesquisa/`), sobre `casos_extracao.json` (24 documentos/imagens) e `casos_perguntas_material.json` (12 perguntas).

## 1. Extração de Documentos e Imagens

| Métrica | Meta | Resultado | Atingiu? |
| :-- | :-- | --: | :-: |
| M1. Validade do contrato (ResultadoExtracao) | 100% | 100.0% | sim |
| M2. Precisão por campo | ≥ 85% | 100.0% | sim |
| M2. Recall por campo | ≥ 80% | 100.0% | sim |
| M2. F1 por campo | ≥ 82% | 100.0% | sim |
| M3. ANLS de texto extraído (τ=0.5) | ≥ 85% | 100.0% | sim |
| M4. Datas exatas (prazos + janelas ISO) | ≥ 95% | 100.0% | sim |
| M5. Evidência válida no documento | ≥ 95% | 100.0% | sim |
| M6. Taxa de alucinação | ≤ 5% | 0.0% | sim |
| M7. Taxa de confirmação (requer_confirmacao) | 10%–55% | 47.8% | sim |
| M7. Recall de confirmação em itens incertos | ≥ 90% | 100.0% | sim |
| M8. Queda de robustez (limpo → degradado) | ≤ 15 pp | 0.0 pp | sim |
| M8. Abstenção segura em ilegíveis | 100% | 100.0% | sim |
| M10. Latência de extração p50 | – | 0.03 ms | – |
| M10. Latência de extração p95 | ≤ 15000 ms | 0.08 ms | sim |

### Desempenho por campo

| Campo | Precisão | Recall | F1 |
| :-- | --: | --: | --: |
| `disciplina` | 100.0% | 100.0% | 100.0% |
| `titulo` | 100.0% | 100.0% | 100.0% |
| `carga` | 100.0% | 100.0% | 100.0% |
| `horas_estimadas` | 100.0% | 100.0% | 100.0% |
| `dificuldade` | 100.0% | 100.0% | 100.0% |
| `prazo` | 100.0% | 100.0% | 100.0% |
| `janelas` | 100.0% | 100.0% | 100.0% |

## 2. Perguntas sobre o Material Enviado ([6.4])

| Métrica | Meta | Resultado | Atingiu? |
| :-- | :-- | --: | :-: |
| M9. Citação com arquivo e página exatos | ≥ 90% | 100.0% | sim |
| M9. Fidelidade ao material recuperado | ≥ 90% | 100.0% | sim |
| M9. Recusa fora do material (porteiro) | ≥ 95% | 100.0% | sim |
