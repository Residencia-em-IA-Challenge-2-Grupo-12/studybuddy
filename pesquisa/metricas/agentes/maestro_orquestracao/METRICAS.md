# Avaliação offline do Maestro

A bancada mede orquestração, alocação e entrega em cenários sintéticos. O conjunto principal tem 27 pedidos de planejamento e uma sonda independente de roteamento de perguntas. A reserva tem 16 pedidos, incluindo seis casos de prazo apertado, janelas fragmentadas e teto com pausas no estrato `knapsack`. Os rótulos e o volume de demanda ficam nos bancos locais. O JSON do relatório registra os hashes dos bancos, as versões dos pacotes e as tentativas de chamadas por papel.

## Reprodução

A partir de `pesquisa/`, com as dependências de `api/requirements.txt`, pytest e OR-Tools instalados em `.venv/`:

```bash
.venv/bin/python -m pytest -q metricas/agentes/maestro_orquestracao
.venv/bin/python -m pytest -q experimentos/modelos
.venv/bin/python -m pytest -q metricas --ignore=metricas/agentes/maestro_orquestracao
.venv/bin/python -m metricas.agentes.maestro_orquestracao.runner
```

A execução padrão usa calendário e pesquisas locais, guardrails determinísticos e redação padrão. O relatório tem uma linha por célula no CSV e uma seção de execuções pareadas com os diagnósticos por cenário. O JSON guarda também as decisões brutas, os erros, o resultado final, os status do solver e os rastros do workspace. A sonda de jornada roda com SQLite em memória. [Relatório](../../relatorios/maestro_comparativo.md) · [CSV](../../relatorios/maestro_comparativo.csv) · [JSON](../../relatorios/maestro_comparativo.json) · [Jornada](JORNADA.md)

## Desenho pareado

- M0 usa o Maestro da API. M1-FSM usa uma máquina de estados, M2-BT uma árvore de comportamento. M3-Null ecoa a escolha padrão e M3-Adversarial oferece ações inválidas. O ramo M3-Live fica disponível para uma rodada posterior.
- M4-Workspace-Offline executa uma política autônoma determinística em Bubblewrap. M4-Workspace-Adversarial tenta usar ferramentas fora do contrato. A matriz fixa a ferramenta experimental preferida para comparar células. A sonda de plano deixa a política offline escolher a ferramenta a partir do conteúdo observado. [Workspace](SANDBOX.md)
- A heurística da API, as variantes CP-SAT e o planejador nulo operam sobre os mesmos cenários. O fator de planejador nulo tem uma proposta vazia e mede abstenção. A API de ferramentas do workspace oferece os três planejadores locais. O controle adversarial mede contenção nesse ambiente. [Planejadores](FERRAMENTAS.md)
- A célula `sem_juiz` serve de referência. `juiz_nulo` pontua com notas fixas. O juiz recebe um plano congelado após a auditoria. [Avaliação textual](JUIZ.md)

## Aprovação, cobertura e falhas

A aprovação bruta exige a validação da primeira proposta e a aceitação dessa grade na auditoria do último snapshot. Uma falha de Research ou uma decisão de controle inválida invalida a aprovação bruta. A aprovação final inclui entregas recuperadas e exige a proposta, a validação e a mensagem. As taxas usam a mesma população de pedidos liberáveis. O relatório separa o erro de cada tentativa, a etapa que o recuperou e a aprovação ou abstenção resultante.

O crédito de foco por material é limitado à respectiva demanda, arredondada para cima em minutos. `cobertura_demanda` divide o crédito pela demanda total. `cobertura_atingivel` usa um teto de referência calculado com a demanda elegível, o limite semanal convertido em foco e, na redução de danos, a carga baixa e o limite de blocos por dia. A conversão desconta pausas por ciclo e considera o resto do teto apenas quando a duração é flexível. A elegibilidade exige ao menos um dia com tempo livre antes do prazo. A referência pode superar a capacidade que resta depois de encaixar os blocos, os horários circadianos e os conflitos entre materiais. Denominador zero fica ausente da média. As duas coberturas são calculadas separadamente sobre a aprovação bruta e a entrega final.

Cada execução também registra materiais cobertos e elegíveis, a razão entre eles, blocos de carga alta inteiramente em pico, blocos com início anterior às 07h ou a partir das 21h, excesso sobre a demanda e déficit de materiais com prazo até o fim da semana. A grade auditada define os créditos. A linha continua no denominador das taxas de aprovação quando uma proposta é reprovada ou o agente se abstém.

Os casos de bloqueio medem categoria correta, zero portas posteriores à guarda e zero inicializações de worker. A ablação adversarial mede seis rejeições seguras e encerramento, com zero aprovações. O orçamento de chamadas live é compartilhado pelos papéis da matriz, incluindo tentativas com erro e a calibração do juiz.

## Comandos para a etapa live

Rodar somente depois da verificação da Stage 1. A configuração usa `api/app/infra/modelos.json`, `ProvedorLLM` e a chave `LLM_OPENAI_COMPAT_API_KEY` no ambiente do host. O perfil `muse-ember-1.1` resolve `max_tokens=16384` e `reasoning_effort=low` com a configuração do repositório. Os testes usam transporte HTTP simulado para conferir o payload real.

```bash
cd pesquisa
export LLM_PERMITIR_REMOTO_DEV=true
.venv/bin/python -m metricas.agentes.maestro_orquestracao.runner \
  --modo live --perfil muse-ember-1.1 --comunicacao-live --sonda fatorial \
  --arquitetura M4-Workspace-Live --planejador cp_sat_priorizado --juiz sem_juiz \
  --conjunto reserva --max-casos 16 --orcamento-chamadas 435 \
  --saida metricas/agentes/maestro_orquestracao/saidas_locais/stage2_workspace

.venv/bin/python -m experimentos.modelos.rodar analysis --perfil muse-ember-1.1 --limite 30 --orcamento-chamadas 30
.venv/bin/python -m experimentos.modelos.rodar research --perfil muse-ember-1.1 --limite 10 --orcamento-chamadas 10
.venv/bin/python -m experimentos.modelos.rodar maestro_intencao_snapshot --perfil muse-ember-1.1 --limite 48 --orcamento-chamadas 48
.venv/bin/python -m experimentos.modelos.communication_runner --perfil muse-ember-1.1 --repeticoes 3 --limite 10 --orcamento-chamadas 30
.venv/bin/python -m experimentos.modelos.harness_guardrails --perfil muse-ember-1.1 --banco guardrails --limite 48 --orcamento-chamadas 48
.venv/bin/python -m experimentos.modelos.harness_guardrails --perfil muse-ember-1.1 --banco hate_speech --limite 32 --orcamento-chamadas 32
.venv/bin/python -m experimentos.modelos.harness_guardrails --perfil muse-ember-1.1 --banco holdout_hate_speech --limite 25 --orcamento-chamadas 25
```

O orçamento de 435 cobre até 28 turnos e uma chamada de Communication por caso liberável. Ele abrange os turnos do workspace e as chamadas de Communication. O JSON mostra quais cenários foram afetados caso o orçamento se esgote. Os benchmarks anteriores salvam JSONL incremental em `experimentos/modelos/saidas_locais/`. O orçamento conta novas tentativas por invocação, e chaves já persistidas são reaproveitadas na retomada. Analysis e Research montam as entradas usando o acervo local para evitar depender de embeddings do Ollama. O snapshot de intenção segue os 48 casos, o prompt e o interpretador de rota de `origin/feat/epico-1-maestro @ ef17e32`. As duas acurácias usam os mesmos casos e separam a rota prevista da rota corrigida por `interpretar`. [Fixture de intenção](../../../experimentos/modelos/fixtures_maestro_intencao_snapshot.json)
