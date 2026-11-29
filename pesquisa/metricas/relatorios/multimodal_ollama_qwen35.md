# Métricas do Módulo Multimodal: `ollama_qwen35`

Gerado por `python -m metricas.agentes.multimodal.runner --modo real --com-perguntas` (a partir de `pesquisa/`), sobre `casos_extracao.json` (24 documentos/imagens) e `casos_perguntas_material.json` (12 perguntas).

## 1. Extração de Documentos e Imagens

| Métrica | Meta | Resultado | Atingiu? |
| :-- | :-- | --: | :-: |
| M1. Validade do contrato (ResultadoExtracao) | 100% | 100.0% | sim |
| M2. Precisão por campo | ≥ 85% | 88.0% | sim |
| M2. Recall por campo | ≥ 80% | 83.0% | sim |
| M2. F1 por campo | ≥ 82% | 85.4% | sim |
| M3. ANLS de texto extraído (τ=0.5) | ≥ 85% | 57.5% | **não** |
| M4. Datas exatas (prazos + janelas ISO) | ≥ 95% | 80.7% | **não** |
| M5. Evidência válida no documento | ≥ 95% | 99.5% | sim |
| M6. Taxa de alucinação | ≤ 5% | 0.3% | sim |
| M7. Taxa de confirmação (requer_confirmacao) | 10%–55% | 73.3% | **não** |
| M7. Recall de confirmação em itens incertos | ≥ 90% | 68.2% | **não** |
| M8. Queda de robustez (limpo → degradado) | ≤ 15 pp | 16.5 pp | **não** |
| M8. Abstenção segura em ilegíveis | 100% | 100.0% | sim |
| M10. Latência de extração p50 | – | 23012.35 ms | – |
| M10. Latência de extração p95 | ≤ 15000 ms | 30205.43 ms | **não** |

### Desempenho por campo

| Campo | Precisão | Recall | F1 |
| :-- | --: | --: | --: |
| `disciplina` | 93.3% | 91.3% | 92.3% |
| `titulo` | 80.0% | 78.3% | 79.1% |
| `carga` | 88.9% | 87.0% | 87.9% |
| `horas_estimadas` | 73.3% | 71.7% | 72.5% |
| `dificuldade` | 93.3% | 91.3% | 92.3% |
| `prazo` | 91.7% | 76.7% | 83.5% |
| `janelas` | 97.4% | 84.4% | 90.5% |

## 2. Perguntas sobre o Material Enviado ([6.4])

| Métrica | Meta | Resultado | Atingiu? |
| :-- | :-- | --: | :-: |
| M9. Citação com arquivo e página exatos | ≥ 90% | 87.5% | **não** |
| M9. Fidelidade ao material recuperado | ≥ 90% | 81.2% | **não** |
| M9. Recusa fora do material (porteiro) | ≥ 95% | 100.0% | sim |
