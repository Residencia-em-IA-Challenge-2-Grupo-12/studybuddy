# Analysis Agent

`ContextoEstudante` -> `PropostaGrade` (contratos em `../contratos.py`). A alocação é determinística, sem LLM.

| Arquivo | O que faz |
| :-- | :-- |
| `janelas.py` | Disponibilidade contígua em minutos, descontando compromissos, sono, higiene do sono e refeições |
| `alocacao.py` | Alta carga em pico, horário neutro e vale, nessa ordem. O vale só recebe demanda restante e gera aviso. A baixa carga prefere o vale |
| `pomodoro.py` | Cadência sugerida pelos sinais brutos do check-in |
| `prioridade.py` | Ordem por prazo e dificuldade, blocos extras |
| `invariantes.py` | Regras que toda proposta cumpre (usadas pelos testes e pelas métricas) |
| `justificativa.py` | Técnica + justificativa por LLM, uma chamada por material, com citações conferidas |
| `reajuste.py` | Refaz só os blocos e dias apontados pelas violações do Validation |
| `agente.py` | `AgenteAnalysis.propor(ctx, diretiva)` e `AgenteAnalysis.reajustar(proposta, violacoes, ctx)` e `AgenteAnalysis.justificar(proposta, ctx)` |

## Pomodoro adaptativo

| Sinais do check-in | Estado | Foco (min) | Pausa (min) |
| :-- | :-- | --: | --: |
| Energia ≥ 4, fadiga ausente ou ≤ 2 e sem sinais de corte | Energia alta | 50 | 10 |
| Sinais dentro dos limiares | Normal | 25 | 5 |
| Energia ≤ 2, fadiga alta, humor baixo ou limiar de sobrecarga reduzido | Fadiga | 25 | 10 |
| Rota `reducao_danos` | Dia leve | 25 | `ANALYSIS_REDUCAO_PAUSA_MIN` (15) |

A Jornada fornece a duração da reserva. O motor divide essa duração entre foco e pausa conforme os
limites efetivos. O catálogo em `tecnicas.py` sugere cadências que cabem dentro da reserva.

## Prioridade

- Ordem: prazo mais próximo primeiro; sem prazo, por último; no empate, o mais difícil primeiro.
- Urgente (prazo a até `ANALYSIS_DIAS_URGENCIA` = 3 dias): alocado antes de todos e com +1 bloco. Dificuldade ≥ 4 também ganha +1 bloco.
- Nenhum bloco entra no dia do prazo ou depois dele.

## Redução de danos

Quando a `DiretivaMaestro.rota` é `reducao_danos`: só baixa carga (a alta vai para `fora_da_grade`), pausa maior, ajustada à duração da reserva, e no máximo `ANALYSIS_REDUCAO_MAX_BLOCOS_DIA` (3) blocos por dia.

## Reajuste

`reajustar(proposta, violacoes, ctx)` mexe **só** no que foi apontado. Os outros blocos ficam com o mesmo id, dia e horário.

| Regra | O que o reajuste faz |
| :-- | :-- |
| `CONFLITO_AGENDA`, `INTEGRIDADE_CIRCADIANA` | Tira o bloco e o realoca no tempo que sobrou. O horário reprovado fica proibido. Sem `bloco_id`, saem os blocos do dia que os invariantes acusam |
| `SOBRECARGA` | Corta do dia, começando pelo bloco de menor prioridade, até somar `excesso_min` de foco. Os cortados só vão para outros dias |

Nenhum dia que recebe bloco novo passa do limite: o maior dia da proposta original ou, havendo `SOBRECARGA`, o que sobrou no dia cortado. O que não couber vai para `fora_da_grade`. Os blocos novos ganham o id `r<iteracao>-NN`, e a `iteracao` sobe 1.

## Justificativa por LLM

`justificar(proposta, ctx)` devolve a proposta com técnica e justificativa em cada bloco, mais um `Relato` por material: se usou o LLM, citações válidas e removidas, tempo e o motivo quando ficou a técnica padrão.

- A resposta estruturada contém a técnica, a justificativa e IDs opcionais de preset e cartão. O catálogo limita esses IDs e o horário reservado vem do alocador.
- Uma chamada por material. A busca e as técnicas aceitas dependem da carga: alta → active recall, prática intercalada, Feynman; baixa → flashcards, repetição espaçada.
- O verificador de citações (`rag/verificador.py`) filtra cada ID conforme os trechos recuperados. O corte por distância é opt-in. Se não sobrar nenhuma citação válida, fica a técnica padrão (`tecnicas.py`), o mesmo que acontece se o Ollama falhar ou o JSON vier inválido.
- Modelo em `OLLAMA_ANALYSIS_MODEL` (padrão `llama3.1:8b`; alternativa leve `qwen3.5:4b`), separado do gerador e da Triagem. A escolha está em `pesquisa/experimentos/modelos/analysis_escolha.md`.
- O Maestro chama só depois que o Validation aprova, para o loop de reajuste não gastar chamadas ao LLM.
