# Ingestão de PDFs (arquitetura medalhão)

Documentação completa (fontes, licenças, qualidade, portão de publicação e versões da base) no [repositório de documentação](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/ingestao.md).

Coleta PDFs científicos de acesso aberto (licença Creative Commons) para uma base de mais de 10 mil documentos. Este repositório cuida só da **bronze** (o PDF como veio da fonte, com SHA-256) e da conexão com o Databricks. A silver (texto e chunks) e a gold (vetores) são feitas em notebooks no Databricks; o repositório apenas lê o que estiver pronto.

Uma rotina roda em segundo plano e, a cada rodada:

1. **busca** candidatos nas APIs do Europe PMC, OpenAlex, DOAJ e Semantic Scholar para os temas de `consultas.yaml`, retomando de onde parou;
2. dá uma **nota de relevância** a cada um, comparando título e resumo com a descrição do tema (`bge-m3` no Ollama); só nota >= 0,6 é baixada;
3. **reconcilia** a fila com a bronze do Databricks, para não baixar o que outra máquina já coletou;
4. **baixa** os mais relevantes em lotes, com pausa curta entre lotes, pausa longa entre rodadas e teto diário;
5. **sincroniza** a bronze nova com o Databricks.

Os PDFs ficam em `dados/pdfs/` (fora do git) e o Postgres local guarda hash, caminho, metadados e a fila (`bronze.candidatos`). No Databricks, os PDFs vão para o Volume `<catálogo>.<schema>.pdfs` (caminho pelo hash) e os metadados para a tabela Delta `<catálogo>.<schema>.documentos_brutos`; o padrão é `studybuddy.bronze`, e `DATABRICKS_CATALOG`/`DATABRICKS_SCHEMA` trocam (ex.: `workspace.studybuddy_bronze` no Free Edition). O único scraping é ler a tag `citation_pdf_url` da página do artigo quando o DOAJ não traz o link do PDF, respeitando o `robots.txt`.

## Como rodar

Pré-requisitos: Docker, Ollama com o modelo `bge-m3` e um `.env` (`cp .env.example .env`; preencha o e-mail do grupo, as chaves das APIs e o acesso ao Databricks).

```bash
docker compose up -d ingestao     # sobe o banco e a rotina
docker compose logs -f ingestao   # acompanhar
docker compose exec ingestao python -m ingestao relatorio
```

Fora do Docker:

```bash
python3 -m venv .venv && .venv/bin/pip install -r ingestao/requirements.txt
make db                           # só o Postgres (porta 5433; mude com INGESTAO_DB_PORT no .env)
.venv/bin/python -m ingestao rotina
```

As migrações (`scripts/sql/bronze/`) são aplicadas sozinhas a cada comando; só as novas rodam (ficam registradas em `bronze.migracoes`).

### Comandos

| Comando | O que faz |
| :-- | :-- |
| `rotina` | busca, baixa e sincroniza aos poucos, para sempre (é o que o serviço do Docker executa) |
| `buscar` | uma coleta de candidatos com a nota de relevância (`--max-paginas N`, `--tema ID`) |
| `baixar` | baixa os pendentes mais relevantes, revezando entre os temas (`--limite N`; `--tema ID` baixa só os daquele tema); só um download roda por vez no banco |
| `reconciliar` | marca como baixado o que o Databricks já tem (por URL ou DOI) |
| `sincronizar` | envia ao Databricks o que ainda não foi |
| `relatorio` | acompanhamento por tema, rejeições, notas e execuções |
| `importar ARQUIVO --tema ID` | põe na fila uma lista de candidatos escrita à mão (JSONL) |
| `embutir` | gera os embeddings `bge-m3` (1024 dimensões) para os chunks sem vetor em `studybuddy.gold.chunks`, grava em lote no Databricks via Volume + `MERGE` (resumível) e registra modelo e versão em `studybuddy.gold.manifestos` (não precisa de Postgres) |
| `publicar` | baixa a versão aprovada da camada ouro no Databricks (reaproveitando os embeddings já gravados em `gold.chunks` e chamando o Ollama apenas para os faltantes), grava por `COPY` em `rag.chunks` no Postgres + `pgvector`, passa pelo portão de regressão (gabarito na versão nova contra a ativa, `--tolerancia`) e só então atualiza `rag.publicacao_ativa` atomicamente com o tau recalibrado (`l2_quadrado`); cada avaliação vira um run no MLflow do Databricks (`DATABRICKS_MLFLOW_EXPERIMENTO`, `--sem-mlflow` desliga) e uma linha em `gold.portao_recuperacao`. O gabarito é `pesquisa/metricas/dataset/gabarito.json` + `gabarito_temas.json` (os 8 temas e 10 fora de escopo) |
| `qualidade` | checagens e metas no Databricks. Bronze: hash duplicado, licença fora de CC, temas sem documento, coletado contra a meta (`--relevancia` traz a precisão por tema). Prata: hash duplicado, aprovado sem texto, aprovado com licença fechada, reprovados por motivo. Também documentos por camada. Sai com 1 se houver problema |
| `dashboard` | cria ou atualiza o dashboard "StudyBuddy: base de artigos" no Databricks SQL (`/Shared/studybuddy`) a partir de `ingestao/sql/dashboard.sql`, publica e dá leitura ao grupo `users` |
| `rollback` | volta `rag.publicacao_ativa` (via `UPDATE` atômico no Postgres) para a versão anterior sem apagar dados |

Testes: `make ingestao-test` (unitários e de integração, com o Postgres do compose).

## Ollama

A nota de relevância depende do Ollama. Sem ele, os candidatos ficam **sem nota e sem download**: o `relatorio` mostra `sem_nota` por tema e `sem_nota_total`, e um número alto ali costuma ser esse problema. Com a rotina no Docker e o Ollama no host, o `OLLAMA_BASE_URL` do compose aponta para `host.docker.internal`; no Linux o Ollama precisa escutar em todas as interfaces (`OLLAMA_HOST=0.0.0.0`).

## Duplicatas

| Onde | O que impede |
| :-- | :-- |
| fila local | `source_url` e `doi` únicos (DOI sem diferenciar maiúsculas) |
| reconciliação | candidato cuja URL ou DOI já está no Databricks sai da fila |
| disco e Volume | arquivo nomeado pelo hash: o mesmo PDF é um arquivo só |
| tabela Delta | `MERGE` só pelo hash: o mesmo PDF por outra URL ou máquina não vira outra linha (fica a primeira URL) |

Duas máquinas que baixam o mesmo artigo ao mesmo tempo, antes de qualquer uma sincronizar, ainda geram um download repetido; o arquivo e a linha, não.

## Ler a bronze pelo repositório

`ingestao/dados.py` lê o Databricks com as variáveis do `.env`, sem montar credencial na mão:

```python
from ingestao import dados

with dados.conectar() as dbx:
    linhas = dados.consultar(dbx, f"SELECT tema, count(*) AS n FROM {dbx.tabela} GROUP BY tema")
    pdf = dados.baixar_pdf(dbx, sha256)   # bytes do PDF pelo hash
```

Os valores chegam como texto (`NULL` vira `None`). Rode a partir da raiz do repositório (ou com `PYTHONPATH` apontando para ela).

Cada pessoa usa o **próprio token** com permissão de leitura; o token de escrita fica na máquina coletora. Exemplo de grants, aplicados por quem administra o workspace:

```sql
GRANT USE CATALOG ON CATALOG studybuddy TO `pessoa@exemplo.org`;
GRANT USE SCHEMA, SELECT ON SCHEMA studybuddy.bronze TO `pessoa@exemplo.org`;
GRANT READ VOLUME ON VOLUME studybuddy.bronze.pdfs TO `pessoa@exemplo.org`;
```

O `DATABRICKS_WAREHOUSE_ID` é só o id do SQL warehouse, sem o caminho `/sql/1.0/warehouses/`.

## Segurança da coleta

- Só destinos públicos: URL que aponte (ou redirecione) para endereço interno, como `127.0.0.1` ou `10.x`, é recusada a cada salto (`rede.py`).
- Respostas são lidas com teto de memória (páginas HTML 2 MiB, `robots.txt` 512 KiB, PDF 25 MiB).
- `robots.txt` inalcançável (5xx ou rede) conta como "não rastrear por ora": o candidato volta para a fila em vez de ser rejeitado.
- O Postgres do compose só escuta em `127.0.0.1` e usa senha de desenvolvimento; não o exponha numa rede compartilhada.
