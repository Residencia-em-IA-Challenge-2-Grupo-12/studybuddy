# Ferramentas de planejamento para a bancada

A fábrica `criar_planejador(nome, provedor=None)` fornece `propor(ctx, diretiva, *, restricoes)` e `reajustar(proposta, violacoes, ctx)`. `disponibilidade(nome)` retorna o motivo quando uma ferramenta exige dependência ou provedor. Cada execução precisa de instância própria: guarda diretiva, restrições, chamadas e registros. O runner injeta a ferramenta antes da primeira chamada e registra o custo por papel. O juiz recebe a entrega congelada.

- `heuristica`: `AgenteAnalysis` original.
- `llm_nulo`: controle determinístico que se abstém, sem consultar Analysis ou simular inferência. Entrega proposta vazia com déficit integral; o transporte aceita essa abstenção, mas o gate final da bancada deve rejeitar uma grade vazia.
- `llm_live`: recebe contexto, diretiva, restrições e limites do ciclo de foco/pausa. Na revisão também recebe a proposta anterior e as violações estruturadas; propõe do zero uma lista JSON estrita de `material_id`, `dia`, `inicio`, `foco_min` e `pausa_min`. A aplicação deriva fim, disciplina, carga e demais metadados. Há no máximo três chamadas por instância. Não há reparo ou seleção por Analysis: resposta inválida, falha do provedor ou orçamento esgotado resulta em abstenção, com erro e motivo registrados. Uma resposta vazia válida também é abstenção, distinguível pela ausência de erro.
- `cp_sat`: requer OR-Tools instalado, sem substituição. Constrói alternativas por material e início, em passos de 15 minutos a partir da borda de cada trecho livre, dentro da semana, antes do prazo e fora dos vales para alta carga. As reservas opcionais impedem sobreposição e incluem a pausa; há limites diários, teto semanal, demanda por material e política de redução de danos. Maximiza foco alocado, equivalente a minimizar déficit total sob o limite de demanda. Usa um worker, seed 0 e cinco segundos; registra status e quantidade de candidatos. `FEASIBLE` não prova otimalidade, e a grade discreta, duração de foco fixa por material e limite de tempo restringem a busca. Em duração fixa, materiais com demanda inferior ao foco do ciclo não geram candidato; restos menores que o ciclo podem permanecer como déficit.

Todos os planos gerados passam pela validação de identificadores, semana, precisão do horário, limites de foco e pausa do check-in, duração solicitada, teto, redução de danos, disponibilidade, prazos e conflitos; invariantes e Validation verificam também sono, refeições, vales e carga. O reajuste live recebe também as violações e a proposta anterior. O solver mantém a demanda como restrição própria de busca. Na pontuação comum, um excedente é medido em minutos e não ganha crédito. Essa distinção permite comparar blocos inteiros do Analysis com durações variáveis. O calendário é um snapshot; a auditoria final deve verificá-lo novamente. `registros` separa `bruto`, `aplicado` e `erro`; preserve respostas inválidas para avaliação bruta, sem atribuir pontuação inventada à abstenção. O chamador controla acesso aos dados sensíveis. Nenhuma chamada live foi feita.

## Referências e limites da evidência

Fontes examinadas no repositório `/home/david/Projects/Residência de IA/Challenge 2/DSH-Prototype`:

- `experiments/planner-comparison/cpsat_planner.py`: solver de horários com grade e objetivo próprios.
- `docs/evidence/planner-heuristic-vs-cpsat-2026-11-25/README.md` e `summary.json`: nos dez casos principais, ambos entregaram 12.480 dos 13.440 minutos e 20/20 variantes válidas. Em cobertura multicurso padrão, a heurística atingiu 4/7 e o CP-SAT 6/7. Nos dois diagnósticos, os totais foram 60 e 120 minutos, respectivamente, de um alvo de 240. O objetivo do solver DSH inclui desempates que o protótipo StudyBuddy ainda não implementa.
- `docs/cold-start-planning.md`, `docs/review/reviewed-planning-2026-11-21.md` e `src/domain/planner.mjs`: contexto e contrato DSH.

Não transferir latência, factibilidade ou resultados do DSH para esta bancada. OR-Tools não estava disponível no ambiente Python compartilhado; o teste do solver é condicional e nenhuma medição CP-SAT foi produzida.

## Proposta de issue

Título: `[15] Comparação de alocadores de estudo na jornada`

Corpo:

```markdown
## Contexto
O épico #153 condiciona a avaliação do CP-SAT a um gargalo medido no alocador de #145. A fase offline expõe aprovação, cobertura de minutos e déficit por cenário. OR-Tools ainda precisa de execução no ambiente de avaliação. O DSH observou ganho de cobertura multicurso em seu conjunto; o efeito no StudyBuddy permanece aberto.

## O que fazer
- Verificar se há gargalo de cobertura, prazo ou custo em semanas representativas e documentar o limiar de adoção antes da comparação.
- Comparar Analysis, CP-SAT independente, controle nulo e modelo que propõe horários do zero por MotorPlanejamento; manter controlador, restrições, teto de chamadas e partições fixos.
- Executar o solver em ambiente de pesquisa com versão fixada, semente, limites de tempo e estado de solução registrados. Medir demanda por disciplina, déficit, violações, tempo e custo.

## Critérios de aceite
- Matriz de células e exclusões reproduzível, com versões, cenários e resultados auditáveis.
- A saída bruta do modelo é avaliada separadamente, sem reparos silenciosos ou candidatos gerados pela heurística.
- O solver impõe restrições reais de calendário, capacidade, demanda e descanso; seus limites de busca são documentados.
- Nenhuma proposta é apresentada como válida sem auditoria das restrições e do snapshot aplicável; abstenções e falhas são identificadas.
- Resultados não atribuem causalidade ou benefício de aprendizagem não medidos.
- Testes cobrem independência, indisponibilidade, respostas inválidas, orçamento, semântica do solver e mudanças de contexto.
```
