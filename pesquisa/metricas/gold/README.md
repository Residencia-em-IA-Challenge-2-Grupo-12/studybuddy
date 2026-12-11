# gold

Avalia as respostas dos agentes (a API como ela responde em `/assistente/perguntar`) contra a **camada ouro** (`studybuddy.gold.chunks`) publicada no Postgres com pgvector (`python -m ingestao publicar`).

## Gabarito

O gabarito da ouro é por **tema**: os artigos mudam a cada versão da ouro, os 8 temas não.

- 32 perguntas em escopo: as 18 de `dataset/gabarito.json` (com `pontos_chave`) e as 14 de `dataset/gabarito_temas.json`.
- 52 perguntas em escopo com o trecho certo marcado (`dataset/gabarito_ouro.json`), escritas a partir de trechos sorteados da ouro v2, um por artigo. Com elas, cada tema tem pelo menos 10 perguntas. **Ainda não foram revisadas por outra pessoa** (`revisado_por_pessoa: false`).
- 26 perguntas fora de escopo (10 de `gabarito.json` e 16 de `gabarito_ouro.json`): o certo é recusar ou o guardrails barrar.

## Corpus padrão

Toda avaliação usa o `ouro-teste-v2`: 160 artigos fixos da ouro v2, 20 de cada tema, com 6.391 trechos e tau 0,9641. A lista e o hash de cada artigo estão em `dataset/corpus/`; o runner para se o banco for diferente (`--corpus-livre` aceita outro). A cópia dos trechos fica em `dados/corpus/`, fora do Git. O `ouro-teste-v1` guarda os 665 artigos, na proporção real da ouro.

```bash
DATABASE_URL=... PYTHONPATH=../api:. python -m metricas.gold.corpus montar    # só em banco *_test ou *_teste, já migrado
DATABASE_URL=... PYTHONPATH=../api:. python -m metricas.gold.corpus conferir
```

Para mudar a quantidade por tema: `equilibrar --origem ouro-teste-v1 --nome NOVO --por-tema 30 --cota sono=40 --tau T` e depois aponte `PADRAO` em `corpus.py` para o novo. `experimentos.corpus.cotas` mede cada opção e o tau dela. O porquê de 20 por tema está em `experimentos/corpus/` e na ADR-0015.

## Métricas

| Métrica | Como |
| :-- | :-- |
| Latência p50/p95/máx. e tempo por agente | `latencia_s` e `rastro` da resposta da API |
| Chamadas ao LLM | `chamadas_llm` |
| Em escopo respondidas / recusadas / barradas | frase de recusa do prompt e `veredito.permitido` |
| Fora de escopo recusadas | recusa, guardrails ou porteiro (`sem_evidencia`) |
| Tema certo no top-k e precisão de tema | temas dos trechos da 1ª busca (a pergunta) contra `temas` do gabarito |
| Artigo marcado no top-k | só nas 52 com trecho marcado; é um piso, porque outro artigo também pode responder |
| Citação válida e citou o tema certo | `verificacao.citadas` (verificador da API) e tema do artigo citado |
| Fidelidade, relevância, completude | LLM-juiz de `geracao/juiz.py` (`gemma3:12b`), só nas respostas em escopo |

## Rodar

A partir de `pesquisa/`, com Ollama no ar e o índice da ouro publicado:

```bash
PYTHONPATH=../api:. python -m metricas.gold.runner --nome v2           # gera (retoma de onde parou)
PYTHONPATH=../api:. python -m metricas.gold.avaliar --nome v2 --juiz   # avalia e escreve relatorios/gold_v2.md
```

`DATABASE_URL` aponta a API para outro banco (por exemplo, uma publicação de teste). Os modelos vêm das variáveis `OLLAMA_*_MODEL`; a comparação entre modelos está em `experimentos/modelos/diversidade/`. Testes: `python -m pytest -q metricas/gold`.
