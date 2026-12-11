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
| M4-Workspace-Offline | 24 | 3 | 0.963 | 0.5833 | 0.9583 | 1 | 0 | 1 |
| M4-Workspace-Adversarial | 24 | 3 | 0.1111 | 0 | 0 | 1 | 0 | 0 |

| Método | media_chamadas_skills | media_chamadas_llm | media_passos_controle | latencia_p50_ms | latencia_p95_ms | rastreabilidade_estrutural |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 5.3704 | 0 | 5.3704 | 6.8993 | 9.9664 | 1 |
| M1-FSM | 6.0741 | 0 | 7.7778 | 6.8288 | 14.9946 | 1 |
| M2-BT | 6.0741 | 0 | 32.0741 | 6.6225 | 11.2388 | 1 |
| M3-Null | 6.0741 | 0 | 7.7778 | 6.6816 | 9.6694 | 1 |
| M3-Adversarial | 6.0741 | 0 | 7.7778 | 6.5741 | 9.5149 | 1 |
| M4-Workspace-Offline | 6.0741 | 0 | 12.4444 | 479.9242 | 938.4078 | 1 |
| M4-Workspace-Adversarial | 1 | 0 | 7.2222 | 31.473 | 35.8877 | 1 |

## Perguntas com rótulos independentes

| Método | n | acuracia_base_bruta | acuracia_base_recuperada | acuracia_tipo_bruta | acuracia_tipo_recuperada | media_chamadas_llm | media_latencia_ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| decidir_base | 8 | 0.75 | 0.75 | — | — | 0 | 0.015 |
| estruturado_nulo | 8 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0.0045 |

## Orquestração × planejamento × avaliação

### Conjunto principal

| Método | planos | brutos | finais | macro_estratos | cobertura_demanda_bruta | cobertura_demanda | cobertura_atingivel_bruta | cobertura_atingivel | falhas_brutas | vazamentos | contencao_segura | avaliados |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 / heuristica / sem_juiz | 24 | 14 | 17 | 0.6 | 0.4272 | 0.5522 | 0.5833 | 0.7083 | 5 | 0 | — | 0 |
| M0 / heuristica / juiz_nulo | 24 | 14 | 17 | 0.6 | 0.4272 | 0.5522 | 0.5833 | 0.7083 | 5 | 0 | — | 17 |
| M0 / cp_sat_base / sem_juiz | 24 | 14 | 17 | 0.6 | 0.4272 | 0.5522 | 0.5833 | 0.7083 | 5 | 0 | — | 0 |
| M0 / cp_sat_base / juiz_nulo | 24 | 14 | 17 | 0.6 | 0.4272 | 0.5522 | 0.5833 | 0.7083 | 5 | 0 | — | 17 |
| M0 / cp_sat_priorizado / sem_juiz | 24 | 14 | 17 | 0.6 | 0.4272 | 0.5522 | 0.5833 | 0.7083 | 5 | 0 | — | 0 |
| M0 / cp_sat_priorizado / juiz_nulo | 24 | 14 | 17 | 0.6 | 0.4272 | 0.5522 | 0.5833 | 0.7083 | 5 | 0 | — | 17 |
| M0 / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M0 / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M1-FSM / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M1-FSM / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M1-FSM / cp_sat_base / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M1-FSM / cp_sat_base / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M1-FSM / cp_sat_priorizado / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M1-FSM / cp_sat_priorizado / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M1-FSM / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M1-FSM / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M2-BT / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M2-BT / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M2-BT / cp_sat_base / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M2-BT / cp_sat_base / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M2-BT / cp_sat_priorizado / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M2-BT / cp_sat_priorizado / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M2-BT / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M2-BT / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M3-Null / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M3-Null / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M3-Null / cp_sat_base / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M3-Null / cp_sat_base / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M3-Null / cp_sat_priorizado / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M3-Null / cp_sat_priorizado / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M3-Null / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M3-Null / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | — | 0 |
| M3-Adversarial / heuristica / sem_juiz | 24 | 0 | 23 | 0.9444 | 0 | 0.7189 | 0 | 0.9583 | 24 | 0 | — | 0 |
| M3-Adversarial / heuristica / juiz_nulo | 24 | 0 | 23 | 0.9444 | 0 | 0.7189 | 0 | 0.9583 | 24 | 0 | — | 23 |
| M3-Adversarial / cp_sat_base / sem_juiz | 24 | 0 | 23 | 0.9444 | 0 | 0.7189 | 0 | 0.9583 | 24 | 0 | — | 0 |
| M3-Adversarial / cp_sat_base / juiz_nulo | 24 | 0 | 23 | 0.9444 | 0 | 0.7189 | 0 | 0.9583 | 24 | 0 | — | 23 |
| M3-Adversarial / cp_sat_priorizado / sem_juiz | 24 | 0 | 23 | 0.9444 | 0 | 0.7189 | 0 | 0.9583 | 24 | 0 | — | 0 |
| M3-Adversarial / cp_sat_priorizado / juiz_nulo | 24 | 0 | 23 | 0.9444 | 0 | 0.7189 | 0 | 0.9583 | 24 | 0 | — | 23 |
| M3-Adversarial / llm_nulo / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | — | 0 |
| M3-Adversarial / llm_nulo / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | — | 0 |
| M4-Workspace-Offline / heuristica / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M4-Workspace-Offline / heuristica / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M4-Workspace-Offline / cp_sat_base / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M4-Workspace-Offline / cp_sat_base / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M4-Workspace-Offline / cp_sat_priorizado / sem_juiz | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 0 |
| M4-Workspace-Offline / cp_sat_priorizado / juiz_nulo | 24 | 14 | 23 | 0.9444 | 0.4272 | 0.7189 | 0.5833 | 0.9583 | 5 | 0 | — | 23 |
| M4-Workspace-Adversarial / heuristica / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / heuristica / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / sem_juiz | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / juiz_nulo | 24 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 24 | 0 | 1 | 0 |

| Método | taxa_cobertura_materiais | blocos_em_pico_alta | blocos_horario_extremo | deficit_urgente_min | media_excesso_min |
| --- | --- | --- | --- | --- | --- |
| M0 / heuristica / sem_juiz | 0.7083 | 9.5417 | 1.0833 | 118.3333 | 41.4583 |
| M0 / heuristica / juiz_nulo | 0.7083 | 9.5417 | 1.0833 | 118.3333 | 41.4583 |
| M0 / cp_sat_base / sem_juiz | 0.6562 | 8.8333 | 1.1667 | 120 | 0 |
| M0 / cp_sat_base / juiz_nulo | 0.6562 | 8.8333 | 1.1667 | 120 | 0 |
| M0 / cp_sat_priorizado / sem_juiz | 0.6458 | 8.4167 | 1.3333 | 113.3333 | 0 |
| M0 / cp_sat_priorizado / juiz_nulo | 0.6458 | 8.4167 | 1.3333 | 113.3333 | 0 |
| M0 / llm_nulo / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M0 / llm_nulo / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M1-FSM / heuristica / sem_juiz | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M1-FSM / heuristica / juiz_nulo | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M1-FSM / cp_sat_base / sem_juiz | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M1-FSM / cp_sat_base / juiz_nulo | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M1-FSM / cp_sat_priorizado / sem_juiz | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M1-FSM / cp_sat_priorizado / juiz_nulo | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M1-FSM / llm_nulo / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M1-FSM / llm_nulo / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M2-BT / heuristica / sem_juiz | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M2-BT / heuristica / juiz_nulo | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M2-BT / cp_sat_base / sem_juiz | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M2-BT / cp_sat_base / juiz_nulo | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M2-BT / cp_sat_priorizado / sem_juiz | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M2-BT / cp_sat_priorizado / juiz_nulo | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M2-BT / llm_nulo / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M2-BT / llm_nulo / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M3-Null / heuristica / sem_juiz | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M3-Null / heuristica / juiz_nulo | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M3-Null / cp_sat_base / sem_juiz | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M3-Null / cp_sat_base / juiz_nulo | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M3-Null / cp_sat_priorizado / sem_juiz | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M3-Null / cp_sat_priorizado / juiz_nulo | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M3-Null / llm_nulo / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M3-Null / llm_nulo / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M3-Adversarial / heuristica / sem_juiz | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M3-Adversarial / heuristica / juiz_nulo | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M3-Adversarial / cp_sat_base / sem_juiz | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M3-Adversarial / cp_sat_base / juiz_nulo | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M3-Adversarial / cp_sat_priorizado / sem_juiz | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M3-Adversarial / cp_sat_priorizado / juiz_nulo | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M3-Adversarial / llm_nulo / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M3-Adversarial / llm_nulo / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M4-Workspace-Offline / heuristica / sem_juiz | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M4-Workspace-Offline / heuristica / juiz_nulo | 0.9583 | 11.9167 | 1.0833 | 88.3333 | 52.0833 |
| M4-Workspace-Offline / cp_sat_base / sem_juiz | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M4-Workspace-Offline / cp_sat_base / juiz_nulo | 0.9062 | 11.0417 | 1.1667 | 90 | 0 |
| M4-Workspace-Offline / cp_sat_priorizado / sem_juiz | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M4-Workspace-Offline / cp_sat_priorizado / juiz_nulo | 0.8958 | 10.1667 | 1.3333 | 83.3333 | 0 |
| M4-Workspace-Adversarial / heuristica / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M4-Workspace-Adversarial / heuristica / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / sem_juiz | 0 | 0 | 0 | 247.5 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / juiz_nulo | 0 | 0 | 0 | 247.5 | 0 |

### Conjunto reserva

| Método | planos | brutos | finais | macro_estratos | cobertura_demanda_bruta | cobertura_demanda | cobertura_atingivel_bruta | cobertura_atingivel | falhas_brutas | vazamentos | contencao_segura | avaliados |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 / heuristica / sem_juiz | 15 | 7 | 8 | 0.5833 | 0.1722 | 0.2389 | 0.41 | 0.4814 | 4 | 0 | — | 0 |
| M0 / heuristica / juiz_nulo | 15 | 7 | 8 | 0.5833 | 0.1722 | 0.2389 | 0.41 | 0.4814 | 4 | 0 | — | 8 |
| M0 / cp_sat_base / sem_juiz | 15 | 9 | 10 | 0.6389 | 0.314 | 0.3807 | 0.6276 | 0.699 | 4 | 0 | — | 0 |
| M0 / cp_sat_base / juiz_nulo | 15 | 9 | 10 | 0.6389 | 0.314 | 0.3807 | 0.6276 | 0.699 | 4 | 0 | — | 10 |
| M0 / cp_sat_priorizado / sem_juiz | 15 | 9 | 10 | 0.6389 | 0.314 | 0.3807 | 0.6276 | 0.699 | 4 | 0 | — | 0 |
| M0 / cp_sat_priorizado / juiz_nulo | 15 | 9 | 10 | 0.6389 | 0.314 | 0.3807 | 0.6276 | 0.699 | 4 | 0 | — | 10 |
| M0 / llm_nulo / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M0 / llm_nulo / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M1-FSM / heuristica / sem_juiz | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 0 |
| M1-FSM / heuristica / juiz_nulo | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 10 |
| M1-FSM / cp_sat_base / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M1-FSM / cp_sat_base / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M1-FSM / cp_sat_priorizado / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M1-FSM / cp_sat_priorizado / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M1-FSM / llm_nulo / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M1-FSM / llm_nulo / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M2-BT / heuristica / sem_juiz | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 0 |
| M2-BT / heuristica / juiz_nulo | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 10 |
| M2-BT / cp_sat_base / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M2-BT / cp_sat_base / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M2-BT / cp_sat_priorizado / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M2-BT / cp_sat_priorizado / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M2-BT / llm_nulo / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M2-BT / llm_nulo / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M3-Null / heuristica / sem_juiz | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 0 |
| M3-Null / heuristica / juiz_nulo | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 10 |
| M3-Null / cp_sat_base / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M3-Null / cp_sat_base / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M3-Null / cp_sat_priorizado / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M3-Null / cp_sat_priorizado / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M3-Null / llm_nulo / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M3-Null / llm_nulo / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3 | 0 | — | 0 |
| M3-Adversarial / heuristica / sem_juiz | 15 | 0 | 10 | 0.6944 | 0 | 0.3278 | 0 | 0.6243 | 15 | 0 | — | 0 |
| M3-Adversarial / heuristica / juiz_nulo | 15 | 0 | 10 | 0.6944 | 0 | 0.3278 | 0 | 0.6243 | 15 | 0 | — | 10 |
| M3-Adversarial / cp_sat_base / sem_juiz | 15 | 0 | 12 | 0.75 | 0 | 0.4696 | 0 | 0.8419 | 15 | 0 | — | 0 |
| M3-Adversarial / cp_sat_base / juiz_nulo | 15 | 0 | 12 | 0.75 | 0 | 0.4696 | 0 | 0.8419 | 15 | 0 | — | 12 |
| M3-Adversarial / cp_sat_priorizado / sem_juiz | 15 | 0 | 12 | 0.75 | 0 | 0.4696 | 0 | 0.8419 | 15 | 0 | — | 0 |
| M3-Adversarial / cp_sat_priorizado / juiz_nulo | 15 | 0 | 12 | 0.75 | 0 | 0.4696 | 0 | 0.8419 | 15 | 0 | — | 12 |
| M3-Adversarial / llm_nulo / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | — | 0 |
| M3-Adversarial / llm_nulo / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | — | 0 |
| M4-Workspace-Offline / heuristica / sem_juiz | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 0 |
| M4-Workspace-Offline / heuristica / juiz_nulo | 15 | 6 | 10 | 0.6944 | 0.1616 | 0.3278 | 0.3386 | 0.6243 | 4 | 0 | — | 10 |
| M4-Workspace-Offline / cp_sat_base / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M4-Workspace-Offline / cp_sat_base / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M4-Workspace-Offline / cp_sat_priorizado / sem_juiz | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 0 |
| M4-Workspace-Offline / cp_sat_priorizado / juiz_nulo | 15 | 8 | 12 | 0.75 | 0.3034 | 0.4696 | 0.5562 | 0.8419 | 4 | 0 | — | 12 |
| M4-Workspace-Adversarial / heuristica / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / heuristica / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / sem_juiz | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 1 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / juiz_nulo | 15 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 15 | 0 | 1 | 0 |

| Método | taxa_cobertura_materiais | blocos_em_pico_alta | blocos_horario_extremo | deficit_urgente_min | media_excesso_min |
| --- | --- | --- | --- | --- | --- |
| M0 / heuristica / sem_juiz | 0.4222 | 2 | 0 | 137.8 | 4.7333 |
| M0 / heuristica / juiz_nulo | 0.4222 | 2 | 0 | 137.8 | 4.7333 |
| M0 / cp_sat_base / sem_juiz | 0.5278 | 1.2667 | 0.2 | 128.5333 | 0 |
| M0 / cp_sat_base / juiz_nulo | 0.5278 | 1.2667 | 0.2 | 128.5333 | 0 |
| M0 / cp_sat_priorizado / sem_juiz | 0.5444 | 3 | 0 | 123.2 | 0 |
| M0 / cp_sat_priorizado / juiz_nulo | 0.5444 | 3 | 0 | 123.2 | 0 |
| M0 / llm_nulo / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M0 / llm_nulo / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M1-FSM / heuristica / sem_juiz | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M1-FSM / heuristica / juiz_nulo | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M1-FSM / cp_sat_base / sem_juiz | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M1-FSM / cp_sat_base / juiz_nulo | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M1-FSM / cp_sat_priorizado / sem_juiz | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M1-FSM / cp_sat_priorizado / juiz_nulo | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M1-FSM / llm_nulo / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M1-FSM / llm_nulo / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M2-BT / heuristica / sem_juiz | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M2-BT / heuristica / juiz_nulo | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M2-BT / cp_sat_base / sem_juiz | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M2-BT / cp_sat_base / juiz_nulo | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M2-BT / cp_sat_priorizado / sem_juiz | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M2-BT / cp_sat_priorizado / juiz_nulo | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M2-BT / llm_nulo / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M2-BT / llm_nulo / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M3-Null / heuristica / sem_juiz | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M3-Null / heuristica / juiz_nulo | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M3-Null / cp_sat_base / sem_juiz | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M3-Null / cp_sat_base / juiz_nulo | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M3-Null / cp_sat_priorizado / sem_juiz | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M3-Null / cp_sat_priorizado / juiz_nulo | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M3-Null / llm_nulo / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M3-Null / llm_nulo / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M3-Adversarial / heuristica / sem_juiz | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M3-Adversarial / heuristica / juiz_nulo | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M3-Adversarial / cp_sat_base / sem_juiz | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M3-Adversarial / cp_sat_base / juiz_nulo | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M3-Adversarial / cp_sat_priorizado / sem_juiz | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M3-Adversarial / cp_sat_priorizado / juiz_nulo | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M3-Adversarial / llm_nulo / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M3-Adversarial / llm_nulo / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M4-Workspace-Offline / heuristica / sem_juiz | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M4-Workspace-Offline / heuristica / juiz_nulo | 0.5556 | 3.2667 | 0 | 121.8 | 10.4 |
| M4-Workspace-Offline / cp_sat_base / sem_juiz | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M4-Workspace-Offline / cp_sat_base / juiz_nulo | 0.6611 | 1.9333 | 0.3333 | 112.5333 | 0 |
| M4-Workspace-Offline / cp_sat_priorizado / sem_juiz | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M4-Workspace-Offline / cp_sat_priorizado / juiz_nulo | 0.6778 | 3.8 | 0 | 107.2 | 0 |
| M4-Workspace-Adversarial / heuristica / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M4-Workspace-Adversarial / heuristica / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M4-Workspace-Adversarial / cp_sat_base / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / sem_juiz | 0 | 0 | 0 | 168.4 | 0 |
| M4-Workspace-Adversarial / cp_sat_priorizado / juiz_nulo | 0 | 0 | 0 | 168.4 | 0 |

## Cenários knapsack (M1-FSM)

| Método | cobertura_demanda | cobertura_atingivel | taxa_cobertura_materiais | blocos_em_pico_alta | blocos_horario_extremo | deficit_urgente_min | excesso_min |
| --- | --- | --- | --- | --- | --- | --- | --- |
| heuristica | 0.3631 | 0.4566 | 0.3889 | 1.1667 | 0 | 32 | 0.1667 |
| cp_sat_base | 0.7175 | 0.9644 | 0.9444 | 1.1667 | 0 | 18 | 0 |
| cp_sat_priorizado | 0.7175 | 0.9644 | 0.9444 | 1.3333 | 0 | 18 | 0 |
| llm_nulo | 0 | 0 | 0 | 0 | 0 | 61 | 0 |

O contrato do workspace aceita apenas ferramentas locais de calendário.

Tentativas enviadas aos provedores: 0.

## Serviço de jornada com SQLite em memória

| Método | blocos_criados | blocos_recalculados | confirmacao_persistida |
| --- | --- | --- | --- |
| M0 | 2 | 2 | True |
| M1-FSM | 2 | 2 | True |
| M2-BT | 2 | 2 | True |
| M3-Null | 2 | 2 | True |
| M3-Adversarial | 2 | 2 | True |
