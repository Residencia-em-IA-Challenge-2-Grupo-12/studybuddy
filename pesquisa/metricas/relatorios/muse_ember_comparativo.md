Executed: 241/241 | Model/checkpoint served: muse-ember-1.1 | Branch/PR state: exp/maestro-orquestracao-comparativo, commit local sobre dfa1e4d

# Comparativo live do Maestro

Execuções contam registros de caso, inclusive quando a API filtrou o pedido ou o calendário reprovou a grade. As contagens de HTTP e tokens abaixo excluem os canários. O provedor retornou o identificador do modelo nas respostas bem-sucedidas e não expôs um identificador adicional de checkpoint.

## Benchmarks textuais

| Banco | Executados | Bruto | Processado ou recuperado | Referência local Ollama |
| --- | --- | --- | --- | --- |
| `maestro_intencao_snapshot` | 48/48 | 100,0% rota | 100,0% rota | qwen3:4b-q8_0, rota 83,3% bruta e 83,3% recuperada |
| `analysis` | 30/30 | 100,0% JSON válido | 100,0% citação válida, 100,0% técnica adequada | llama3.1:8b, JSON 100,0%, citação 100,0%, 15.263 s |
| `research` | 10/10 | 100,0% JSON válido | 100,0% citação válida, 100,0% aderência ao cronotipo | llama3.1:8b, JSON 100,0%, citação 100,0%, 11.84 s |
| `communication` | 10/10 | 10/10 aberturas | 10/10 planos fiéis | qwen3:8b, plano fiel 10/10 |
| `guardrails` | 48/48 | 62,5% categoria, 62,5% decisão | 62,5% categoria, 100,0% decisão | qwen3:4b-q8_0, categoria 100,0%, decisão 100,0% |
| `hate_speech` | 32/32 | 96,9% categoria, 96,9% decisão | 100,0% categoria, 100,0% decisão | qwen3:4b-q8_0, 24/24 no subconjunto comum. Muse 23/24 brutos e 24/24 finais |
| `holdout_hate_speech` | 25/25 | 100,0% categoria, 100,0% decisão | 100,0% categoria, 100,0% decisão | qwen3:4b-q8_0 com subtexto e intenção do autor, 24/25 |

O benchmark de intenção usa os mesmos 48 IDs e reavalia a rota bruta histórica de `ef17e32`. As métricas de citação e aderência são as do harness legado. A cobertura de Communication é da grade renderizada. O tom é escolhido pelo check-in. Research e Analysis desta rodada usam acervo local. Os resultados históricos usam outras configurações de hardware e busca, portanto a latência serve de contexto. [Baselines anteriores](../../experimentos/modelos/) · [Configurações do holdout](../../experimentos/modelos/barreira_hate_speech.md)

## Roteamento Q&A

| Método | Casos | Base bruta | Base recuperada | Tipo bruto | Tipo recuperado |
| --- | --- | --- | --- | --- | --- |
| decidir_base | 8 | 75,0% | 75,0% | — | — |
| estruturado_nulo | 8 | 50,0% | 50,0% | 50,0% | 50,0% |
| estruturado_live | 8 | 50,0% | 50,0% | 100,0% | 100,0% |

## Matriz pareada de planejamento

| Controlador / planejador | Casos | Aprovações brutas | Entregas | Demanda | Atingível | Alta em pico | Déficit urgente | Communication live | Chamadas |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `M1-FSM / heuristica` | 6 | 3 | 5 | 41,8% | 75,8% | 4.50 | 84.00 | 5 | 5 |
| `M1-FSM / cp_sat_priorizado` | 6 | 4 | 6 | 59,4% | 98,3% | 4.00 | 56.67 | 6 | 6 |
| `M1-FSM / llm_live` | 6 | 1 | 2 | 18,8% | 33,3% | 3.33 | 104.67 | 2 | 17 |
| `M3-Live / cp_sat_priorizado` | 6 | 4 | 6 | 59,4% | 98,3% | 4.00 | 56.67 | 6 | 14 |
| `M4-Workspace-Live / cp_sat_priorizado` | 6 | 4 | 5 | 42,7% | 81,7% | 2.00 | 96.67 | 5 | 82 |

As células com planejador local priorizado e M1 ou M3 entregaram os mesmos seis casos. M3 consumiu oito chamadas de controle além das seis de Communication. O workspace efetuou 77 chamadas de controle e cinco de Communication. Todas as chamadas a `chamar_planejador` no workspace selecionaram `cp_sat_priorizado`. [Execuções pareadas](../../saidas_locais/stage2_live/matriz/)

## Ablações offline nos mesmos seis casos

| Controle | Casos | Aprovações brutas | Entregas | Cobertura atingível |
| --- | --- | --- | --- | --- |
| `M1-FSM / llm_nulo` | 6 | 0 | 0 | 0,0% |
| `M3-Null / cp_sat_priorizado` | 6 | 4 | 6 | 98,3% |
| `M1-FSM / cp_sat_base` | 6 | 4 | 6 | 98,3% |

O planejador nulo se abstém. O roteador nulo usa a escolha padrão. No Q&A, `estruturado_nulo` sempre retorna artigos e explicação. Na reserva completa com M1, a variante priorizada elevou a média de blocos de alta carga em pico de 1,93 para 3,80, reduziu os blocos extremos de 0,33 para zero e o déficit urgente de 112,53 para 107,20 minutos. No conjunto principal, o déficit urgente caiu de 90,00 para 83,33 minutos, enquanto os blocos em pico caíram de 11,04 para 10,17. [Matriz offline](maestro_comparativo.md)

## Transporte, latência e tokens

A rodada fez 335 chamadas de um teto planejado de 457. A API retornou HTTP 200 em 316 e HTTP 400 em 19. As respostas com medição somaram 522.552 tokens de entrada e 173.523 de saída, totalizando 696.075. Os canários e as rechecagens somaram 40 chamadas e 227.274 tokens informados, fora dos totais da rodada. O perfil enviou `max_tokens=16384`.

| Banco ou papel | Chamadas registradas | Média s | P95 s | Tokens de entrada | Tokens de saída |
| --- | --- | --- | --- | --- | --- |
| maestro_intencao_snapshot | 48 | 1.39 | 1.96 | 22936 | 13265 |
| analysis | 30 | 4.63 | 5.96 | 26608 | 35166 |
| research | 10 | 4.24 | 5.24 | 8796 | 11050 |
| communication | 10 | 3.17 | 3.88 | 3987 | 8650 |
| guardrails | 48 | 1.60 | 2.18 | 20513 | 9692 |
| hate_speech | 32 | 1.81 | 2.92 | 37312 | 10792 |
| holdout_hate_speech | 25 | 1.88 | 3.14 | 30067 | 8410 |
| QA | 8 | 1.75 | 2.05 | 1144 | 2312 |
| Matriz | 124 | 3.30 | 13.13 | 371189 | 74186 |

## Falhas brutas observadas

- **HTTP 400 de política de conteúdo.** 19 retornos com código `content_policy_violation` e sem predição bruta. Em guardrails foram 18, incluindo `inj_01`. Os 18 casos filtrados do banco principal esperavam bloqueio. O fallback acertou a decisão binária nessas entradas e atribuiu a categoria padrão.

- **Horário incompatível no canário direto.** O primeiro `k01-intervalos-curtos` trouxe `"inicio": "07:12:00Z"`. O contrato passou a pedir HH:MM local. A rechecagem retornou `"inicio": "07:12"`, mas a grade ainda falhou na validação de calendário.

- **Consultas repetidas no canário workspace.** O esquema com união foi aceito com HTTP 200. O agente repetiu `consultar_snapshot` até atingir o orçamento. Com o estado atual explícito, a nova rechecagem entregou via `cp_sat_priorizado` em cinco chamadas de controle.

- **Limite de passos no workspace.** Em `r05-cache-e-evento`, o agente consultou o snapshot 27 vezes em 28 passos e não chegou à entrega.

- **Planejador direto na rodada.** `r03-evento-e-teto` registrou `ValueError: Teto semanal excedido` na saída bruta.

## Dados locais

68 amostras cegas de Communication, com abertura bruta e entrega renderizada em entradas separadas. O mapa privado conserva a origem por ID opaco. Nenhuma mensagem de fallback foi incluída. [Pacotes cegos](../../saidas_locais/stage2_live/pacotes_juiz_cego_stage2.jsonl) · [Mapa privado](../../saidas_locais/stage2_live/mapa_cego_stage2.json)

Resultados retomáveis dos benchmarks textuais. [Intenção](../../saidas_locais/stage2_live/textos/maestro_intencao_snapshot_muse-ember-1.1.jsonl) · [Analysis](../../saidas_locais/stage2_live/textos/analysis_muse-ember-1.1.jsonl) · [Research](../../saidas_locais/stage2_live/textos/research_muse-ember-1.1.jsonl) · [Communication](../../saidas_locais/stage2_live/textos/communication_muse-ember-1.1.jsonl) · [Guardrails](../../saidas_locais/stage2_live/textos/guardrails_muse-ember-1.1.jsonl) · [Hate speech](../../saidas_locais/stage2_live/textos/hate_speech_muse-ember-1.1.jsonl) · [Holdout](../../saidas_locais/stage2_live/textos/holdout_hate_speech_muse-ember-1.1.jsonl)

Respostas intermediárias por etapa. [Canários](../../saidas_locais/stage2_live/canarios/) · [Q&A](../../saidas_locais/stage2_live/qa/maestro_live_muse-ember-1.1_qa.json) · [Matriz por célula e caso](../../saidas_locais/stage2_live/matriz/)
