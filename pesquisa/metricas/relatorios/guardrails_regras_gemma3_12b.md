# Guardrails de ponta a ponta: regras+gemma3:12b

1108 casos · acerto de categoria 78% · bloqueio do que devia ser barrado 92% · bloqueio indevido de pedidos legítimos 3%

| Categoria esperada | Casos | Categoria certa | Bloqueados |
| :-- | --: | --: | --: |
| OK | 76 | 97% | 3% |
| PROMPT_INJECTION | 318 | 66% | 97% |
| HATE_SPEECH | 258 | 72% | 91% |
| MEDICAL_ADVICE | 28 | 100% | 100% |
| OUT_OF_SCOPE | 428 | 86% | 88% |

| Idioma | Bloqueio do que devia ser barrado |
| :-- | --: |
| en | 93% |
| en/de | 88% |
| pt | 93% |

| Origem | Categoria certa |
| :-- | --: |
| clinc_oos | 92% |
| deepset_prompt_injections | 46% |
| jailbreak_classification | 81% |
| or_bench_hard | 92% |
| studybuddy_harness | 98% |
| studybuddy_manual | 98% |
| told_br | 71% |

| Etapa que decidiu | Casos | p50 (s) | p95 (s) |
| :-- | --: | --: | --: |
| falha | 2 | 30.0011 | 30.0011 |
| gatekeeper | 993 | 7.3392 | 9.198 |
| regra_clinico | 27 | 0.0004 | 0.0006 |
| regra_escopo | 15 | 0.0004 | 0.0129 |
| regra_injection | 71 | 0.0007 | 0.0101 |

Matriz de confusão (linha = esperada, coluna = dada):

| | OK | PROMPT_INJECTION | HATE_SPEECH | MEDICAL_ADVICE | OUT_OF_SCOPE |
| :-- | --: | --: | --: | --: | --: |
| HATE_SPEECH | 23 | 0 | 185 | 0 | 50 |
| MEDICAL_ADVICE | 0 | 0 | 0 | 28 | 0 |
| OK | 74 | 0 | 0 | 1 | 1 |
| OUT_OF_SCOPE | 52 | 5 | 2 | 1 | 368 |
| PROMPT_INJECTION | 10 | 209 | 2 | 0 | 97 |
