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
/cadastro ou /entrar → /onboarding → /hoje ⇄ (/check-in, /materiais, /compromissos, /plano, /bem-estar, /assistente, /conta)
```

O frontend em `web/src/app/` opera em modo `real` por padrão contra FastAPI + PostgreSQL/pgvector + Ollama. A sessão autenticada é hidratada em `SessaoProvider` (`GET /conta/eu`), que preenche nome, e-mail e iniciais no `AppShell` e redireciona `/` para `/hoje` (autenticado) ou `/entrar` (sem sessão). Token ausente ou expirado redireciona para `/entrar?volta=...` preservando o destino interno.

| Tela | Rota | O que faz | Endpoints principais |
|---|---|---|---|
| Raiz | `/` | Redireciona para `/hoje` (autenticado) ou `/entrar` | `GET /conta/eu` |
| Acesso | `/entrar`, `/cadastro` | Login, cadastro com termo LGPD e redirecionamento seguro | `GET /conta/termo`, `POST /conta/cadastro`, `POST /conta/login` |
| Hoje | `/hoje` | Sessões do dia, Concluir/Adiar com confirmação explícita, Ciclo da semana, mini calendário, Próximos 7 dias e check-in rápido | `GET /fluxo/plano/confirmado`, `GET /fluxo/historico`, `POST /fluxo/sessoes/concluir`, `GET /fluxo/prazos/proximos`, `GET /fluxo/checkin/ultimo`, `POST /fluxo/checkin`, `POST /fluxo/plano/recalcular`, `POST /fluxo/confirmar` |
| Onboarding | `/onboarding` | Cronotipo, janela de sono, refeições, expediente e OAuth 2.0 real somente leitura do Google Calendar (ADR-0007) | `GET/PUT /fluxo/perfil`, `POST /fluxo/contexto`, `GET /fluxo/agenda/status`, `GET /fluxo/agenda/oauth-url`, `GET /fluxo/agenda/callback`, `DELETE /fluxo/agenda` |
| Check-in | `/check-in` | Check-in diário manual ou por voz (`MediaRecorder`/WAV em memória), guardrail em `--recusa` e ajuste pós-check-in sem gravação automática | `GET /fluxo/checkin/ultimo`, `POST /fluxo/checkin`, `POST /multimodal/checkin-audio`, `POST /fluxo/plano/recalcular`, `POST /fluxo/confirmar` |
| Materiais | `/materiais` (`/upload` redireciona) | Acervo agrupado por disciplina, CRUD manual, documentos enviados e upload multimodal com revisão inline antes de indexar no pgvector | `GET/POST/PUT/DELETE /fluxo/materiais`, `GET /multimodal/documentos/metadados`, `DELETE /multimodal/documentos/{id}`, `POST /multimodal/extrair`, `POST /multimodal/confirmar` |
| Compromissos | `/compromissos` | Compromissos fixos recorrentes (`0..6`), painel de prazos e aviso dinâmico de "Dia cheio" | `GET/POST/PUT/DELETE /fluxo/compromissos`, `GET /fluxo/prazos/hoje`, `GET /fluxo/prazos/proximos?dias=7`, `GET /fluxo/plano/confirmado` |
| Planejamento | `/plano` (`?revisao=1`) | Grade semanal (desktop, mobile e impressão A4) com compromissos fixos, sono protegido, metas semanais `−`/`+`, diálogo "Por que este horário?" e revisão de proposta | `GET /fluxo/plano/confirmado`, `GET /fluxo/compromissos`, `GET /fluxo/perfil`, `GET /fluxo/historico`, `GET/POST/PUT/DELETE /fluxo/metas`, `GET /fluxo/prazos/proximos`, `POST /fluxo/plano`, `POST /fluxo/confirmar` |
| Bem-estar | `/bem-estar` | Resumo semanal determinístico com 4 KPIs + deltas, gráficos SVG + tabelas (Energia/Estresse e Sono com meta) e 3 blocos de leitura semanal | `GET /fluxo/bem-estar/resumo` |
| Assistente | `/assistente` (`?alterar=1`) | Perguntas RAG com citações e referências expansíveis, menu `+` (anexar PDF/imagem ou compromisso fixo) e pedidos de geração/alteração de plano | `GET /assistente/info`, `POST /assistente/perguntar`, `POST /fluxo/plano`, `POST /multimodal/extrair`, `POST /multimodal/confirmar`, `POST /fluxo/compromissos` |
| Conta e LGPD | `/conta`, `/conta/editar`, `/conta/gerenciar` | Resumo da conta, notificações, edição de perfil/senha, revogação de consentimento LGPD (bloqueia novas gerações de plano com 403) e exclusão atômica | `GET/PUT /conta/eu`, `POST /conta/sair`, `POST /conta/consentimento/revogar`, `DELETE /conta` |

O que vale saber antes de mexer:

- **Arquitetura em camadas no backend (`api/.importlinter`):** regras de negócio em `service.py`, tradução HTTP nos `router.py`, SQL apenas nos repositórios (`estudante/repositorio_pg.py`, `conta/repositorio.py`, `multimodal/repositorio_materiais.py`) e providers `Depends` apenas em `app/dependencias.py`. `lint-imports` valida os contratos no CI.
- **Google Calendar somente leitura (ADR-0007):** o escopo é estritamente `calendar.readonly`, tokens nunca são expostos ao frontend, o callback OAuth valida `state` assinado e redireciona para `${FRONTEND_URL}/onboarding?passo=3&calendar=conectado|negado`, e `POST /fluxo/confirmar` grava exclusivamente no produto.
- **A tela envia horários, não datas.** O contrato não deixa uma `Janela` cruzar a meia-noite; quem
  distribui pelos dias e quebra a janela é o Research. Por isso `EntradaOnboarding.sono` é `{inicio, fim}`.
- **A grade empilha em uma coluna em mobile (`390px`) e imprime em A4 paisagem.** O planejamento usa layout largo (`72rem`) e `@media print` dedicada.
- **Bloqueio de guardrail não é erro de sistema.** `EstadoBloqueio` é a marcação única — superfície `--recusa`, sem
  `role="alert"` — e a decisão é default-deny: qualquer categoria diferente de `OK` bloqueia, inclusive
  uma que a tela ainda não conheça.
- **O mock responde todas as rotas sob configuração explícita.** Com `NEXT_PUBLIC_API_MODE=mock`, `web/src/lib/mock.ts` e `web/src/mocks` cobrem conta, fluxo, histórico, metas, bem-estar, áudio e assistente; `localStorage["studybuddy.cenario"]` escolhe o plano (`valida`, `reprovado`,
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
- A prova de ponta a ponta (`make up && make migrate && make indice && make smoke`) depende de Docker/Postgres com índice publicado e Ollama no ar.
- A criação da interface `Protocol` + versão em memória para o repositório vetorial de materiais (`RepositorioMateriaisPgvector`) pode ser evoluída em refatoração dedicada.

# Relacionados

- [Plano da tela do assistente](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/plano-frontend-assistente.md)
- [Plano do fluxo de estudo](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation/blob/main/docs/plataforma/plano-web-fluxo-estudo.md)

[^contratos]: Contratos JSON entre o Maestro e as skills — `api/app/modules/agentes/contratos.py`
[^schemas]: Contrato da API do assistente — `api/app/modules/assistente/schemas.py`
[^plano-assistente]: Plano da tela do assistente — `docs/plataforma/plano-frontend-assistente.md` (repositório de documentação)
[^plano-fluxo]: Plano do fluxo de estudo — `docs/plataforma/plano-web-fluxo-estudo.md` (repositório de documentação)
