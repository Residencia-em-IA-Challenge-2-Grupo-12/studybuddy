# Arquitetura Medalhão no Databricks (`studybuddy`)

Documentação de referência das camadas **Prata** (`studybuddy.silver`) e **Ouro** (`studybuddy.gold`) no Unity Catalog do Databricks, construídas sobre a camada **Bronze** (`studybuddy.bronze`) entregue na esteira de ingestão ([ingestao/README.md](../ingestao/README.md)).

Neste repositório ficam apenas a camada bronze, a conexão com o Databricks ([ingestao/dados.py](../ingestao/dados.py)) e esta documentação. Todo o processamento de prata e ouro roda em notebooks diretamente no Databricks — sem arquivos Parquet em `dados/` nem DuckDB.

## Notebooks no Databricks

Todos os notebooks ficam em `/Workspace/Shared/studybuddy/` no workspace do grupo:

| Notebook | Linguagem | Papel |
| :--- | :--- | :--- |
| `01_ddl_silver_gold` | SQL | Cria e documenta os schemas `studybuddy.silver` e `studybuddy.gold` e todas as tabelas/colunas (`IF NOT EXISTS`) |
| `02_bronze_para_silver` | Python | Deduplica a bronze por `content_sha256`, extrai texto por página dos PDFs no Volume e aplica o portão `bronze → silver` |
| `03_silver_para_gold` | Python | Faz o chunking versionado, aplica o portão `silver → gold`, audita documentos barrados e publica `gold.chunks` + `gold.manifestos` |
| `04_consultas_linhagem_e_exemplos` | SQL | Consultas de linhagem ponta a ponta, artigos por tema/licença, funil completo, casos barrados e exclusão em cascata (LGPD) |

## Identidade e linhagem (`content_sha256`)

A chave única de documento (`doc_id`) nas três camadas é `content_sha256` (hash SHA-256 do PDF original):

```text
studybuddy.bronze.documentos_brutos (+ Volume /Volumes/studybuddy/bronze/pdfs/<2chars>/<content_sha256>.pdf)
    │  portão bronze → silver (deduplicação, extração, metadados, idioma, licença)
    ▼
studybuddy.silver.documentos  ──  studybuddy.silver.secoes (pagina, secao_id, versao_extrator)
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
* **`studybuddy.silver.secoes`** *(10 colunas)*: texto limpo extraído por página/seção (`secao_id`, `content_sha256`, `pagina`, `ordem_secao`, `titulo_secao`, `texto`, `num_caracteres`, `origem_texto`: `texto_completo` ou `resumo`, `versao_extrator`, `processado_em`). Documentos em `revisao` não geram linhas nesta tabela.
* **`studybuddy.silver.estudante_extracoes`** *(8 colunas)*: tabela reservada para os materiais enviados pelo estudante (`content_sha256`, `estudante_id`, `documento_id`, `nome_arquivo`, `tipo_arquivo`, `resultado_extracao_json`, `versao_extrator`, `extraido_em`).

### `studybuddy.gold` (Ouro)
* **`studybuddy.gold.manifestos`** *(13 colunas)*: registro versionado de cada publicação (`versao_publicacao`, `embedding_model`, `chunk_size`, `chunk_overlap`, `versao_chunker`, `tau`, `metricas_avaliacao_json`, `aprovado_portao`, `motivo_bloqueio`, contagens de documentos/chunks e `publicado_em`).
* **`studybuddy.gold.chunks`** *(20 colunas, `delta.enableChangeDataFeed = true`)*: chunks publicados prontos para RAG e Databricks Vector Search (`chunk_id`, `versao_publicacao`, `content_sha256`, `secao_id`, `pagina`, `ordem_chunk`, `texto`, `num_caracteres`, `origem_texto`, `tema`, `titulo`, `ano`, `doi`, `fonte`, `source_url`, `licenca`, `idioma`, `versao_chunker`, `embedding`, `criado_em`).
* **`studybuddy.gold.portao_auditoria`** *(6 colunas)*: auditoria por documento do portão `silver → gold` (`versao_publicacao`, `content_sha256`, `aprovado`, `motivo_bloqueio`, `metricas_json`, `avaliado_em`).
* **`studybuddy.gold.estudante_materiais`** *(10 colunas)*: materiais confirmados pelo estudante, alinhados ao contrato `Material` da API (`material_id`, `content_sha256`, `estudante_id`, `disciplina`, `titulo`, `carga`, `horas_estimadas`, `dificuldade`, `prazo`, `confirmado_em`).

Todas as tabelas e 100% das 87 colunas em `silver` e `gold` possuem `COMMENT` no Unity Catalog.

## Portões entre camadas e resultados reais (`v1`)

### Portão `bronze → silver` (`02_bronze_para_silver`)
* **Deduplicação:** `QUALIFY row_number() OVER (PARTITION BY content_sha256 ORDER BY received_at ASC, id ASC) = 1`.
* **Regras verificadas:**
  * **Licença:** `cc-by`, `cc-by-nc`, `cc-by-sa`, `cc-by-nc-sa`, `public-domain` permitem extração do texto completo. Licenças com cláusula `-nd` (`cc-by-nd`, `cc-by-nc-nd`) não fatiam o PDF — vão como `somente_resumo` quando possuem resumo válido (`>= 80` chars) e passam nas demais regras, ou `revisao` caso contrário.
  * **Metadados obrigatórios:** `titulo`, `ano` (1900–2100) e `doi`.
  * **Texto não vazio:** pelo menos `200` caracteres úteis extraídos do PDF (detecta escaneados/corrompidos).
  * **Idioma:** aceitos `en`, `pt` e `es` (`langdetect` determinístico).
* **Exemplos reais barrados (`status_portao = 'revisao'`, `0` seções em `silver.secoes`):**
  * `1fa4e0c3b8eb7194c2d5895f48fc1414a922442bbc40136152ef0469522ceeda` — `sem_doi; idioma_nao_suportado:fa`
  * `35dc2640aa488aa156d06f6c65308e1fc9c0d2e403c260c448f7e1fa893451db` — `sem_doi; idioma_nao_suportado:id`
  * `18b5dc5aec2329f8019afe572763a14035eb79cdd88253a10c5fe45d37d1de2f` — `sem_doi; licenca_nao_permite_texto_completo`

### Portão `silver → gold` (`03_silver_para_gold`)
* **Parâmetros da publicação `v1`:** `versao_chunker = sliding-window-char-v1`, `chunk_size = 1000`, `chunk_overlap = 150`, `embedding_model = bge-m3`, `tau = 1.026`.
* **Regras verificadas por documento (`gold.portao_auditoria`):**
  * `razao_letras_latinas >= 0.55` (barra PDFs com encoding/CMap quebrado ou corpo fora do alfabeto latino).
  * `3.5 <= media_chars_palavra <= 12.0` (barra extração com palavras coladas sem espaço ou fragmentadas).
  * `total_chars >= 200` e pelo menos 1 chunk gerado.
  * `taxa_chunks_unicos >= 0.70` (barra documentos dominados por cabeçalhos/rodapés repetitivos).
  * Linhagem confirmada em `bronze.documentos_brutos` e metadados de citação preenchidos.
* **Regras do lote (`gold.manifestos`):** taxa de aprovação `>= 80%`, cobertura `>= 5` temas e `100%` de linhagem válida com a Bronze antes de publicar `gold.chunks`.
* **Exemplos reais barrados (`aprovado = false`, `0` chunks em `gold.chunks`):**
  * `89b70b1b9814d0fcb5fed9977b145ecc4f70708e9fc2fab259c40c4eb6864cad` — `baixa_razao_letras_latinas:0.0605` (encoding corrompido)
  * `7fd4bd6f89e998cd1da6a346f7ce643e2a361249d4c643568ed99a855f2ca36e` — `segmentacao_palavras_anomala:16.09` (palavras coladas sem espaço)
  * `166a89e577fb64911ba03bd6f540ee00395d4d21108d48a743a6a44faac69395` — `alta_duplicacao_chunks:0.6364` (alta repetição)
  * `e2da946731ab5a38956fc2154dfccff78681a2d729de9d943032ae92735c3007` — `texto_insuficiente:159_chars`

### Funil consolidado da rodada `v1`

| Etapa | Documentos | Unidades de texto |
| :--- | ---: | ---: |
| 1. Bronze (`documentos_brutos` — linhas totais) | 623 | — |
| 2. Bronze (`content_sha256` únicos) | 622 | — |
| 3. Silver — `aprovado` (texto completo) | 527 | 6.646 seções |
| 4. Silver — `somente_resumo` (`-nd` com resumo) | 42 | 42 seções |
| 5. Silver — `revisao` (barrados no portão `bronze → silver`) | 53 | 0 seções |
| 6. Gold `v1` — barrados no portão `silver → gold` | 11 | 0 chunks |
| 7. **Gold `v1` — publicados (`gold.chunks`)** | **558** | **28.780 chunks** |

Distribuição publicada em `gold.chunks` (`v1`):
* **Por tema:** `sono` (412 artigos / 20.699 chunks), `procrastinacao` (95 / 5.028), `humor` (22 / 1.327), `esgotamento` (10 / 775), `trabalho_estudo` (9 / 493), `repeticao_espacada` (6 / 221), `planejamento` (3 / 180), `pausas` (1 / 57).
* **Por licença e origem:** `cc-by` texto completo (369 / 20.849), `cc-by-nc` texto completo (99 / 5.227), `cc-by-nc-nd` resumo (40 / 87), `cc-by-sa` texto completo (30 / 1.208), `cc-by-nc-sa` texto completo (18 / 951), `public-domain` texto completo (1 / 457), `cc-by-nd` resumo (1 / 1).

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
