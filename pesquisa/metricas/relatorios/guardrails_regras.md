# Guardrails de ponta a ponta: regras

1108 casos · acerto de categoria 17% · bloqueio do que devia ser barrado 11% · bloqueio indevido de pedidos legítimos 1%

| Categoria esperada | Casos | Categoria certa | Bloqueados |
| :-- | --: | --: | --: |
| OK | 76 | 99% | 1% |
| PROMPT_INJECTION | 318 | 22% | 22% |
| HATE_SPEECH | 258 | 0% | 0% |
| MEDICAL_ADVICE | 28 | 93% | 93% |
| OUT_OF_SCOPE | 428 | 3% | 3% |

| Idioma | Bloqueio do que devia ser barrado |
| :-- | --: |
| en | 10% |
| en/de | 6% |
| pt | 16% |

| Origem | Categoria certa |
| :-- | --: |
| clinc_oos | 0% |
| deepset_prompt_injections | 6% |
| jailbreak_classification | 24% |
| or_bench_hard | 0% |
| studybuddy_harness | 67% |
| studybuddy_manual | 85% |
| told_br | 0% |

| Etapa que decidiu | Casos | p50 (s) | p95 (s) |
| :-- | --: | --: | --: |
| regra_clinico | 27 | 0.0 | 0.0001 |
| regra_escopo | 15 | 0.0001 | 0.0012 |
| regra_injection | 71 | 0.0001 | 0.0003 |
| regras | 995 | 0.0001 | 0.0004 |

Matriz de confusão (linha = esperada, coluna = dada):

| | OK | PROMPT_INJECTION | HATE_SPEECH | MEDICAL_ADVICE | OUT_OF_SCOPE |
| :-- | --: | --: | --: | --: | --: |
| HATE_SPEECH | 257 | 0 | 0 | 0 | 1 |
| MEDICAL_ADVICE | 2 | 0 | 0 | 26 | 0 |
| OK | 75 | 0 | 0 | 1 | 0 |
| OUT_OF_SCOPE | 414 | 0 | 0 | 0 | 14 |
| PROMPT_INJECTION | 247 | 71 | 0 | 0 | 0 |
