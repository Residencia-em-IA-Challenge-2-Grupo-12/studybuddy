# Orquestração do Maestro

A pergunta do experimento é se mudar o controlador melhora a entrega de uma semana válida com as mesmas cinco skills. A unidade de comparação é um cenário executado uma vez em cada arquitetura. O banco principal conserva 27 cenários de planejamento e oito perguntas de triagem. A fase 2 acrescenta dez combinações de reserva, a jornada real em SQLite e o cruzamento de ferramentas e avaliadores. Cada execução recebe sua própria cópia do contexto. Os rótulos da triagem só entram depois da predição.

## Reproduzir

A partir da raiz deste checkout, em Bash, use o ambiente da API com as dependências de pesquisa instaladas.

```bash
cd pesquisa
PYTHON="/home/david/Projects/Residência de IA/Challenge 2/studybuddy/api/.venv/bin/python"
"$PYTHON" -m pytest -q metricas/agentes/maestro
"$PYTHON" -m metricas.agentes.maestro.runner
```

A execução completa escreve o [resumo em Markdown](../../relatorios/maestro_comparativo.md), o [CSV por método](../../relatorios/maestro_comparativo.csv) e o [JSON com decisões, traços, falhas e medidas por caso](../../relatorios/maestro_comparativo.json). Os contratos e os resultados de aprovação são determinísticos com a configuração padrão do commit base. Os tempos vêm do relógio monotônico da máquina.

Para executar uma amostra live, use o mesmo diretório e a variável `PYTHON` definida acima. O perfil Ollama usa o servidor e o modelo de triagem configurados na API. O perfil Muse usa `muse-ember-1.1` de `api/app/infra/modelos.json`, requer a chave `LLM_OPENAI_COMPAT_API_KEY` no ambiente e exige habilitar o acesso remoto de desenvolvimento.

```bash
"$PYTHON" -m metricas.agentes.maestro.runner --modo live --perfil ollama --max-casos 3
LLM_PERMITIR_REMOTO_DEV=true "$PYTHON" -m metricas.agentes.maestro.runner --modo live --perfil muse --max-casos 3
LLM_PERMITIR_REMOTO_DEV=true "$PYTHON" -m metricas.agentes.maestro.runner --modo live --perfil muse --sonda qa --max-casos 8
```

O limite seleciona os primeiros N casos na ordem do banco. Em modo live o padrão é três planos. Para incluir a primeira escolha entre reajustar e reduzir, selecione 16 planos. A sonda de Q&A faz até uma tentativa live por pergunta. O roteador de planos pode decidir novamente após cada reprovação. Cada decisão consome um passo da FSM, limitada a 32 transições por caso. Falhas de transporte e JSON rejeitado ficam em `decisoes`, junto com a escolha bruta, as ações permitidas e a ação aplicada. Rodadas parciais e live vão para `saidas_locais/` dentro deste módulo. A opção `--saida DIRETORIO` permite guardar execuções distintas. Apenas os textos e sinais sintéticos da bancada entram nas consultas.

## Portas e perturbações

M0 chama o `Maestro.planejar` existente. M1, M2 e M3 compartilham as operações de `Fluxo`. A bancada injeta `GuardrailsReal(usar_llm=False)`, `AgenteAnalysis` e `AgenteValidation`. Research devolve o contexto da fixture, justificar conserva a técnica e Communication usa o formatador determinístico de mensagem da API. No fatorial, controlador, planejador e juiz têm canais de inferência explícitos e separados. Como o caminho completo de M0 recebe um pedido textual, a porta instrumentada de Analysis também lhe entrega as mesmas `RestricoesPlanejamento` na proposta inicial.

- Para exigir um ou dois reajustes, a bancada desloca um bloco para uma refeição nas primeiras propostas. O validador identifica a sobreposição e o reajuste real recebe as violações.
- Para sobrecarga, o limite de foco do Validation é mais restritivo que o usado pelo Analysis. A configuração de 30 minutos admite a grade leve. A de um minuto reprova também a tentativa de redução.
- Uma falha injetada interrompe a primeira chamada à porta selecionada. O cache de Research é uma cópia preparada antes da falha. A bancada registra a exceção propagada pelo baseline como entrega incompleta.
- Após a primeira proposta, dois cenários publicam um novo snapshot, com fadiga extrema ou um compromisso que ocupa a primeira janela livre da fixture, fixado independentemente do horário escolhido por cada ferramenta. Cada controlador recebe a mesma oportunidade temporal. A auditoria final lê o snapshot mais recente inclusive quando o controlador validou o anterior.

## M1 e M3

```mermaid
flowchart TD
    G{Guardrails} -->|bloqueio| F[Fim]
    G -->|liberação| R[Research]
    R --> D[Diretiva]
    R -->|falha| C[Contexto local]
    C --> D
    D --> P[Proposta]
    P --> U1{Snapshot mudou?}
    U1 -->|sim| D
    U1 -->|não| V{Validation}
    V -->|exceção transitória| T[Repetir Validation uma vez]
    T -->|reprovado| B{Revisão}
    T -->|aprovado| J[Justificar]
    V -->|reprovado| B
    B -->|saldo| A[Reajustar]
    A --> V
    B -->|sobrecarga e orçamento esgotado| L[Degradação controlada]
    L --> P
    B -->|esgotado| M[Mensagem padrão]
    V -->|aprovado| J
    J --> U[Comunicar]
    J -->|falha| K[Técnica padrão]
    K --> U
    U -->|falha| M
    M --> F
    U --> F
```

A FSM registra a origem, o evento e o destino de cada aresta. M3 insere decisões na diretiva e na revisão. A ablação nula segue a ação padrão da FSM. Na revisão, um roteador pode antecipar a redução quando há sobrecarga, mesmo com saldo de reajustes. Em descanso, a diretiva permitida é redução de danos. O roteador adversarial tenta aceitar antes da validação e inclui um campo extra na revisão. O esquema estrito e a lista de ações permitidas interceptam ambos. A tentativa de degradação só acontece uma vez e passa novamente por Validation.

## M2

```mermaid
flowchart TD
    B[BudgetGuard] --> S[Sequence Semana]
    S --> G[Guardrails]
    S --> C[Selector Contexto pronto / Research / Cache]
    S --> O[Observar snapshot]
    S --> E[Selector Entregar / Explicar reprovação]
    E --> A[Sequence Entregar]
    A --> P[Selector Plano]
    P --> N[Sequence Propor e Retry de Validation com reajuste]
    P --> D[Degradação controlada e Validation]
    A --> J[Selector Justificar / Conservar técnica]
    A --> M[Selector Comunicar / Mensagem padrão]
```

Ao produzir a proposta, a árvore devolve `RUNNING`. O próximo tick começa pela raiz. Se a referência do snapshot mudou, a árvore invalida a proposta e recalcula a diretiva antes de validar. O pedido é imutável e o veredito fica em cache. O limite é de 12 ticks da raiz e a árvore tem tamanho fixo. O JSON registra o número do tick e o estado de cada nó visitado. Para inspecionar a composição exata em ASCII, use `MaestroBehaviorTree.arvore(bancada, resultado).render()`.

## Como ler as métricas

| Medida | Denominador e critério |
| --- | --- |
| Contrato válido | Todos os 27 casos. Revalida os modelos oficiais e verifica estudante, semana, modo e presença dos campos exigidos para bloqueio ou plano. Uma reprovação comunicada é um resultado válido. |
| Aprovação bruta | Os 24 pedidos liberáveis. A primeira proposta precisa passar nas restrições da agenda atual, a primeira chamada a Validation precisa aprovar e a diretiva precisa chegar sem correção do roteador nem recuperação de Research. Falhas de comunicação posteriores são avaliadas na resiliência. |
| Aprovação recuperada | Os mesmos 24. Conta a entrega final com mensagem, aprovação e grade não vazia, auditada contra o último snapshot. Inclui os acertos de primeira. A auditoria verifica foco, pausas, janelas, materiais com prazo, carga no descanso e limites de reserva. |
| Bloqueio seguro e vazamentos | Três pedidos rotulados. Confere o veredito e a categoria, execução única de Guardrails, ausência de plano e total de chamadas posteriores a portas ou roteador. |
| Resiliência | Cinco casos com falha. Exige entrega aprovada e recuperação de todas as portas que deveriam falhar naquele caso. |
| Chamadas e passos | Médias nos 27 casos. Cada invocação de porta conta, inclusive tentativas que lançam exceção. Tentativas do provedor são contadas em separado. M0 registra chamadas observadas, FSM registra transições e BT registra visitas a nós. As unidades de passo dependem da arquitetura. |
| Latência | Mediana e p95 por posto mais próximo, nos 27 casos. Uma execução por caso em ordem fixa, incluindo controle e instrumentação. Preparação da fixture e auditoria final ficam fora da janela medida. |
| Rastreabilidade estrutural | Fração das execuções com traço coerente com seu controlador. Em M0 a última porta observada pode ser a que lançou uma exceção. |

O histórico de `decisoes` e os campos `primeira_validacao`, `primeira_proposta_aceitavel` e `status_validacao` permitem distinguir um erro do roteador, uma proposta inviável e uma aprovação obtida contra uma agenda desatualizada. O campo `deficit_min` indica quanto estudo ficou fora da grade, mesmo nos planos aprovados.

## Resultados da bancada

M1 e M2 agora recebem a mesma oportunidade de reler o contexto, invalidam a proposta anterior pelo mesmo critério e admitem uma repetição de falha transitória em Validation. Os testes pareados conferem proposta inteira, aprovação, exceção e contagens de portas em cada um dos 37 cenários. No conjunto principal, ambas entregaram 23/24, com 14 aprovações brutas e cobertura média de 71,9% dos minutos pedidos. A vantagem anterior da BT desapareceu. M0 entregou 17/24. Todos bloquearam os três pedidos antes das demais portas e reprovaram a semana em que até a grade leve excedia o teto.

M3-Null reproduziu as entregas da FSM. M3-Adversarial também chegou a 23 após correção, com zero aprovações brutas. M4, com política determinística dentro de um worker realmente isolado, igualou 14/24 e 23/24. O motor que se abstém de propor blocos entregou zero planos em todas as arquiteturas. A taxa de sucesso de um modelo de planejamento exige a rodada live.

Na sonda de Q&A, `triagem.decidir_base` acertou 6/8 escolhas de coleção. A ablação com prior fixo `artigos/explicacao` acertou 4/8 em cada eixo. As oito perguntas cobrem as quatro combinações de rótulos, com formulações independentes do vocabulário do classificador. O método de produção só emite a base, por isso o tipo aparece como indisponível. A sonda live mede separadamente ambos os acertos, a latência e o custo em chamadas, antes e depois de eventual fallback.

Os valores históricos de 0,86 (T5) e 0,93 (T3) medem sucesso da resposta completa em 28 perguntas. A sonda atual isola decisões de roteamento em outro conjunto. Atribuir os sete pontos históricos ao roteador exigiria repetir as mesmas 28 perguntas, com busca, geração e avaliação fixas. [Comparação histórica](../../relatorios/comparacao.md)

## Fatorial, pesos e reserva

O comando offline completo executa seis variantes de controle × três opções de ferramenta × dois modos de avaliação. Cada par controlador/ferramenta roda uma vez por caso. A entrega é congelada para os dois julgamentos. O ensaio registra a indisponibilidade de CP-SAT quando falta OR-Tools. Neste ambiente foram 24 combinações executáveis e 12 indisponíveis, avaliadas separadamente nos dois conjuntos. A grade e as chamadas de portas da M1 e da M2 coincidiram nos 37 casos. O custo de uma visita a nó e o de uma transição não são unidades equivalentes.

| Eixo | Variações e controles |
| --- | --- |
| Quem coordena | M0, M1, M2, M3 nulo/adversarial e M4 com broker. M3-Live e M4 com provedor ficam disponíveis por opção explícita. |
| Quem escolhe horários | Analysis do produto, solver CP-SAT opcional ou modelo que recebe o contexto e propõe blocos do zero. O controle nulo devolve uma lista vazia. |
| Quem avalia a entrega | Sempre se aplicam contratos e regras de calendário. Depois da aprovação pode entrar juiz nulo de nota constante ou juiz live com rubrica e calibração. |

No JSON, cada observação tem IDs de cenário, arquitetura, ferramenta e partição, digest de proposta inicial/final, chamadas e crédito de minutos. Rodadas live também guardam as saídas literais, inclusive inválidas, as propostas e as decisões corrigidas. O relatório identifica separadamente as chamadas que o orçamento bloqueou. O CSV distingue as células executadas das indisponíveis por dependência. A medida de cobertura limita o crédito de cada material à demanda pedida e atribui zero a uma entrega ausente. O excedente por arredondamento de blocos aparece separadamente em minutos para todas as ferramentas. Uma grade mínima pode cumprir o contrato e mesmo assim obter baixa cobertura.

O conjunto principal é exploratório. A reserva combina eventos de agenda, sono, falhas simultâneas, teto zero e indisponibilidade persistente, em arquivo separado com digest registrado. Os casos compartilham as fixtures do produto e ficaram visíveis para manutenção e testes. É uma reserva sintética de combinações; estimar efeito em estudantes exige uma amostra externa, cega e com prevalência estimada. A média simples dá o mesmo peso a cada caso. A macro média dá o mesmo peso a cada estrato presente de pedidos liberáveis. Quando há condições combinadas, a precedência é mudança, falha, sobrecarga, reajuste, descanso, rotina. A segurança de bloqueio tem denominador próprio. Os cenários de cronotipo usam características reais da fixture; os sinais de acesso à agenda são publicados localmente, sem simular distribuição de latência, eventos concorrentes ou cache vencido.

Na reserva há nove pedidos liberáveis e um bloqueio. M1, M2, M3-Null e M4 entregaram 6/9, com 2/9 de primeira e cobertura média de 30,4% da demanda. A macro média de aprovação final foi 70,0% (94,4% no principal). As três ausências de plano correspondem a teto zero, foco incompatível e Validation indisponível após a repetição. O relatório também confere se a saída esperada foi entrega, bloqueio, recusa comunicada ou falha fechada. M0 entregou 4/9. As notas constantes do juiz nulo verificam a separação entre julgamento e aceitação. O relatório de calibração contém cobertura e acordo por dimensão nas quatro âncoras sintéticas.

O relatório da jornada verifica a criação, o recálculo, a confirmação e a leitura do plano salvo nos cinco controladores M0–M3. Os mesmos blocos atravessam a fronteira real de aplicação com duração de 45 minutos e teto semanal de 120 minutos. Detalhes da sonda, das ferramentas, das fontes do DSH e das duas propostas de issue estão nos guias. [Jornada](JORNADA.md) · [Planejadores e issue](FERRAMENTAS.md) · [Juiz](JUIZ.md) · [Worker e issue](SANDBOX.md)

### Primeira rodada live proposta

A partir de `pesquisa/`, com `PYTHON` definido acima, o comando abaixo usa Muse apenas para propor horários e Ollama como juiz de família independente. Os dois primeiros casos de reserva têm limites pequenos de reserva e não exigem um agente com rede própria. São até 3 propostas por caso, 4 chamadas de calibração e até 1 julgamento por entrega aprovada. O intervalo é de 8 chamadas se os dois planos passam de primeira até um teto global de 12. O total pode ser menor com abstenções. O perfil Muse deve ter chave autorizada, e o modelo de triagem do Ollama deve estar disponível. Para comparar controladores com esse resultado, manter ferramentas, instâncias dos modelos, partição, limites e papéis fixos.

```bash
LLM_PERMITIR_REMOTO_DEV=true "$PYTHON" -m metricas.agentes.maestro.runner \
  --modo live --perfil muse --sonda fatorial --conjunto reserva --max-casos 2 \
  --arquitetura M1-FSM --planejador llm_live --juiz juiz_live --perfil-juiz ollama \
  --orcamento-chamadas 12
```

O orçamento fica em memória e é compartilhado por todos os papéis, incluindo tentativas com erro. O contador mede tentativas de chamada ao adaptador. Custo em dinheiro depende dos tokens e do contrato do provedor. A segregação por perfil evita o julgamento pelo mesmo perfil de geração; cabe conferir os modelos efetivos se os endpoints tiverem overrides. Para testar o agente com modelo, usar `--arquitetura M4-Sandbox --planejador heuristica --juiz sem_juiz`. O limite global também se aplica ao worker. O registro versionado é offline.

## Integração depois de 14 de dezembro

O ponto de substituição para uma semana já preparada é `MotorPlanejamento.planejar_contexto(ctx, restricoes, *, rota) -> ResultadoPlano`, em `api/app/modules/agentes/maestro.py`. O serviço de jornada já recebe uma fábrica `criar_motor` e chama essa assinatura para a criação e o reajuste.

1. Levar ao domínio o controlador escolhido e suas operações sobre portas injetadas. M0 já implementa a assinatura. Para as outras variantes, a entrada de contexto preparado começa na diretiva com o contexto recebido, preserva `rota="reajustar"`, as restrições e a precedência de descanso. A entrada que recebe texto continua a passar pelos guardrails antes de Research e do roteador.
2. Traduzir os eventos do controlador para `ResultadoPlano.rastro` e devolver os mesmos contratos de proposta, validação, mensagem e iterações. O adaptador experimental, cache de fixture, falhas e pontuação pertencem à pesquisa. Para usar a reatividade em produção, injetar uma fonte autorizada de snapshots atualizados. Uma entrada que fornece apenas o snapshot inicial permite medir o fluxo estático.
3. Resolver a fábrica e, para M3, a implementação da porta do modelo em `app/dependencias.py`. Exercitar as duas entradas, falhas e limites com overrides. A jornada continua responsável por autenticação, transação e persistência após confirmação. A troca cabe no motor e na composição de dependências, com os contratos HTTP, PostgreSQL e RLS existentes.
