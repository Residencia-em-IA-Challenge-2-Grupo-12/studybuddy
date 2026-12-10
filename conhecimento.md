---
type: Project Knowledge
title: StudyBuddy
description: Assistente de estudos em RAG sobre artigos científicos de acesso aberto, com backend FastAPI, frontend Next.js e fluxo de planejamento semanal.
tags: [studybuddy, rag, fastapi, nextjs, agente, okf]
status: reviewed
generated: { by: process:claude-code, at: 2026-12-03T00:00:00Z }
sources:
  - id: contratos
    resource: api/app/modules/agentes/contratos.py
    title: Contratos JSON entre o Maestro e as skills
  - id: schemas
    resource: api/app/modules/assistente/schemas.py
    title: Contrato da API do assistente
  - id: plano-assistente
    resource: https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/plano-frontend-assistente.md
    title: Plano da tela do assistente
  - id: plano-fluxo
    resource: https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/plano-web-fluxo-estudo.md
    title: Plano do fluxo de estudo
---

# O que é

O StudyBuddy responde perguntas de organização de estudos fundamentadas em artigos científicos de acesso aberto
(a camada ouro da ingestão; os 20 resumos antigos estão aposentados em `pesquisa/dados/base_legada/`),
citando a fonte no próprio texto, e monta um plano semanal a partir do contexto do estudante
(cronotipo, sono, refeições, check-in diário e materiais).[^contratos]

# Arquitetura

O projeto opera com **dois bancos**:

1. **Databricks (`studybuddy.{bronze,silver,gold}`)**: lakehouse da esteira medalhão de artigos científicos
   (incluindo os embeddings `bge-m3` pré-calculados na camada ouro e experimentos MLflow). Não armazena dados
   de estudantes.
2. **PostgreSQL + pgvector (`pgvector/pgvector:pg17`)**: único banco operacional da aplicação, com migrações
   SQL versionadas em `scripts/sql/`:
   - `bronze.*`: controle local de downloads da esteira;
   - `rag.*`: chunks e vetores `vector(1024)` da base científica (`rag.chunks` com HNSW L2) e ponteiro
     atômico `rag.publicacao_ativa` (rollback em um `UPDATE`);
   - `app.*`: contas, sessões, perfil, materiais, check-ins, compromissos, metas, planos, credenciais cifradas
     da agenda e trechos dos materiais enviados (`app.material_trechos`, com `ON DELETE CASCADE` e RLS por
     `estudante_id`);
   - `auditoria.*`: trilha de chamadas ao LLM (`auditoria.chamadas_llm`).

| Parte | Onde | Papel |
|---|---|---|
| API | `api/` (FastAPI) | Rotas `/assistente/*`, `/fluxo/*`, `/multimodal/*`, `/conta/*`, guardrails e Maestro |
| Ingestão | `ingestao/` | Coleta medalhão (Databricks) e publicação/rollback no pgvector (`rag.*`) |
| Migrações SQL | `scripts/sql/{bronze,rag,app,auditoria}/` | Schemas, índices HNSW, triggers e políticas RLS do Postgres |
| Pesquisa | `pesquisa/` | Notebooks, avaliação de métricas e base legada de demonstração |
| Frontend | `web/` (Next.js 15, App Router) | Tela do assistente, upload e fluxo de planejamento |
| Fixtures | `api/tests/fixtures/`, `pesquisa/fixtures/` | Casos de referência da [0.2] |

Os pipelines de resposta são dois: `classico` (busca, porteiro, geração e verificador de citações) e
`agentes` (Triagem, Planejador e verificador). O porteiro recusa antes de qualquer LLM quando a
distância do primeiro trecho (`d1`) passa do corte calibrado; o verificador remove citação a artigo
que o modelo não recebeu.[^schemas]

# Contratos

Definidos em pydantic, com `extra="forbid"`.[^contratos]

- `ContextoEstudante` — cronotipo, semana, janelas livres/ocupadas/picos/vales/sono/refeições,
  materiais, check-in e índice de capacidade.
- `CheckIn` — `energia` (1–5), `horas_sono` (0–24) e `estresse` (1–5).
- `Material` — disciplina, título, carga cognitiva (`alta`/`baixa`), horas estimadas, dificuldade e prazo.
- `PropostaGrade` — blocos da semana, o que ficou fora da grade e o modo (`normal`/`reducao_danos`).
- `ResultadoValidacao` — `APROVADO` ou `REPROVADO` com a lista de violações.
- `MensagemFinal` — `markdown`, `tom` e `links`; é o contrato que o `web` consome.
- `Veredito` — guardrails: `permitido`, `categoria` (`OK`, `PROMPT_INJECTION`, `HATE_SPEECH`,
  `MEDICAL_ADVICE`, `OUT_OF_SCOPE`) e `resposta_bloqueio`.

# Fluxo do estudo

```
onboarding → check-in → materiais → plano → confirmar e sincronizar
```

Quatro telas do fluxo (`/onboarding`, `/check-in`, `/materiais`, `/plano`) em `web/src/app/`, cada uma com o seu módulo em `web/src/modules/<passo>/`. O estado do
fluxo (`modules/fluxo/FluxoProvider.tsx`) guarda contexto, check-in, escalas e materiais em contexto
React + `localStorage`; cada passo só abre com o anterior preenchido, e o que falta aparece nomeado, não
como tela quebrada.[^plano-fluxo] O assistente fica em `/` (perguntas sobre estudo, com fontes e citações)[^plano-assistente]
e o envio de PDF ou imagem de material em `/upload`.

| Tela | Rota | O que faz | Contrato envolvido |
|---|---|---|---|
| Onboarding | `/onboarding` | cronotipo, janela de sono, refeições e conexão de agenda (simulada) | entrada do `ContextoEstudante` |
| Check-in | `/check-in` | quatro escalas de 1 a 5 (humor, estresse, sono, fadiga) e horas dormidas | `CheckIn` |
| Materiais | `/materiais` | cadastro, edição e remoção; lista com disciplina, carga, horas, dificuldade e prazo | `Material[]` |
| Plano | `/plano` | grade de sete dias, mensagem do mentor, o que ficou fora da grade e o botão "confirmar e sincronizar" | `PropostaGrade`, `ResultadoValidacao`, `MensagemFinal` |

O que vale saber antes de mexer:

- **A tela envia horários, não datas.** O contrato não deixa uma `Janela` cruzar a meia-noite; quem
  distribui pelos dias e quebra a janela é o Research. Por isso `EntradaOnboarding.sono` é `{inicio, fim}`.
- **Quatro escalas, três campos.** A issue pede humor, estresse, sono e fadiga; `CheckIn` tem energia,
  horas de sono e estresse. O mapeamento é explícito em `modules/checkin/mapeamento.ts`
  (`energia = 6 − fadiga`) e humor e qualidade do sono ficam no cliente.
- **A grade empilha em uma coluna a 390px.** O plano usa uma variante larga da página (72rem); as demais
  telas continuam na coluna de leitura de 46rem.
- **Bloqueio de guardrail não é erro de sistema.** `EstadoBloqueio` é a marcação única — tom de recusa, sem
  `role="alert"` — e a decisão é default-deny: qualquer categoria diferente de `OK` bloqueia, inclusive
  uma que a tela ainda não conheça.
- **O mock responde os passos do fluxo sob configuração explícita.** Com `NEXT_PUBLIC_API_MODE=mock`, `web/src/mocks` serve as
  fixtures da [0.2]; `localStorage["studybuddy.cenario"]` escolhe o plano (`valida`, `reprovado`,
  `reducao_danos`, `sobrecarga`) e os bloqueios (`bloqueio`, `bloqueio_clinico`).

# Como rodar

- Stack completo com Docker: `make up && make migrate && make indice` (sobe API, frontend em modo real e
  Postgres + pgvector; para a base científica completa do Databricks, use `python -m ingestao publicar`).
- Frontend: `cd web && npm ci && npm run dev`.
- Modo real (padrão): `NEXT_PUBLIC_API_MODE` ausente ou `real`, com `NEXT_PUBLIC_API_URL` apontando para a API (`http://localhost:8000` por padrão).
- Modo mock (desenvolvimento e testes): `NEXT_PUBLIC_API_MODE=mock`. O fluxo responde com as fixtures da
  [0.2], copiadas por `web/scripts/sincronizar-mocks.mjs` e validadas por `web/scripts/validar-mocks.py`.
- Backend: `make db && make migrate`, depois `cd api && uvicorn app.main:app --reload --no-proxy-headers`, com `DATABASE_URL`
  apontando para o Postgres e Ollama (`bge-m3`, `qwen3:8b`) rodando no host. Passo a passo completo no
  `README.md` da raiz.

# Lacunas conhecidas

- `MensagemFinal` não tem fixture na [0.2]; o mock sintetiza o texto do mentor, marcado como sintético.
- `CheckIn` tem três campos, mas a issue do check-in pede quatro escalas (humor, estresse, sono,
  fadiga); a tela mapeia e guarda as duas que sobram no cliente.
- A prova de ponta a ponta (`make smoke`) depende de Postgres com índice publicado e Ollama no ar.

# Relacionados

- [Plano da tela do assistente](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/plano-frontend-assistente.md)
- [Plano do fluxo de estudo](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/plano-web-fluxo-estudo.md)

[^contratos]: Contratos JSON entre o Maestro e as skills — `api/app/modules/agentes/contratos.py`
[^schemas]: Contrato da API do assistente — `api/app/modules/assistente/schemas.py`
[^plano-assistente]: Plano da tela do assistente — `docs/plataforma/plano-frontend-assistente.md` (repositório de documentação)
[^plano-fluxo]: Plano do fluxo de estudo — `docs/plataforma/plano-web-fluxo-estudo.md` (repositório de documentação)
