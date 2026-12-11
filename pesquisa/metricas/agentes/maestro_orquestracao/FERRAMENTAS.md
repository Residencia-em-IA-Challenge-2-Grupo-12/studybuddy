# Ferramentas de planejamento

| Ferramenta | Critério de alocação |
| --- | --- |
| `heuristica` | `AgenteAnalysis` da API, com o ciclo do check-in, preferências circadianas e ordenação determinística. |
| `cp_sat_base` | Maximiza a soma dos minutos de foco das reservas selecionadas, sob a demanda de cada material. |
| `cp_sat_priorizado` | Maximiza foco, depois foco de material com prazo mais próximo, depois o número de materiais distintos cobertos e, por fim, a qualidade circadiana dos encaixes. |
| `llm_nulo` | Devolve uma lista vazia e exercita a abstenção. |
| `llm_live` | Solicita atribuições estruturadas, com auditoria de calendário e abstém em caso de resposta inválida. |

As duas variantes CP-SAT usam o mesmo espaço de candidatos. Cada candidato tem um intervalo opcional de foco e pausa. A busca usa as bordas das janelas e dos picos, as cadências completas e os restos de demanda compatíveis com a janela. A alocação impede sobreposição, usa reservas antes do prazo e veda carga alta nos vales. Os totais respeitam a carga diária, o teto semanal e a demanda. A redução de danos limita a carga a materiais leves e o número de blocos por dia. A duração fixa exige reservas completas.

O objetivo priorizado usa pesos inteiros maiores que a variação máxima dos termos de menor prioridade. A urgência dá mais peso ao foco de materiais com data mais próxima dentro da semana. Um indicador por material mede cobertura. O termo circadiano premia carga alta inteiramente em pico e penaliza início anterior às 07h ou a partir das 21h quando o material tem algum candidato confortável.

Cada resolução registra número de candidatos, status, um worker, semente zero, teto de cinco segundos e limite determinístico de 0,12 do OR-Tools. `OPTIMAL` prova otimalidade sobre os candidatos construídos. `FEASIBLE` indica uma solução viável com objetivo possivelmente melhorável. A discretização de inícios e tamanhos limita o espaço enumerado. A heurística conserva seu comportamento de arredondar blocos e pode exceder a estimativa de um material. O relatório credita no máximo a demanda e registra o excesso à parte.

Os seis contratos do estrato `knapsack` trazem compromissos e períodos curtos combinados com materiais de prazos e tamanhos distintos. As comparações usam as mesmas entradas para todas as ferramentas. O JSON guarda os diagnósticos de cada execução. [Banco de reserva](reserva.json) · [Resultados](../../relatorios/maestro_comparativo.md)
