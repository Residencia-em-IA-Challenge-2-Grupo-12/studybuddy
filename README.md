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
- Docker, Ollama no host; Python 3.12 e Node 22 para o modo desenvolvimento
- Modelos: `ollama pull bge-m3 qwen3:8b llama3.1:8b qwen3:4b-q8_0 phi4-mini qwen3.5:4b gemma4:e4b`
  (os três primeiros bastam para o plano e o assistente)

### Com Docker
```
cp api/.env.example api/.env
make indice                      # índice vetorial a partir de pesquisa/dados/base_legada (uma vez)
make up                          # api :8000, web :3000 (modo real), db
make smoke                       # jornada inteira contra a API, com o Ollama
```
No Linux, rode o Ollama com `OLLAMA_HOST=0.0.0.0 ollama serve` para o container alcançá-lo.

### Modo desenvolvimento
```
cd api && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env
uvicorn app.main:app --reload    # http://localhost:8000/docs

cd web && npm ci
NEXT_PUBLIC_API_MODE=real npm run dev   # http://localhost:3000; sem a variável, modo mock
```

### Testes
```
cd api && python -m pytest -q    # sem LLM nem Ollama
cd web && npx tsc --noEmit && npm run build
```

## Mais detalhes
- [Execução e implantação](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/plataforma/execucao/): passo a passo completo e problemas comuns
- [conhecimento.md](conhecimento.md): visão geral do projeto, contratos e fluxo
- [documentação](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation): planos, relatórios e a arquitetura medalhão ficam no repositório de documentação
- [docs/design/prototipo/index.html](docs/design/prototipo/index.html): protótipo navegável do épico 9 (mapa da jornada, telas, estados e navegação SPA)
- [docs/design/prototipo/studybuddy.html](docs/design/prototipo/studybuddy.html): versão em arquivo único do protótipo, com CSS, JS, telas, logos e fontes embutidos
- [docs/design/prototipo/README.md](docs/design/prototipo/README.md): cobertura das issues #105 a #114, tokens, capturas e pendências
- [ingestao/README.md](ingestao/README.md): esteira de ingestão
- [pesquisa/](pesquisa/): notebooks, experimentos e relatórios
