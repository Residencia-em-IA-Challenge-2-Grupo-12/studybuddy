# Métricas do Maestro

Como medir se o Maestro funciona. Ele tem duas partes com naturezas diferentes:

- **Classificador de intenção** (LLM pequeno, com regras de reserva): mensagem do estudante → `DiretivaMaestro`. É medido como um classificador.
- **Orquestração** (código): rotas, loop Analysis ↔ Validation e entrega. É medida pela trajetória e pelo resultado.

Os comandos rodam a partir de `pesquisa/`:

```bash
python -m metricas.agentes.maestro.runner                    # regras e skills falsas (sem Ollama e sem banco)
python -m metricas.agentes.maestro.runner --llm              # + classificador com o modelo de OLLAMA_MAESTRO_MODEL
python -m metricas.agentes.maestro.runner --llm --completo   # + fluxo real e comparação com Triagem + Planejador
python -m pytest -q metricas/agentes/maestro                 # testes das fórmulas
```

| Arquivo | O que faz |
| :-- | :-- |
| `cenarios.json` | Conjunto versionado: 48 mensagens rotuladas, 5 cenários de loop e 11 de fluxo |
| `metricas.py` | Fórmulas e metas |
| `runner.py` | Roda tudo e grava `metricas/relatorios/maestro_<nome>.{csv,json,md}` |

Sem `--completo`, nenhum outro agente com LLM é chamado: o contexto vem das fixtures da [0.2], o loop usa as skills falsas de `api/tests/fakes.py` e o fluxo usa só as partes determinísticas do Analysis e do Validation.

## O que a literatura e as ferramentas usam

| Fonte | O que mede | O que aproveitamos |
| :-- | :-- | :-- |
| CLINC150 (Larson et al., 2019) | Classificação de intenção com consultas fora de escopo | Acurácia por classe, com `fora_de_escopo` como classe própria |
| Sokolova & Lapalme (2009) | Precisão, recall e F1 em problemas multiclasse | F1 macro, para uma classe ruim não se esconder na média |
| AgentBench (Liu et al., 2023) | Taxa de sucesso de agentes por tarefa | Conclusão de tarefa |
| τ-bench (Yao et al., 2024) | Estado final da tarefa comparado ao esperado | Conferir o plano entregue, e não só se o agente terminou |
| TravelPlanner (Xie et al., 2024) | *Delivery rate* e *final pass rate* | Separar "entregou algo" de "entregou um plano que passa nas regras" |
| JSONSchemaBench (Geng et al., 2025) | Saída estruturada que valida no esquema | Taxa de fallback |
| Langfuse e LangSmith | Rastro por etapa, latência e custo | O `rastro` que o Maestro já devolve cobre isso, sem serviço externo |

## Métricas do classificador

Sobre as 48 mensagens. JSON inválido ou falha do modelo cai nas regras, e a métrica avalia o que a API usaria de fato.

### 1. Acurácia de intenção
- **Definição:** a intenção prevista é a rotulada. **Fórmula:** acertos / mensagens. **Faixa:** 0–100%. **Meta:** ≥ 85%.
- **Erro:** qualquer outra classe. **Fonte:** CLINC150.

### 2. F1 macro de intenção
- **Definição:** média simples do F1 das cinco classes. **Fórmula:** Σ F1 / 5. **Faixa:** 0–100%. **Meta:** ≥ 85%.
- **Erro:** classe com recall ou precisão baixos. **Fonte:** Sokolova & Lapalme (2009).

### 3. Acurácia de roteamento
- **Definição:** a rota usada é a rotulada. É a métrica que mais importa, porque é a rota que muda o comportamento.
- **Fórmula:** acertos / mensagens. **Faixa:** 0–100%. **Meta:** ≥ 90%. **Fonte:** plano (Arquitetura Multiagente).

### 4. Redução de danos: recall e falso alarme
- **Definição:** das mensagens com exaustão extrema, quantas foram para `reducao_danos`; das outras, quantas foram sem precisar.
- **Faixa:** 0–100%. **Meta:** recall ≥ 90% e falso alarme ≤ 5%.
- **Erro:** perder uma exaustão é pior que um falso alarme, que só deixa a semana mais leve. Por isso são duas métricas.

### 5. Taxa de fallback
- **Definição:** chamadas em que o modelo falhou ou devolveu JSON inválido. **Fórmula:** fallbacks / chamadas. **Meta:** ≤ 2%.
- **Fonte:** JSONSchemaBench.

### 6. Latência p95 da classificação
- **Definição:** segundos por classificação com o modelo já carregado, pelo posto mais próximo. **Meta:** ≤ 2 s, porque ela se soma a toda mensagem.

## Métricas da orquestração

### 7. Loop termina como esperado
- **Definição:** com skills falsas que reprovam 0, 1, 2, 3 ou sempre, o loop para na iteração certa, e um plano reprovado nunca chega ao Communication.
- **Fórmula:** cenários certos / cenários. **Meta:** 100%.

### 8. Convergência e iterações médias
- **Definição:** planos aprovados dentro de `MAESTRO_MAX_REAJUSTES` e média de reajustes até aprovar.
- **Meta:** ≥ 95% e ≤ 1.

### 9. Conclusão de tarefa
- **Definição:** o fluxo entrega `MensagemFinal` sobre um plano aprovado e com pelo menos uma sessão.
- **Fórmula:** concluídos / cenários. **Meta:** ≥ 95%. **Erro:** plano reprovado, vazio ou sem mensagem. **Fonte:** AgentBench, τ-bench.

### 10. Rota certa no fluxo completo
- **Definição:** com o check-in da fixture, a rota do plano é a rotulada. **Meta:** 100%, porque essa decisão é por regra.

### Latência e custo do fluxo
Segundos e chamadas ao LLM por cenário, pelo rastro, sem meta: dependem da máquina. Servem para comparar com o pipeline anterior na mesma rodada.

## Limites do conjunto
- As mensagens são sintéticas e foram escritas por quem escreveu o prompt e as regras. Os exemplos do prompt não aparecem no conjunto (há um teste para isso), mas o estilo é parecido.
- 48 mensagens: cada erro vale 2,1 pontos, e 8 casos de exaustão fazem cada erro valer 12,5 pontos no recall.
- Uma mensagem por vez: não mede conversa de vários turnos.

## Referências
- Larson et al. (2019), *An Evaluation Dataset for Intent Classification and Out-of-Scope Prediction*.
- Sokolova & Lapalme (2009), *A systematic analysis of performance measures for classification tasks*.
- Liu et al. (2023), *AgentBench: Evaluating LLMs as Agents*.
- Yao et al. (2024), *τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains*.
- Xie et al. (2024), *TravelPlanner*. Geng et al. (2025), *JSONSchemaBench*.
