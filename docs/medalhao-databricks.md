# Arquitetura Medalhão no Databricks (`studybuddy`)

Documentação de referência das camadas **Prata** (`studybuddy.silver`) e **Ouro** (`studybuddy.gold`) no Unity Catalog do Databricks, construídas sobre a camada **Bronze** (`studybuddy.bronze`) entregue na esteira de ingestão ([ingestao/README.md](../ingestao/README.md)).

Neste repositório ficam apenas a camada bronze, a conexão com o Databricks ([ingestao/dados.py](../ingestao/dados.py)) e esta documentação. Todo o processamento de prata e ouro (incluindo a comparação de extratores e a limpeza científica) roda em notebooks diretamente no Databricks — sem arquivos Parquet em `dados/` nem DuckDB.

## Notebooks no Databricks

Todos os notebooks ficam em `/Workspace/Shared/studybuddy/` no workspace do grupo:

| Notebook | Linguagem | Papel |
| :--- | :--- | :--- |
| `01_ddl_silver_gold` | SQL | Cria e documenta os schemas `studybuddy.silver` e `studybuddy.gold` e todas as tabelas/colunas (`IF NOT EXISTS`) |
| `02a_comparacao_grobid_docling` | Python | Compara GROBID × Docling nos mesmos 10 artigos reais do Volume da bronze e documenta a escolha justificada do Docling |
| `02_bronze_para_silver` | Python | Deduplica a bronze por `content_sha256`, extrai texto por seção/página com Docling + limpeza científica, aplica o portão `bronze → silver` e suporta reprocessamento incremental por `versao_extrator` lendo apenas `/Volumes/studybuddy/bronze/pdfs/` |
| `03a_experimento_chunk_size` | Python | Compara `chunk_size` (`600`, `1000`, `1400`, `1800` chars) em 50 artigos completos sem cortar frase e justifica `med_1400` (`1400 / 200`) |
| `03_silver_para_gold` | Python | Faz o chunking por seção sem cortar frase (`sentence-section-v2`), grava `artigo_id` e `secao`, aplica o portão `silver → gold` e publica `gold.chunks` + `gold.manifestos` (`v2`) |
| `04_consultas_linhagem_e_exemplos` | SQL | Consultas de linhagem ponta a ponta, artigos por tema/licença, funil completo, casos barrados e exclusão em cascata (LGPD) |

## Comparação GROBID × Docling (`02a_comparacao_grobid_docling`)

Avaliação executada sobre **10 artigos científicos reais** do Volume `/Volumes/studybuddy/bronze/pdfs/` (6 temas — `esgotamento`, `humor`, `planejamento`, `procrastinacao`, `repeticao_espacada` e `sono` —, fontes DOAJ e OpenAlex, inglês e português, 4 a 12 páginas, todos com licença aberta):

| Critério | GROBID (API TEI-XML) | Docling (Python in-process no Databricks) |
| :--- | :--- | :--- |
| **Taxa de sucesso** | 10 / 10 | **10 / 10** |
| **Seções científicas** | Bom em inglês; fraco em PT-BR (`3` seções / `1` padrão no artigo #10) | **Mais completo** em EN e PT-BR (`12` seções / `2` padrão no artigo #10; até `5` padrão nos artigos #1, #6 e #9) |
| **Tabelas detectadas** | `10` tabelas (artigos #2–#10; perdeu tabelas nos artigos #5 e #9) | **`26` tabelas** (`23` nos #2–#10 + `3` no #1 — mais que o dobro) |
| **Referências separadas** | `9 / 10` (falhou no artigo em português `#10`) | **`10 / 10` (100%)**, inclusive em português |
| **Tempo** | **Mais rápido** (`1,6s–5,7s`/artigo; média `~3,5s`) | Mais pesado em CPU (`7,7s–55,5s`/artigo; média `25,1s`, total `250,8s` nos 10) |
| **Operação no Databricks Serverless** | Exige serviço Java/Docker externo (servidor público tem limite de taxa e risco de indisponibilidade) | **100% in-process em Python** dentro do notebook, sem infraestrutura externa |

### Escolha justificada: **Docling**
O **Docling** superou o GROBID nos critérios de maior impacto para o RAG (**mais que o dobro de tabelas estruturadas**, **100% de separação de referências** e **melhor cobertura de seções em inglês e português**) e roda nativamente dentro do Databricks Serverless. Para compensar o tempo maior em CPU, `02_bronze_para_silver` v2 grava em **micro-lotes incrementais** no Delta e pula documentos já atualizados na `versao_extrator` corrente.

## Identidade e linhagem (`content_sha256`)

A chave única de documento (`doc_id`) nas três camadas é `content_sha256` (hash SHA-256 do PDF original):

```text
studybuddy.bronze.documentos_brutos (+ Volume /Volumes/studybuddy/bronze/pdfs/<2chars>/<content_sha256>.pdf)
    │  portão bronze → silver (deduplicação, Docling, limpeza científica, metadados, idioma, licença)
    ▼
studybuddy.silver.documentos  ──  studybuddy.silver.secoes (pagina, secao_id, titulo_secao, versao_extrator)
    │  portão silver → gold (qualidade textual, segmentação, duplicação, linhagem, manifesto)
    ▼
studybuddy.gold.chunks (chunk_id, versao_publicacao, versao_chunker)  ──  studybuddy.gold.manifestos
```

Qualquer chunk publicado na camada Ouro pode ser rastreado até a seção/página na Prata (`secao_id`, `pagina`) e até o arquivo PDF bruto e a licença original na Bronze (`content_sha256`, `caminho_volume`, `licenca`).

## Schemas e tabelas

### `studybuddy.bronze` (referência — gerada pela ingestão)
* **Volume `studybuddy.bronze.pdfs`**: PDFs imutáveis endereçados por hash (`/Volumes/studybuddy/bronze/pdfs/<2chars>/<content_sha256>.pdf`).
* **Tabela `studybuddy.bronze.documentos_brutos`**: metadados brutos da coleta (`content_sha256`, `fonte`, `source_url`, `doi`, `licenca`, `tema`, `relevancia`, `titulo`, `autores`, `ano`, `resumo`, `caminho_volume`, `run_id`, `received_at`, `sincronizado_em`).

### `studybuddy.silver` (Prata)
* **`studybuddy.silver.documentos`** *(20 colunas)*: catálogo deduplicado (1 linha por `content_sha256`) com metadados normalizados, `licenca_permite_texto_completo`, `idioma`, `num_paginas`, `num_caracteres`, resultado do portão (`status_portao`: `aprovado`, `somente_resumo` ou `revisao`), `motivos_portao`, `versao_extrator` e `processado_em`.
* **`studybuddy.silver.secoes`** *(10 colunas)*: texto limpo extraído por seção e página (`secao_id`, `content_sha256`, `pagina`, `ordem_secao`, `titulo_secao`, `texto`, `num_caracteres`, `origem_texto`, `versao_extrator`, `processado_em`). Apenas artigos `aprovado` (licença aberta) geram linhas nesta tabela.
* **`studybuddy.silver.estudante_extracoes`** *(8 colunas)*: tabela reservada para os materiais enviados pelo estudante (`content_sha256`, `estudante_id`, `documento_id`, `nome_arquivo`, `tipo_arquivo`, `resultado_extracao_json`, `versao_extrator`, `extraido_em`).

### `studybuddy.gold` (Ouro)
* **`studybuddy.gold.manifestos`** *(13 colunas)*: registro versionado de cada publicação (`versao_publicacao`, `embedding_model`, `chunk_size`, `chunk_overlap`, `versao_chunker`, `tau`, `metricas_avaliacao_json`, `aprovado_portao`, `motivo_bloqueio`, contagens de documentos/chunks e `publicado_em`).
* **`studybuddy.gold.chunks`** *(22 colunas, `delta.enableChangeDataFeed = true`)*: chunks publicados prontos para RAG e Databricks Vector Search (`chunk_id`, `versao_publicacao`, `content_sha256`, `artigo_id`, `secao_id`, `secao`, `pagina`, `ordem_chunk`, `texto`, `num_caracteres`, `origem_texto`, `tema`, `titulo`, `ano`, `doi`, `fonte`, `source_url`, `licenca`, `idioma`, `versao_chunker`, `embedding`, `criado_em`).
* **`studybuddy.gold.portao_auditoria`** *(6 colunas)*: auditoria por documento do portão `silver → gold` (`versao_publicacao`, `content_sha256`, `aprovado`, `motivo_bloqueio`, `metricas_json`, `avaliado_em`).
* **`studybuddy.gold.estudante_materiais`** *(10 colunas)*: materiais confirmados pelo estudante, alinhados ao contrato `Material` da API (`material_id`, `content_sha256`, `estudante_id`, `disciplina`, `titulo`, `carga`, `horas_estimadas`, `dificuldade`, `prazo`, `confirmado_em`).

Todas as tabelas e 100% das 87 colunas em `silver` e `gold` possuem `COMMENT` no Unity Catalog.

## Portões, limpeza científica e reprocessamento

### Portão `bronze → silver` e limpeza (`02_bronze_para_silver` v2)
* **Reprocessamento sem download externo:** o notebook lê exclusivamente `studybuddy.bronze.documentos_brutos` e `/Volumes/studybuddy/bronze/pdfs/`, sem realizar nenhuma requisição às fontes originais. Trocar `versao_extrator` (de `pypdf-7.2.0-v1` para `docling-2.156.0-v2`) atualiza a Prata incrementalmente em micro-lotes via `MERGE`.
* **Regra de licença (estrita):** texto completo só é extraído com licença aberta sem cláusula `-nd` (`cc-by`, `cc-by-nc`, `cc-by-sa`, `cc-by-nc-sa`, `public-domain`). Artigos sem licença aberta (incluindo os 48 artigos `cc-by-nc-nd`/`cc-by-nd` na base e teste unitário com `all-rights-reserved`) **nunca abrem o PDF** (`num_paginas = 0`) e ficam **somente com título, resumo e metadados em `silver.documentos`** (**`0` linhas em `silver.secoes`** e `0` chunks em `gold.chunks`).
* **Limpeza científica aplicada no texto extraído:**
  * descarte de cabeçalhos/rodapés repetidos (labels nativos `PAGE_HEADER`/`PAGE_FOOTER` do Docling + filtro de linhas repetidas em `>= 40%` das páginas e números de página soltos);
  * separação e remoção da seção de **Referências / Bibliografia** (`0` seções de referências vazadas em `silver.secoes`);
  * remoção de **hifenização de quebra de linha** (`pro-\ncrastination` → `procrastination`);
  * detecção determinística de **idioma** (`en`, `pt`, `es`).
* **Exemplos reais barrados (`status_portao = 'revisao'`, `0` seções em `silver.secoes`):**
  * `1fa4e0c3b8eb7194c2d5895f48fc1414a922442bbc40136152ef0469522ceeda` — `sem_doi; idioma_nao_suportado:fa`
  * `35dc2640aa488aa156d06f6c65308e1fc9c0d2e403c260c448f7e1fa893451db` — `sem_doi; idioma_nao_suportado:id`
  * `18b5dc5aec2329f8019afe572763a14035eb79cdd88253a10c5fe45d37d1de2f` — `sem_doi; licenca_nao_permite_texto_completo`

### Portão `silver → gold` e experimento de `chunk_size` (`03a` e `03_silver_para_gold` v2)
* **Experimento de `chunk_size` em 50 artigos completos (529 seções, sem cortar no meio de frase):**
  * `small_600` (`600/90`): `76,3` chunks/artigo, `6,2%` `< 250` chars, `620` tokens no `top_k=5`
  * `med_1000` (`1000/150`): `47,1` chunks/artigo, `4,6%` `< 250` chars, `1.030` tokens no `top_k=5`
  * **`med_1400` (`1400/200` — escolhido):** `34,4` chunks/artigo (**-55%** vs `small_600`), `99,6%` frases íntegras, `4,2%` `< 250` chars, `1.422` tokens no `top_k=5`
  * `large_1800` (`1800/250`): `27,9` chunks/artigo, `1.766` tokens no `top_k=5`
* **Parâmetros da publicação `v2`:** `versao_chunker = sentence-section-v2`, `chunk_size = 1400`, `chunk_overlap = 200`, `embedding_model = bge-m3`, `tau = 1.026` — **`512` artigos e `20.715` chunks** (`0` nulos em `content_sha256`, `artigo_id`, `secao`, `pagina`, `licenca` e `tema`; `v1` preservada no histórico com `517` artigos e `28.642` chunks).
* **Regras por documento (`gold.portao_auditoria`):** `razao_letras_latinas >= 0.55`, `3.5 <= media_chars_palavra <= 12.0`, `total_chars >= 200` com `>= 1` chunk, `taxa_chunks_unicos >= 0.70`, linhagem confirmada na Bronze e metadados de citação preenchidos.
* **Regras do lote (`gold.manifestos`):** taxa de aprovação `>= 80%`, cobertura `>= 5` temas e `100%` de linhagem válida com a Bronze antes de publicar `gold.chunks`.
* **Exemplos reais barrados por qualidade textual (`aprovado = false`, `0` chunks em `gold.chunks`):**
  * `89b70b1b9814d0fcb5fed9977b145ecc4f70708e9fc2fab259c40c4eb6864cad` — `baixa_razao_letras_latinas:0.0605` (encoding corrompido)
  * `7fd4bd6f89e998cd1da6a346f7ce643e2a361249d4c643568ed99a855f2ca36e` — `segmentacao_palavras_anomala:16.09` (palavras coladas sem espaço)
  * `166a89e577fb64911ba03bd6f540ee00395d4d21108d48a743a6a44faac69395` — `alta_duplicacao_chunks:0.6364` (alta repetição)

## Publicação versionada e rollback no índice local (`api/chroma_db`)

A leitura da camada Ouro aprovada e a publicação no índice ChromaDB da API são feitas pela CLI do repositório (sem Postgres; roda direto do `.venv` da `api/`):

```powershell
# Publica a versão aprovada (ex.: v2) em uma coleção nova (`artigos_v2`), sem tocar na coleção ativa,
# e atualiza atomicamente `api/chroma_db/ativa.json`
.\api\.venv\Scripts\python.exe -m ingestao publicar --versao v2

# Volta atomicamente para a coleção anterior sem reiniciar os dados
.\api\.venv\Scripts\python.exe -m ingestao rollback
```

* O comando `publicar` recusa qualquer versão cujo `aprovado_portao` em `studybuddy.gold.manifestos` seja `false` e nunca sobrescreve a coleção ativa.
* A API ([api/app/modules/rag/repository.py](../api/app/modules/rag/repository.py)) lê a coleção ativa e o `tau` de `api/chroma_db/ativa.json` (com fallback para `CHROMA_COLLECTION` quando o arquivo não existe), refletindo publicação e rollback imediatamente sem reiniciar os dados.
* O verificador de citações ([api/app/modules/rag/verificador.py](../api/app/modules/rag/verificador.py)) valida tanto os IDs legados (`artigo_01`..`artigo_20`) quanto os novos IDs da camada Ouro (`artigo_<sha256[:12]>`, ex.: `[Fonte: artigo_e5bf26a01a4f]`).

## Jobs da Prata e do Ouro no Databricks

Conforme a decisão de escopo, o repositório não inclui pasta `databricks/` nem `databricks.yml` (Asset Bundles): o workflow é mantido direto no Databricks (**Jobs & Pipelines**).

### Job `studybuddy_medalhao_silver_gold` (`job_id: 743557092036959`)
* **Encadeamento de tasks (Serverless):**
  1. `prata_bronze_para_silver` → executa `/Workspace/Shared/studybuddy/02_bronze_para_silver` em modo incremental (`pular_ja_na_versao = true`, `limite_docs_docling = 50`, `tamanho_micro_lote = 10`, timeout `45 min`).
  2. `ouro_silver_para_gold` (`depends_on: prata_bronze_para_silver`) → executa `/Workspace/Shared/studybuddy/03_silver_para_gold` (`versao_publicacao = v2`, timeout `15 min`) **somente após a Prata concluir com sucesso**.
* **Agendamento:** diário às **03:00 (`America/Sao_Paulo`)** (`0 0 3 * * ?`), após a janela diária de sincronização da Bronze, com `max_concurrent_runs = 1` e timeout global de `60 min`.
* **Aviso de falha:** notificação por e-mail configurada em `email_notifications.on_failure`.
* **Por que a coleta (bronze) não vira job:** na Free Edition o compute Serverless restringe saída HTTP a domínios permitidos (os artigos vêm de centenas de sites de revistas), o filtro de relevância usa `bge-m3` no Ollama local e a rotina de coleta tem pausas longas que consumiriam a cota diária de computação.

### Decisão de onde gerar os embeddings (`bge-m3`)
Verificação dos Serving Endpoints disponíveis na Free Edition (`/api/2.0/serving-endpoints`): apenas `databricks-gte-large-en` (inglês), `databricks-bge-large-en` (inglês) e `databricks-qwen3-embedding-0-6b`. **Não há `bge-m3` servido na Free Edition.**

| Opção | Compatibilidade (`bge-m3` + `tau=1.026`) | Custo na cota Free Edition | Tempo |
| :--- | :---: | :---: | :--- |
| Model Serving da Free Edition | Incompatível (sem `bge-m3`; 2 modelos só em inglês) | Baixo | Rápido |
| `BAAI/bge-m3` em notebook Serverless | Compatível | Alto (~2,3 GB de modelo + transfere ~85 MB de floats pela API SQL) | Alto em CPU |
| **Ollama local no `python -m ingestao publicar` (escolhida)** | **100% compatível** (mesmo `bge-m3` da consulta e do porteiro) | **Zero DBUs** de inferência no Databricks | ~3–8 min (GPU) / ~20–30 min (CPU) para ~20.715 chunks |

A coluna `embedding ARRAY<FLOAT>` segue pronta em `studybuddy.gold.chunks` caso o projeto adote Databricks Vector Search no futuro (com troca coordenada do modelo de consulta e recalibração de `tau`).

### Medição de tempo e cota diária da Free Edition (por 100 PDFs)
* **Prata com Docling (`docling-2.156.0-v2`, com detecção de tabelas):** `17s–25s`/PDF → **`~28 a 42 min` por 100 PDFs** em Serverless CPU *(alternativa leve já medida: `pypdf-7.2.0-v1` levou `~39s` por 100 PDFs)*.
* **Ouro (`03_silver_para_gold` v2 — chunking por sentença + portão + manifesto):** `~15s` para 527 artigos → **`~3s` por 100 PDFs**.
* **Operação dentro da cota diária:** com `pular_ja_na_versao = true` e `limite_docs_docling = 50` por execução diária (`~14–21 min/dia`), o job absorve incrementalmente os novos PDFs da bronze sem estourar a cota da Free Edition; quando não há novos arquivos, finaliza em menos de 1 minuto.

### Funil consolidado atual

| Etapa | Documentos | Unidades de texto |
| :--- | ---: | ---: |
| 1. Bronze (`documentos_brutos` — linhas totais) | 623 | — |
| 2. Bronze (`content_sha256` únicos) | 622 | — |
| 3. Silver — `aprovado` (texto completo: `503` `pypdf-7.2.0-v1` + `24` `docling-2.156.0-v2`) | 527 | 6.733 seções |
| 4. Silver — `somente_resumo` (licença `-nd`: só título, resumo e metadados em `silver.documentos`) | 42 | 0 seções |
| 5. Silver — `revisao` (barrados no portão `bronze → silver`) | 53 | 0 seções |
| 6. Gold `v1` — barrados no portão `silver → gold` (`10` qualidade textual + `42` `somente_resumo`) | 52 | 0 chunks |
| 7. **Gold `v1` — publicados (`gold.chunks`, 100% licença aberta / texto completo)** | **517** | **28.642 chunks** |

Distribuição publicada em `gold.chunks` (`v1`):
* **Por tema:** `sono` (384 artigos / 20.593 chunks), `procrastinacao` (85 / 5.004), `humor` (21 / 1.326), `esgotamento` (10 / 775), `trabalho_estudo` (8 / 491), `repeticao_espacada` (5 / 216), `planejamento` (3 / 180), `pausas` (1 / 57).
* **Por licença:** `cc-by` (369 / 20.811), `cc-by-nc` (99 / 5.220), `cc-by-sa` (30 / 1.208), `cc-by-nc-sa` (18 / 946), `public-domain` (1 / 457).

## Consultas SQL de exemplo

### Linhagem ponta a ponta (`gold → silver → bronze`)
```sql
WITH bronze_unicos AS (
  SELECT content_sha256, fonte, licenca, caminho_volume, received_at
  FROM studybuddy.bronze.documentos_brutos
  QUALIFY row_number() OVER (PARTITION BY content_sha256 ORDER BY received_at ASC, id ASC) = 1
)
SELECT
  g.chunk_id,
  g.versao_publicacao,
  g.content_sha256 AS doc_id,
  g.tema,
  g.pagina,
  g.origem_texto,
  s.secao_id,
  s.titulo_secao,
  s.versao_extrator,
  b.licenca AS licenca_bronze,
  b.caminho_volume AS pdf_volume_bronze
FROM studybuddy.gold.chunks g
JOIN studybuddy.silver.secoes s
  ON s.secao_id = g.secao_id AND s.content_sha256 = g.content_sha256
JOIN bronze_unicos b
  ON b.content_sha256 = g.content_sha256
WHERE g.versao_publicacao = 'v1'
LIMIT 15;
```

### Artigos e chunks por tema e licença (`gold.chunks`)
```sql
SELECT
  tema,
  licenca,
  origem_texto,
  count(DISTINCT content_sha256) AS artigos,
  count(*) AS chunks,
  round(avg(num_caracteres), 0) AS media_chars_chunk
FROM studybuddy.gold.chunks
WHERE versao_publicacao = 'v1'
GROUP BY tema, licenca, origem_texto
ORDER BY tema, artigos DESC, licenca;
```

### Exclusão em cascata para materiais do estudante (LGPD)
```sql
DELETE FROM studybuddy.gold.estudante_materiais
WHERE estudante_id = '<estudante_id>' AND content_sha256 = '<content_sha256>';

DELETE FROM studybuddy.silver.estudante_extracoes
WHERE estudante_id = '<estudante_id>' AND content_sha256 = '<content_sha256>';

-- Na camada bronze, remover o registro de upload e o arquivo correspondente no Volume.
```

## Como ler a camada Ouro pelo repositório

Com `DATABRICKS_HOST`, `DATABRICKS_TOKEN`, `DATABRICKS_WAREHOUSE_ID` e `DATABRICKS_CATALOG=studybuddy` configurados no `.env` da raiz:

```python
from ingestao import dados

with dados.conectar() as dbx:
    resumo = dados.consultar(
        dbx,
        """
        SELECT tema, count(DISTINCT content_sha256) AS artigos, count(*) AS chunks
        FROM studybuddy.gold.chunks
        WHERE versao_publicacao = 'v1'
        GROUP BY tema
        ORDER BY artigos DESC
        """,
    )
```
