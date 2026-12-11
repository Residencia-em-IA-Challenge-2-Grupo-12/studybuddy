# metricas

Localização: `pesquisa/metricas/`. Todos os comandos abaixo rodam a partir de `pesquisa/`.

Avaliação do RAG em camadas, com modelos locais (Ollama). A avaliação da Semana 3 via API do Gemini (RAGAS) está em [`../RELATORIO_COMPARACAO_SEMANA3.md`](../RELATORIO_COMPARACAO_SEMANA3.md); a comparação entre as duas está em [`../relatorio/final/README.md`](../relatorio/final/README.md#duas-avaliações-da-semana-3).

O RAG medido é o do notebook `rag_pipeline_semana2.ipynb`: o `recuperacao/notebook_loader.py` executa as células de índice dele e as métricas usam o `vectorstore` resultante. Não há módulo RAG separado em `api/`.

## Camadas

| Pasta | Responsabilidade | Precisa de LLM? |
| :--- | :--- | :--- |
| `dataset/` | Gabarito: perguntas, fonte(s) esperada(s), perguntas fora de escopo | não |
| `recuperacao/` | Hit Rate@K, MRR, Precision@K, Recall@K | não |
| `geracao/` | Citação válida (regex), fidelidade, completude e fidelidade à base + relevância (LLM-juiz) | parcial |
| `comparacao/` | Os 7 modos de `avaliar.py` (`llm_puro`, `so_busca`, `rag_llm`, `rag_otimizado`, `rag_llm_k3`, `classico_api`, `multiagente`) avaliados com as mesmas métricas | parcial |
| `agentes/analysis/` | Métricas do Analysis Agent (`[3.4]`): 27 cenários rotulados e aderência às restrições | parcial |
| `agentes/communication/` | Métricas do Communication Agent sobre as fixtures da `[0.2]` (tom e faithfulness) | parcial |
| `agentes/validation/` | Métricas do Validation Agent (regras determinísticas sobre fixtures `[0.2]`) e Guardrails (`[4.4]`–`[4.7]`) | parcial |
| `agentes/multimodal/` | Métricas de extração multimodal (PDFs/imagens, `[6.1]`–`[6.3]`) e perguntas sobre material (`[6.4]`) sobre 24 docs/imagens + 12 perguntas | parcial |
| `alucinacao/` | Checagens determinísticas de alucinação ([0.4], etapa A): números sem base no contexto e consistência com a grade, sobre as saídas salvas do Analysis (`python -m metricas.alucinacao.rodar`) | não |
| `gold/` | Respostas da API (`/assistente`, pipelines `classico` e `agentes`) contra a camada ouro publicada: latência total e por agente, recusa/guardrails, tema certo no top-k, citações e LLM-juiz; ver `gold/README.md` | parcial |
| `relevancia/` | Ferramenta de amostragem estratificada e rotulagem manual do filtro de relevância da ingestão (`amostrar.py`, `rotulagem.html`, `analisar.py`); ver `relevancia/README.md` | não (rotulagem humana) |
| `relatorios/` | Saídas das execuções (CSV/JSON/MD), para comparar configurações. Ver `relatorios/LEIAME.md` (quais saídas usam o gabarito antigo de 20 perguntas) | não |

## Ordem sugerida

1. `dataset/`: 28 perguntas (18 em escopo, 10 fora de escopo), com `source` esperado igual ao nome do arquivo em `api/data/`.
2. `recuperacao/`: roda sem custo de API e já permite comparar `chunk_size` e `K`.
3. `geracao/`: checagens determinísticas primeiro, juiz LLM depois (modelo diferente do gerador).

## Status

- `dataset/`: pronto. 28 perguntas em `gabarito.json` (18 em escopo, 10 fora de escopo), validadas por `python -m metricas.dataset.loader` (só stdlib).
- `recuperacao/`: `metrics.py` (fórmulas), `runner.py` (executa e salva em `relatorios/`), `test_metrics.py`.
  Rodar: `python -m metricas.recuperacao.runner --nome baseline`. O runner depende do notebook: executa as células de índice de `rag_pipeline_semana2.ipynb` (`notebook_loader.py`), num índice temporário: o `api/chroma_db` da API não muda. Para regerar o índice da API, rode o notebook no Jupyter. Requer as dependências da célula `%pip` instaladas.
- `geracao/`: `metrics.py` (regras: recusa e citação), `juiz.py` (LLM-juiz `gemma3:12b`: fidelidade, completude, fidelidade à base e relevância, sempre com evidência conferida em Python), `runner.py`.
  Rodar: `python -m metricas.geracao.runner --nome qwen3_bge`. Usa a chain do notebook, que desde a Semana 3 tem `TOP_K=5` e o porteiro de distância (`TOP_K=3 PORTEIRO_TAU=desligado` reproduz as rodadas antigas; ver `relatorio/final/04-implementacao.md`).
- `comparacao/`: `modos.py` gera as respostas de cada modo (`calibrar`, `llm_puro`, `so_busca`, `rag_llm`, `rag_otimizado`, `rag_llm_k3`, `classico_api`, `multiagente`); `avaliar.py` avalia todos e monta `relatorios/comparacao.md`.
  Rodar: `python -m metricas.comparacao.modos <modo>` e depois `python -m metricas.comparacao.avaliar <modos...>`.
- `agentes/communication/`: métricas do Communication Agent sobre as fixtures da 0.2. `METRICAS.md` define cada métrica (fórmula, meta e fonte); `cenarios.json` tem 25 check-ins rotulados; `runner.py` gera e avalia; `metrics.py` é stdlib puro; `juiz_tom.py` cobre tom (rubrica) e faithfulness.
  Rodar: `python -m metricas.agentes.communication.runner --nome qwen3_8b` (ou `--so-avaliar` depois de gerar).
- `agentes/analysis/`: métricas do Analysis Agent ([3.4]): 27 cenários rotulados, runner e definições em `METRICAS.md`. Relatório final em [`relatorios/RELATORIO_ANALYSIS.md`](relatorios/RELATORIO_ANALYSIS.md).
  Rodar: `python -m metricas.agentes.analysis.runner --llm llama3.1:8b --juiz` (sem `--llm`, só a parte determinística).
- `agentes/validation/`: pesquisa, definição formal (`METRICAS.md`), conjuntos versionados (`cenarios_validation.json` com 24 cenários sobre fixtures `[0.2]` e `cenarios_guardrails.json` com 64 cenários diretos, disfarçados/ofuscados, válidos e limítrofes), fórmulas (`metricas.py`), runner (`runner.py`) e testes (`test_metricas.py`). Relatório final consolidado em [`relatorios/RELATORIO_VALIDATION.md`](relatorios/RELATORIO_VALIDATION.md).
  Rodar: `python -m metricas.agentes.validation.runner` (determinístico, sem Ollama) ou `--guardrails` (com Ollama); testes: `python -m pytest -q metricas/agentes/validation`.
- `agentes/multimodal/`: pesquisa da literatura (DocVQA/ANLS, ANLS*, ChartQA, OCRBench, SROIE/FUNSD/CORD/DocILE, POPE/HallusionBench, FActScore/RAGAS, ALCE), definição formal (`METRICAS.md`), conjunto versionado (`dataset/casos_extracao.json` com 24 documentos e imagens rotulados + `dataset/casos_perguntas_material.json` com 12 perguntas), fórmulas (`metricas.py`), runner (`runner.py` com saída CSV/MD/JSON) e testes (`test_metricas.py`). Relatório final consolidado em [`relatorios/RELATORIO_MULTIMODAL.md`](relatorios/RELATORIO_MULTIMODAL.md).
  Rodar: `python -m metricas.agentes.multimodal.runner` (baseline determinístico, sem Ollama) ou `--modo real --com-perguntas` (Ollama local); demonstração ponta a ponta em `api/demo_multimodal.py`; testes: `python -m pytest -q metricas/agentes/multimodal`.

## Notas sobre o gabarito

- O gabarito é por **artigo** (fonte), não por chunk. Os chunks mudam quando `chunk_size` muda; os artigos não.
- O `metadata["source"]` dos chunks é o caminho completo do arquivo. Compare sempre com `nome_fonte(source)`.
- Perguntas `fora_de_escopo` não têm fonte esperada: o comportamento correto é a recusa definida no prompt do RAG.
- `pontos_chave` alimentam a checagem de completude na camada de geração.

## Definições e limitações

Pontos de cálculo conhecidos, **documentados e não alterados no código** (mudar mudaria números já publicados):

- **Hit Rate e MRR em casos sem fontes esperadas (`agentes/research/metricas.py`):** quando o caso não tem fonte-alvo, `hit_rate` e `mrr` valem 1,0 por definição. Esses casos entram na média e **inflam o agregado**; leia o agregado junto com a quantidade de casos que realmente têm fonte esperada.
- **`recall_total` do hate speech (`experimentos/modelos/avaliar_hate_speech.py`):** é a média simples de `recall_direto` e `recall_disfarcado`, sem ponderar pelo número de casos de cada grupo. Se os grupos têm tamanhos diferentes, não é o recall sobre todos os casos.
- **p95 de latência:** `_p95` em `experimentos/modelos/rodar.py` usa o **posto mais próximo** (`round(0,95 * n) - 1` sobre a lista ordenada), enquanto as funções `percentil` de `metricas/*` usam **interpolação linear**. Com poucas amostras os dois valores podem diferir de forma visível; não compare p95 de `experimentos/modelos/` com p95 de `metricas/` como se fossem a mesma conta.
- **M6 (alucinação) e `fidelidade_material` do multimodal:** ver as notas em `agentes/multimodal/METRICAS.md`.
- **Gabaritos:** `relatorios/recuperacao_baseline.*` e `recuperacao_bge_m3.*` usam o gabarito antigo (ver `relatorios/LEIAME.md`).
