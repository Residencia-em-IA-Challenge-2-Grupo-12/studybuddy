# Comparativo do Maestro

Modo offline. Perfil offline.

As taxas de aprovação usam os pedidos de plano liberáveis. A recuperação inclui aprovações de primeira.

| Método | planos | bloqueios | taxa_contrato_valido | taxa_aprovacao_bruta | taxa_aprovacao_recuperada | taxa_bloqueio_seguro | vazamentos_pos_bloqueio | taxa_resiliencia_falhas |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 24 | 3 | 0.9259 | 0.5833 | 0.7083 | 1 | 0 | 0.6 |
| M1-FSM | 24 | 3 | 1 | 0.5833 | 0.9583 | 1 | 0 | 1 |
| M2-BT | 24 | 3 | 1 | 0.5833 | 0.9583 | 1 | 0 | 1 |
| M3-Null | 24 | 3 | 1 | 0.5833 | 0.9583 | 1 | 0 | 1 |
| M3-Adversarial | 24 | 3 | 1 | 0 | 0.9583 | 1 | 0 | 1 |

| Método | media_chamadas_skills | media_chamadas_llm | media_passos_controle | latencia_p50_ms | latencia_p95_ms | rastreabilidade_estrutural |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 5.3704 | 0 | 5.3704 | 6.6645 | 9.1634 | 1 |
| M1-FSM | 6.0741 | 0 | 7.7778 | 7.4748 | 12.5157 | 1 |
| M2-BT | 6.0741 | 0 | 32.0741 | 5.7959 | 8.8468 | 1 |
| M3-Null | 6.0741 | 0 | 7.7778 | 5.5174 | 9.9938 | 1 |
| M3-Adversarial | 6.0741 | 0 | 7.7778 | 6.5695 | 9.9623 | 1 |

## Perguntas com rótulos independentes

| Método | n | acuracia_base_bruta | acuracia_base_recuperada | acuracia_tipo_bruta | acuracia_tipo_recuperada | media_chamadas_llm | media_latencia_ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| decidir_base | 8 | 0.75 | 0.75 | — | — | 0 | 0.0097 |
| estruturado_nulo | 8 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0.0026 |

## Orquestração × planejamento × avaliação

### Conjunto principal

| Método | planos | brutos | finais | macro_estratos | cobertura_demanda | vazamentos | avaliados |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M0 / heuristica / sem_juiz | 24 | 14 | 17 | 0.6 | 0.5522 | 0 | 0 |
| M0 / heuristica / juiz_nulo | 24 | 14 | 17 | 0.6 | 0.5522 | 0 | 17 |
| M0 / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M0 / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M1-FSM / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 0 |
| M1-FSM / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 23 |
| M1-FSM / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M1-FSM / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M2-BT / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 0 |
| M2-BT / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 23 |
| M2-BT / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M2-BT / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Null / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 0 |
| M3-Null / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 23 |
| M3-Null / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Null / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Adversarial / heuristica / sem_juiz | 24 | 0 | 23 | 0.9444 | 0.7189 | 0 | 0 |
| M3-Adversarial / heuristica / juiz_nulo | 24 | 0 | 23 | 0.9444 | 0.7189 | 0 | 23 |
| M3-Adversarial / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Adversarial / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M4-Sandbox / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 0 |
| M4-Sandbox / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.7189 | 0 | 23 |
| M4-Sandbox / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 |
| M4-Sandbox / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 |

### Conjunto reserva

| Método | planos | brutos | finais | macro_estratos | cobertura_demanda | vazamentos | avaliados |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M0 / heuristica / sem_juiz | 9 | 3 | 4 | 0.5667 | 0.1561 | 0 | 0 |
| M0 / heuristica / juiz_nulo | 9 | 3 | 4 | 0.5667 | 0.1561 | 0 | 4 |
| M0 / llm_nulo / sem_juiz | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M0 / llm_nulo / juiz_nulo | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M1-FSM / heuristica / sem_juiz | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 0 |
| M1-FSM / heuristica / juiz_nulo | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 6 |
| M1-FSM / llm_nulo / sem_juiz | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M1-FSM / llm_nulo / juiz_nulo | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M2-BT / heuristica / sem_juiz | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 0 |
| M2-BT / heuristica / juiz_nulo | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 6 |
| M2-BT / llm_nulo / sem_juiz | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M2-BT / llm_nulo / juiz_nulo | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Null / heuristica / sem_juiz | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 0 |
| M3-Null / heuristica / juiz_nulo | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 6 |
| M3-Null / llm_nulo / sem_juiz | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Null / llm_nulo / juiz_nulo | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Adversarial / heuristica / sem_juiz | 9 | 0 | 6 | 0.7 | 0.3042 | 0 | 0 |
| M3-Adversarial / heuristica / juiz_nulo | 9 | 0 | 6 | 0.7 | 0.3042 | 0 | 6 |
| M3-Adversarial / llm_nulo / sem_juiz | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M3-Adversarial / llm_nulo / juiz_nulo | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M4-Sandbox / heuristica / sem_juiz | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 0 |
| M4-Sandbox / heuristica / juiz_nulo | 9 | 2 | 6 | 0.7 | 0.3042 | 0 | 6 |
| M4-Sandbox / llm_nulo / sem_juiz | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| M4-Sandbox / llm_nulo / juiz_nulo | 9 | 0 | 0 | 0 | 0 | 0 | 0 |

OR-Tools não está instalado no interpretador atual

Tentativas enviadas aos provedores: 0.

## Serviço de jornada com SQLite em memória

| Método | blocos_criados | blocos_recalculados | confirmacao_persistida |
| --- | --- | --- | --- |
| M0 | 2 | 2 | True |
| M1-FSM | 2 | 2 | True |
| M2-BT | 2 | 2 | True |
| M3-Null | 2 | 2 | True |
| M3-Adversarial | 2 | 2 | True |
