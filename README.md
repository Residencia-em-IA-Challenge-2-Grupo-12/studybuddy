# StudyBuddy

Assistente de estudos e bem-estar para estudantes. Responde perguntas de organização de estudo com base em
artigos científicos de acesso aberto (a camada ouro da ingestão, ver `ingestao/`), citando a fonte no texto, e monta um plano semanal a partir do cronotipo, do sono,
das refeições, do check-in diário e dos materiais do estudante.

As respostas vêm de RAG: os artigos ficam num índice vetorial (ChromaDB, embeddings `bge-m3`) e um modelo
local (Ollama) responde só com os trechos recuperados. Há dois pipelines: `classico` (busca, porteiro de
distância, geração e verificador de citações) e `agentes` (Triagem, Planejador e verificador). O backend é
FastAPI (`api/`) e o frontend é Next.js (`web/`).

Estado atual: a cadeia completa de guardrails (`AgenteGuardrails`, limite clínico, hate speech) e o
Validation da grade existem como módulos e testes, mas `POST /assistente/perguntar` hoje usa só o filtro de
injection, o porteiro, os agentes e o verificador de citações. As rotas `/fluxo/*` e `/multimodal/*` ainda
não existem no backend; essas telas só funcionam no modo mock do frontend.

## Como rodar

### Pré-requisitos
- Python 3.12, Node 22 e Docker
- Ollama com os modelos `bge-m3` (embeddings), `qwen3:8b` (respostas e triagem) e `llama3.1:8b` (Analysis):
  `ollama pull bge-m3 qwen3:8b llama3.1:8b`

### Backend
```
cd api
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --no-proxy-headers    # http://localhost:8000/docs
```
O índice `api/chroma_db/` não é versionado. Gere-o executando `pesquisa/rag_pipeline_semana2.ipynb` de dentro
de `pesquisa/`, com o Ollama aberto (o notebook grava em `../api/chroma_db`). Sem o índice, `/assistente/perguntar`
responde 503.

### Frontend
```
cd web
npm ci
npm run dev                      # http://localhost:3000
```
Por padrão roda em modo mock, sem backend. Para usar a API, defina `NEXT_PUBLIC_API_MODE=real` (e
`NEXT_PUBLIC_API_URL`, padrão `http://localhost:8000`). As telas `/fluxo/*` e `/multimodal/*` só respondem em
mock. Detalhes em `web/README.md`.

### Docker
Com o Ollama aberto no host e o índice gerado em `api/chroma_db`:
```
docker compose up -d --build api-classico api-agentes
```
Clássico em http://localhost:8001/docs e multiagente em http://localhost:8002/docs. O `docker-compose.yml`
também define `db` (Postgres com pgvector) e `ingestao` (esteira de ingestão de PDFs); ambos são opcionais e
não são necessários para a API.

### Testes
```
cd api && python -m pytest -q    # sem LLM nem Ollama
cd web && npx tsc --noEmit && npm run build
```

## Mais detalhes
- [conhecimento.md](conhecimento.md): visão geral do projeto, contratos e fluxo
- [documentação](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation): planos, relatórios e a arquitetura medalhão ficam no repositório de documentação
- [ingestao/README.md](ingestao/README.md): esteira de ingestão
- [pesquisa/](pesquisa/): notebooks, experimentos e relatórios
