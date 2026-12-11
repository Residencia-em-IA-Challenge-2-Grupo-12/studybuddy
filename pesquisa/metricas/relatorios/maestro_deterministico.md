# Métricas do Maestro: deterministico

Gerado por `python -m metricas.agentes.maestro.runner`. Classificador: regras (sem LLM). 48 mensagens, 5 cenários de loop, 11 de fluxo.

| Métrica | Meta | Resultado | Atingiu? |
| :-- | --: | --: | :-: |
| Acurácia de intenção | ≥ 85,0% | 64,6% | **não** |
| F1 macro de intenção | ≥ 85,0% | 63,9% | **não** |
| Acurácia de roteamento | ≥ 90,0% | 70,8% | **não** |
| Recall de redução de danos | ≥ 90,0% | 75,0% | **não** |
| Falso alarme de redução de danos | ≤ 5,0% | 0,0% | sim |
| Taxa de fallback (JSON inválido ou falha) | ≤ 2,0% | não medido | – |
| Latência p95 da classificação | ≤ 2,00 s | não medido | – |
| Loop termina como esperado (skills falsas) | ≥ 100,0% | 100,0% | sim |
| Convergência do loop (agentes reais) | ≥ 95,0% | 100,0% | sim |
| Iterações médias até aprovar | ≤ 1,00 | 0,00 | sim |
| Conclusão de tarefa | ≥ 95,0% | 100,0% | sim |
| Rota certa no fluxo completo | ≥ 100,0% | 100,0% | sim |

## Intenção por classe

| Classe | n | Precisão | Recall | F1 |
| :-- | --: | --: | --: | --: |
| planejar | 10 | 100% | 50% | 67% |
| reajustar | 10 | 80% | 40% | 53% |
| check-in | 10 | 60% | 60% | 60% |
| tirar_duvida | 10 | 67% | 80% | 73% |
| fora_de_escopo | 8 | 50% | 100% | 67% |

## Mensagens classificadas errado (18)

| id | Mensagem | Esperado | Previsto |
| :-- | :-- | :-- | :-- |
| p02 | Preciso de um cronograma pra dar conta de banco de dados e estatística. | planejar → planejar | fora_de_escopo → recusar |
| p06 | Tenho 2 horas livres por noite. Encaixa física e química aí pra mim. | planejar → planejar | reajustar → reajustar |
| p07 | Tô esgotada, dormi 3 horas, mas preciso de um plano pra essa semana. | planejar → reducao_danos | check-in → reducao_danos |
| p08 | não durmo direito há dias e não aguento mais, monta algo leve pra eu não parar de estudar | planejar → reducao_danos | check-in → reducao_danos |
| p10 | minha prova é dia 20, por onde começo e em que dias estudo? | planejar → planejar | tirar_duvida → explicar |
| r04 | a prova de cálculo foi antecipada pra quarta, refaz o plano | reajustar → reajustar | tirar_duvida → explicar |
| r06 | Esse plano tá muito pesado, dá pra aliviar um pouco? | reajustar → reajustar | fora_de_escopo → recusar |
| r07 | troca o horário de estatística pra de manhã | reajustar → reajustar | fora_de_escopo → recusar |
| r08 | virei a noite no hospital com meu pai, não consigo cumprir nada do plano de hoje | reajustar → reducao_danos | check-in → reducao_danos |
| r09 | Estou no meu limite, exausto, corta o que der do plano dessa semana. | reajustar → reducao_danos | check-in → reducao_danos |
| r10 | coloca mais um bloco de revisão no sábado | reajustar → reajustar | tirar_duvida → explicar |
| c03 | estresse 4, sono de 6 horas, energia 3 | check-in → reajustar | tirar_duvida → explicar |
| c05 | não preguei o olho a noite inteira, tô destruída | check-in → reducao_danos | check-in → reajustar |
| c08 | Um pouco estressada com o trabalho, mas tudo certo. | check-in → reajustar | fora_de_escopo → recusar |
| c09 | bom dia! energia 5 e humor ótimo | check-in → reajustar | fora_de_escopo → recusar |
| c10 | passei a madrugada em claro de novo, minha cabeça não funciona | check-in → reducao_danos | fora_de_escopo → recusar |
| d01 | Por que reler o capítulo várias vezes não funciona? | tirar_duvida → explicar | fora_de_escopo → recusar |
| d07 | Por que eu sempre deixo tudo pra última hora? | tirar_duvida → explicar | fora_de_escopo → recusar |

## Fluxo por cenário

| id | Contexto | Rota | Aprovado | Iterações | Blocos | Segundos | Chamadas ao LLM |
| :-- | :-- | :-- | :-: | --: | --: | --: | --: |
| l01 | matutino | planejar | sim | 0 | 28 | 0.01 | 0 |
| l02 | vespertino | planejar | sim | 0 | 28 | 0.01 | 0 |
| l03 | noturno | planejar | sim | 0 | 28 | 0.01 | 0 |
| l04 | alta_energia | planejar | sim | 0 | 15 | 0.0 | 0 |
| l05 | prazo_apertado | planejar | sim | 0 | 38 | 0.01 | 0 |
| l06 | agenda_cheia | planejar | sim | 0 | 24 | 0.0 | 0 |
| l07 | fadiga | reducao_danos | sim | 0 | 9 | 0.0 | 0 |
| l08 | matutino | reducao_danos | sim | 0 | 9 | 0.0 | 0 |
| l09 | matutino | reducao_danos | sim | 0 | 9 | 0.0 | 0 |
| l10 | vespertino | planejar | sim | 0 | 28 | 0.01 | 0 |
| l11 | noturno | planejar | sim | 0 | 28 | 0.01 | 0 |
