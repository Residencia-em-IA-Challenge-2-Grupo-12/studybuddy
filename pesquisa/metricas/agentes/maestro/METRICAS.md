# Orquestração do Maestro

A pergunta do experimento é se mudar o controlador melhora a entrega de uma semana válida com as mesmas cinco skills. A unidade de comparação é um cenário executado uma vez em cada arquitetura. O banco tem 27 cenários de planejamento e oito perguntas de triagem. Cada execução recebe sua própria cópia do contexto. Os rótulos da triagem só entram depois da predição.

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

M0 chama o `Maestro.planejar` existente. M1, M2 e M3 compartilham as operações de `Fluxo`. A bancada injeta `GuardrailsReal(usar_llm=False)`, `AgenteAnalysis` e `AgenteValidation`. Research devolve o contexto da fixture, justificar conserva a técnica e Communication devolve uma mensagem no contrato oficial. Assim, o único componente que pode consumir um modelo é o roteador live. Como o caminho completo de M0 recebe um pedido textual, a porta instrumentada de Analysis também lhe entrega as mesmas `RestricoesPlanejamento` na proposta inicial.

- Para exigir um ou dois reajustes, a bancada desloca um bloco para uma refeição nas primeiras propostas. O validador identifica a sobreposição e o reajuste real recebe as violações.
- Para sobrecarga, o limite de foco do Validation é mais restritivo que o usado pelo Analysis. A configuração de 30 minutos admite a grade leve. A de um minuto reprova também a tentativa de redução.
- Uma falha injetada interrompe a primeira chamada à porta selecionada. O cache de Research é uma cópia preparada antes da falha. A bancada registra a exceção propagada pelo baseline como entrega incompleta.
- Após a primeira proposta, dois cenários publicam um novo snapshot, com fadiga extrema ou um compromisso no horário do primeiro bloco. Cada controlador recebe a mesma oportunidade temporal. A auditoria final lê o snapshot mais recente inclusive quando o controlador validou o anterior.

## M1 e M3

```mermaid
flowchart TD
    G{Guardrails} -->|bloqueio| F[Fim]
    G -->|liberação| R[Research]
    R --> D[Diretiva]
    R -->|falha| C[Contexto local]
    C --> D
    D --> P[Proposta]
    P --> V{Validation}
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

Todos os métodos bloquearam corretamente os três pedidos e fizeram zero chamadas posteriores. M0 entregou 17 dos 24 planos. M1 entregou 21 ao recuperar Research, repetir Validation e acomodar dois casos de sobrecarga. A FSM tem vantagem operacional quando a semana é um snapshot estável e cada transição precisa ser auditada. M2 entregou 23 ao reavaliar os dois snapshots que mudaram, com uma nova chamada a Analysis em cada caso. Todos reprovaram o caso em que até a grade leve excedia o limite de foco.

M3-Null reproduziu os 21 planos da FSM. M3-Adversarial também chegou a 21 entregas após correção, com zero aprovações brutas. Comparar apenas as entregas finais atribuiria ao roteador o resultado dos controles determinísticos. Um ganho do modelo depende de uma decisão legal que melhore o resultado em relação ao nulo, medida também em chamadas, déficit e latência. O relatório versionado cobre a execução offline.

Na sonda de Q&A, `triagem.decidir_base` acertou 6/8 escolhas de coleção. A ablação com prior fixo `artigos/explicacao` acertou 4/8 em cada eixo. As oito perguntas cobrem as quatro combinações de rótulos, com formulações independentes do vocabulário do classificador. O método de produção só emite a base, por isso o tipo aparece como indisponível. A sonda live mede separadamente ambos os acertos, a latência e o custo em chamadas, antes e depois de eventual fallback.

Os valores históricos de 0,86 (T5) e 0,93 (T3) medem sucesso da resposta completa em 28 perguntas. A sonda atual isola decisões de roteamento em outro conjunto. Atribuir os sete pontos históricos ao roteador exigiria repetir as mesmas 28 perguntas, com busca, geração e avaliação fixas. [Comparação histórica](../../relatorios/comparacao.md)

## Integração depois de 14 de dezembro

O ponto de substituição para uma semana já preparada é `MotorPlanejamento.planejar_contexto(ctx, restricoes, *, rota) -> ResultadoPlano`, em `api/app/modules/agentes/maestro.py`. O serviço de jornada já recebe uma fábrica `criar_motor` e chama essa assinatura para a criação e o reajuste.

1. Levar ao domínio o controlador escolhido e suas operações sobre portas injetadas. M0 já implementa a assinatura. Para as outras variantes, a entrada de contexto preparado começa na diretiva com o contexto recebido, preserva `rota="reajustar"`, as restrições e a precedência de descanso. A entrada que recebe texto continua a passar pelos guardrails antes de Research e do roteador.
2. Traduzir os eventos do controlador para `ResultadoPlano.rastro` e devolver os mesmos contratos de proposta, validação, mensagem e iterações. O adaptador experimental, cache de fixture, falhas e pontuação pertencem à pesquisa. Para usar a reatividade em produção, injetar uma fonte autorizada de snapshots atualizados. Uma entrada que fornece apenas o snapshot inicial permite medir o fluxo estático.
3. Resolver a fábrica e, para M3, a implementação da porta do modelo em `app/dependencias.py`. Exercitar as duas entradas, falhas e limites com overrides. A jornada continua responsável por autenticação, transação e persistência após confirmação. A troca cabe no motor e na composição de dependências, com os contratos HTTP, PostgreSQL e RLS existentes.
