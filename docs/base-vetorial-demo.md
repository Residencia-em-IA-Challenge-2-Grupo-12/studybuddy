# Base vetorial da demo e caminho até a publicação versionada ([7.4])

## Decisão para a demo

- **Tempo de execução (RAG da API):** **ChromaDB local** (`api/chroma_db/`).
  - Base científica ativa lida por `api/app/modules/rag/repository.py` (ponteiro `api/chroma_db/ativa.json` quando publicada da camada Ouro, ou coleção padrão `residencia_ia_semana2`).
  - Coleções isoladas de materiais por estudante (`materiais_<slug>_<hash>`) gerenciadas por `api/app/modules/multimodal/repositorio_materiais.py`.
- **Ingestão offline:** **PostgreSQL + pgvector** (`ingestao/`, `scripts/sql/bronze/`) e **Databricks Delta (Prata/Ouro)** ficam restritos à esteira de ingestão, dedup, curadoria e avaliação offline. O RAG da API nunca consulta o pgvector em tempo de execução.

## Como gerar o índice do zero (sem abrir notebook)

Na raiz do repositório, com o Ollama em execução e o modelo de embedding (`bge-m3`) disponível:

```bash
make indice
```

No Windows (PowerShell), caso `make` não esteja instalado:

```powershell
cd api
.\.venv\Scripts\python.exe -m app.modules.rag.indice
```

O script lê todos os documentos em `pesquisa/dados/base_legada/` em ordem determinística, gera chunks com `chunk_size=500` e `chunk_overlap=50` e aplica `upsert` com IDs determinísticos + limpeza de órfãos. Executar `make indice` duas ou mais vezes **não duplica chunks**.

## Verificação via `/health`

`GET /health` inspeciona `api/chroma_db/` sem acionar o Ollama:

- Quando o índice existe e tem trechos: retorna `status: "ok"` e `indice.existe: true`.
- Quando o índice não existe ou está vazio: retorna `status: "degraded"`, `indice.existe: false` e `indice.aviso` orientando executar `make indice` ou `python -m ingestao publicar`.

## Caminho até a publicação versionada da Ouro ([7.4] / #82)

1. **Bootstrap local / demo offline (`make indice`):** gera a coleção padrão (`residencia_ia_semana2`) diretamente de `pesquisa/dados/base_legada/`.
2. **Esteira Medalhão (`ingestao/` + Databricks):** coleta e persiste metadados/chunks na Bronze (Postgres/pgvector e Unity Catalog), processa Prata e Ouro no Databricks com portão de qualidade (`aprovado_portao = true`).
3. **Publicação atômica no Chroma (`python -m ingestao publicar`):** lê `studybuddy.gold.manifestos` e `studybuddy.gold.chunks`, grava uma nova coleção versionada em `api/chroma_db/` e atualiza atomicamente `api/chroma_db/ativa.json`.
4. **Leitura transparente pela API:** `api/app/modules/rag/repository.py` lê `ativa.json` automaticamente (com suporte a `python -m ingestao rollback` sem reiniciar dados).
