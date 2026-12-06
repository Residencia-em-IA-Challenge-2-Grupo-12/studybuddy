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
