# Relatórios de recuperação: gabarito antigo x gabarito atual

Este arquivo registra quais saídas de `recuperacao_*` foram geradas com qual versão do gabarito (`metricas/dataset/gabarito.json`). Nenhum arquivo foi apagado.

## Gabarito antigo (20 perguntas: 18 em escopo + 2 fora de escopo)

Não têm o campo `embedding_model` no `config` e têm 20 perguntas em `perguntas`:

| Arquivos | Observação |
| :-- | :-- |
| `recuperacao_baseline.json` / `.csv` | Embedding offline (`LocalKeywordHashEmbeddings`), chunk 500. **O baseline Hit@3 = 0,44 (MRR@3 0,42) de `relatorio/05-resultados.md` (Passo 1) vem daqui.** |
| `recuperacao_bge_m3.json` / `.csv` | bge-m3, chunk 500. É uma versão **defasada e duplicada** de `recuperacao_bge-m3_c500.*` (mesmo Hit@3 = 1,0 e MRR@3 = 0,9722 nas 18 perguntas em escopo, mas só com as perguntas fora de escopo q19 e q20). Preferir `recuperacao_bge-m3_c500.*`. |

Como as 18 perguntas em escopo são as mesmas nos dois gabaritos, as métricas de acerto (Hit, MRR, Precision, Recall) dessas pastas são comparáveis com as atuais. **Não são comparáveis** as métricas de recusa e a margem fora de escopo (2 perguntas contra 10).

## Gabarito atual (28 perguntas: 18 em escopo + 10 fora de escopo)

Têm `embedding_model` no `config` e 28 perguntas:

- `recuperacao_bge-m3_c300|c500|c800.*`
- `recuperacao_qwen3-embedding-0.6b_c300|c500|c800.*`

Também usam 28 perguntas: `geracao_qwen3_bge*.json`, `comparacao_*.json` (os `*_respostas_*.json` guardam as respostas, não as perguntas avaliadas). `comparativo.csv` consolida os `recuperacao_*_c*`.

## Margem (recalculada dos JSONs atuais)

Menor distância (1º chunk) entre as fora de escopo menos a maior entre as em escopo: bge-m3 +0,012 / +0,014 / +0,003 (chunks 300 / 500 / 800); qwen3-embedding +0,030 / +0,071 / −0,090.
