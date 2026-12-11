# StudyBuddy

Assistente de estudos e bem-estar para estudantes. Responde perguntas de organização de estudo com base em
artigos científicos de acesso aberto (a camada ouro da ingestão, ver `ingestao/`), citando a fonte no texto,
e monta um plano semanal a partir do cronotipo, do sono, das refeições, do check-in diário e dos materiais
do estudante.

## Arquitetura de 2 bancos

Toda a persistência do projeto fica concentrada em **dois bancos**:

1. **Databricks (`studybuddy.bronze`, `studybuddy.silver`, `studybuddy.gold`)**: arquitetura medalhão da
   esteira de artigos científicos abertos, incluindo os embeddings `bge-m3` (`vector(1024)`) na camada ouro
   e o MLflow para rastreio de publicações e traces. Nenhum dado pessoal de estudante vai para o Databricks.
2. **PostgreSQL + pgvector (`pgvector/pgvector:pg17`, `DATABASE_URL`)**: banco único da aplicação e da
   ingestão local, organizado em quatro schemas versionados em `scripts/sql/`:
   - `bronze.*`: controle local de coleta/download da esteira de artigos;
   - `rag.*`: base científica no pgvector (`rag.chunks` com HNSW L2) e ponteiro atômico `rag.publicacao_ativa`;
   - `app.*`: contas, sessões, perfil, materiais, check-ins, compromissos, metas, planos, credenciais cifradas
     da agenda e trechos dos materiais enviados (`app.material_trechos` com `ON DELETE CASCADE` e RLS);
   - `auditoria.*`: trilha de chamadas ao LLM (`auditoria.chamadas_llm`) com PII mascarado e retenção configurável.

As respostas vêm de RAG sobre o pgvector com embeddings `bge-m3` e modelos locais via Ollama. Há dois pipelines
de resposta: `classico` (busca, porteiro de distância, geração e verificador de citações) e `agentes`
(Triagem, Planejador e verificador). O plano da semana é montado pelo Maestro: guardrails, Research, loop entre
Analysis e Validation e Communication. Ele também guarda a conversa e dispara o check-in da manhã. O backend é FastAPI (`api/`) e o frontend é Next.js (`web/`).

Com `DATABASE_URL` preenchida, `/conta/*` e `/api/v1/*` compartilham a mesma persistência no
PostgreSQL. Rode as migrações com o papel mantenedor `studybuddy`. O Compose usa o papel
`studybuddy_app` na API para aplicar o isolamento por estudante. A ingestão usa o papel mantenedor.
Em produção, configure uma senha própria para a API e uma `CREDENCIAIS_CHAVE` de pelo menos 32 bytes UTF-8.
Com a variável de banco vazia, a Jornada e as contas compartilham o SQLite para os testes unitários.

## Como rodar

### Pré-requisitos
- Docker, Ollama no host; Python 3.12 e Node 22 para o modo desenvolvimento
- Modelos: `ollama pull bge-m3 qwen3:8b llama3.1:8b qwen3:4b-q8_0 phi4-mini qwen3.5:4b gemma4:e4b`
  (os três primeiros bastam para o plano e o assistente)

### Com Docker
```
cp api/.env.example api/.env
make db && make migrate          # Postgres+pgvector :5433 e migrações em scripts/sql/
make up                          # api :8000 e web :3000 (modo real)
make indice                      # índice vetorial de demonstração no pgvector (ou `python -m ingestao publicar`)
make smoke                       # fluxo legado (/conta, /fluxo, /assistente), com o Ollama
```
No Linux, rode o Ollama com `OLLAMA_HOST=0.0.0.0 ollama serve` para o container alcançá-lo.

### Modo desenvolvimento
```
make db && make migrate          # sobe apenas o Postgres + pgvector na porta 5433
cd api && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env
# Preencha CREDENCIAIS_CHAVE em .env com uma chave de pelo menos 32 bytes UTF-8.
uvicorn app.main:app --reload --no-proxy-headers    # http://localhost:8000/docs

cd web && npm ci
npm run dev                      # http://localhost:3000 (modo real por padrão; NEXT_PUBLIC_API_MODE=mock para fixtures locais)
```

### Testes
```
cd api && python -m pytest -q    # unitários offline (com RAG_TEST_DATABASE_URL, roda integração Postgres real)
cd web && npx tsc --noEmit && npm run build
```

## Mais detalhes
- [Execução e implantação](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/plataforma/execucao/): passo a passo completo e problemas comuns
- [Arquitetura](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/plataforma/arquitetura/): fluxo, agentes, donos dos contratos, decisões e como rodar cada modo
- [pesquisa/metricas/relatorios/](pesquisa/metricas/relatorios/): relatórios de métricas por agente e o consolidado
- [conhecimento.md](conhecimento.md): visão geral do projeto, contratos e fluxo
- [documentação](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation): planos, relatórios e a arquitetura medalhão ficam no repositório de documentação
- [ingestao/README.md](ingestao/README.md): esteira de ingestão
- [pesquisa/](pesquisa/): notebooks, experimentos e relatórios
