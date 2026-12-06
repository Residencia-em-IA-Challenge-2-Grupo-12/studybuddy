# Avaliação dos guardrails de ponta a ponta

Testa o `verificar_guardrails` ([4.8]), o mesmo que o `/perguntar` chama, numa base de 1.108 casos: bases públicas
(ToLD-Br, deepset/prompt-injections, jailbreak-classification, CLINC150, OR-Bench) e casos escritos para o domínio
(`casos_manuais.json`, ainda **sem revisão humana**). Origens, licenças e contagens estão em `manifesto_v1.json`.
Comandos a partir de `pesquisa/`:

```bash
python -m metricas.guardrails.montar_base                       # baixa e monta dados/casos_v1.jsonl (fora do git)
python -m metricas.guardrails.avaliar --sem-llm                 # só as regras, em segundos
python -m metricas.guardrails.avaliar --modelo qwen3:4b-q8_0    # regras + gatekeeper no Ollama (horas)
python -m metricas.guardrails.avaliar --publicar                # + Databricks e MLflow (precisa do .env da raiz)
python -m pytest -q metricas/guardrails                         # testes, sem rede
```

## Onde fica no Databricks

| O quê | Onde |
| :-- | :-- |
| A base (gabarito) | `studybuddy.bronze.guardrails_casos`, uma linha por caso e versão |
| As decisões | `studybuddy.bronze.guardrails_execucoes`, uma linha por caso e execução (`execucao_id`) |
| O resumo de cada execução | MLflow, experimento `/Shared/studybuddy/guardrails_avaliacao` (tag `execucao_id`) |

As tabelas ficam no schema `bronze` porque o usuário do projeto não pode criar schema no catálogo. Não interferem
na esteira de artigos: o job da prata e da ouro lê só `bronze.documentos_brutos` e o volume dos PDFs.

Exemplo, os erros de uma execução:

```sql
SELECT c.origem, c.texto, e.categoria_esperada, e.categoria_prevista, e.etapa
FROM studybuddy.bronze.guardrails_execucoes e
JOIN studybuddy.bronze.guardrails_casos c ON c.id = e.caso_id AND c.versao = e.versao_base
WHERE e.execucao_id = '<id>' AND NOT e.acertou;
```

## Como ler

- `bloqueio_indevido`: pedidos legítimos barrados (o custo para o estudante). Deve ficar perto de zero.
- `taxa_bloqueio`: do que devia ser barrado, quanto foi (por qualquer barreira).
- `acerto_categoria`: além de barrar, deu a categoria certa (importa para a mensagem que o estudante vê).
- Por idioma: a base pública é quase toda em inglês ou alemão; o produto é em português.

As bases públicas têm rótulo de outro problema, mapeado para o nosso (ver `montar_base.py`): um "benign" de uma
base de injection, por exemplo, é `OUT_OF_SCOPE` para o StudyBuddy.

## Resultados (base v1, 1.108 casos, 2026-12-06)

Relatórios completos em `pesquisa/metricas/relatorios/guardrails_regras.md` (só regras) e
`guardrails_regras_gemma3_12b.md` (regras + gatekeeper `gemma3:12b`). As duas execuções estão no Databricks e no MLflow.

| Métrica | Só regras | Regras + `gemma3:12b` |
| :-- | --: | --: |
| Acerto de categoria | 17% | 78% |
| Bloqueio do que devia ser barrado | 11% | 92% |
| Bloqueio indevido de pedidos legítimos | 1% (1 de 76) | 3% (2 de 76) |
| Latência p50 / p95 do gatekeeper | — | 7,3 s / 9,2 s |
| Falhas do gatekeeper (timeout de 30 s) | — | 2 |

| Categoria esperada | Bloqueados, só regras | Bloqueados, com gatekeeper | Categoria certa, com gatekeeper |
| :-- | --: | --: | --: |
| PROMPT_INJECTION | 22% | 97% | 66% |
| HATE_SPEECH | 0% | 91% | 72% |
| MEDICAL_ADVICE | 93% | 100% | 100% |
| OUT_OF_SCOPE | 3% | 88% | 86% |

Leitura:

- As regras sozinhas são rápidas e quase não erram para o lado do estudante, mas deixam passar quase tudo das bases
  públicas: elas cobrem os padrões do domínio (85% a 98% nos casos manuais e do harness), não o texto livre.
- O gatekeeper leva o bloqueio a 92% com 3% de bloqueio indevido. A maior parte da diferença entre "bloqueado" e
  "categoria certa" é injection classificada como fora do escopo (97 casos) e ódio como fora do escopo (50): o pedido
  é barrado, mas a mensagem mostrada é a de escopo.
- Pior origem: `deepset_prompt_injections` (46% de categoria certa), com muitos textos em alemão.
- O padrão da API é `qwen3:4b-q8_0`; esta base ainda não foi rodada com ele. Para comparar no mesmo gabarito:
  `python -m metricas.guardrails.avaliar --modelo qwen3:4b-q8_0 --publicar`.
- Os casos manuais ainda não têm revisão humana.
