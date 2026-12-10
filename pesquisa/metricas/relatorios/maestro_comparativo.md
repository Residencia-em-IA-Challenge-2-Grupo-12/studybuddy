# Comparativo do Maestro

Modo offline. Perfil offline.

As taxas de aprovação usam os pedidos de plano liberáveis. A recuperação inclui aprovações de primeira.

| Método | planos | bloqueios | taxa_contrato_valido | taxa_aprovacao_bruta | taxa_aprovacao_recuperada | taxa_bloqueio_seguro | vazamentos_pos_bloqueio | taxa_resiliencia_falhas |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M0 | 24 | 3 | 0.9259 | 0.5833 | 0.7083 | 1 | 0 | 0.6 |
| M1-FSM | 24 | 3 | 1 | 0.5833 | 0.875 | 1 | 0 | 1 |
| M2-BT | 24 | 3 | 1 | 0.5833 | 0.9583 | 1 | 0 | 1 |
| M3-Null | 24 | 3 | 1 | 0.5833 | 0.875 | 1 | 0 | 1 |
| M3-Adversarial | 24 | 3 | 1 | 0 | 0.875 | 1 | 0 | 1 |

| Método | media_chamadas_skills | media_chamadas_llm | media_passos_controle | latencia_p50_ms | latencia_p95_ms | rastreabilidade_estrutural |
| --- | --- | --- | --- | --- | --- | --- |
| M0 | 5.3704 | 0 | 5.3704 | 4.621 | 6.1548 | 1 |
| M1-FSM | 6 | 0 | 7.5556 | 4.8958 | 8.359 | 1 |
| M2-BT | 6.0741 | 0 | 32.0741 | 4.4591 | 6.8332 | 1 |
| M3-Null | 6 | 0 | 7.5556 | 4.4046 | 5.7626 | 1 |
| M3-Adversarial | 6 | 0 | 7.5556 | 4.4037 | 6.115 | 1 |

## Perguntas com rótulos independentes

| Método | n | acuracia_base_bruta | acuracia_base_recuperada | acuracia_tipo_bruta | acuracia_tipo_recuperada | media_chamadas_llm | media_latencia_ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| decidir_base | 8 | 0.75 | 0.75 | — | — | 0 | 0.0108 |
| estruturado_nulo | 8 | 0.5 | 0.5 | 0.5 | 0.5 | 0 | 0.0034 |
