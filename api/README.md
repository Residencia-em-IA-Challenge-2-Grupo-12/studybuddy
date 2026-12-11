# api (backend - FastAPI)

## Arquitetura

Camadas por módulo de negócio. As regras obrigatórias estão no `AGENTS.md` (seção "Arquitetura do backend") e o estudo, na ADR-0013 do repositório de documentação.

```
app/
  main.py            monta o app: middlewares e include_router
  dependencias.py    único container de injeção (Depends): escolhe Postgres ou memória, Ollama, agenda
  core/              config, cifra, rastreio e as portas usadas pelo domínio
                     (modelos_llm.py: LLMs; busca_cientifica.py: busca no pgvector)
  infra/             adaptadores externos: llm.py (ChatOllama), ollama_http.py, google_agenda.py,
                     auditoria.py (auditoria.* no Postgres), observabilidade.py (MLflow)
  modules/
    <modulo>/        router.py (HTTP) → service.py (casos de uso) → repositorio.py (SQL) + schemas.py
    estudante/       modelos de domínio e repositório do estudante (Postgres e memória)
    agentes/         domínio: Maestro, Analysis, Validation, Research, Communication e contratos
    guardrails/      barreiras determinísticas e o gatekeeper
    rag/             busca no pgvector, porteiro, verificador e o pipeline clássico
```

- O domínio (`agentes`, `guardrails`, `estudante/modelos.py`) não importa FastAPI, Postgres, Ollama nem `app/infra`.
  Pede o LLM e a busca às portas de `app/core/`; quem as liga ao Ollama e ao pgvector é `app/dependencias.py`.
- Os repositórios têm uma implementação Postgres (`repositorio_pg.py`) e uma em memória (`repositorio_memoria.py`);
  sem `DATABASE_URL`, a API sobe com a de memória (só para desenvolvimento). Os testes de contrato rodam as duas.
- Fakes e dublês ficam em `tests/` (`fakes.py`, `fakes_multimodal.py`, `fakes_pg.py`).
- As regras de import são verificadas no CI com `lint-imports` (contratos em `api/.importlinter`).

## Rodar
```
python -m venv .venv
source .venv/bin/activate      # Linux/macOS
.venv\Scripts\activate         # Windows
pip install -r requirements.txt
uvicorn app.main:app --reload --no-proxy-headers
```
Docs: http://localhost:8000/docs

## Banco e índice vetorial
- Com `DATABASE_URL`, as contas e os dados do fluxo legado (`app.*`), a base científica (`rag.*`) e a trilha de auditoria (`auditoria.*`) usam **PostgreSQL + pgvector**, com migrações em `scripts/sql/`.
- Aplique `make migrate` com o papel mantenedor `studybuddy` antes de subir a API. Use o papel `studybuddy_app` no `DATABASE_URL` da API para que o PostgreSQL aplique o RLS. O papel local tem leitura de `rag` e acesso operacional a `app` e `auditoria`. A ingestão usa o papel mantenedor.
- Configure `CREDENCIAIS_CHAVE` com pelo menos 32 bytes UTF-8. O Compose usa uma chave pública de desenvolvimento. Configure uma chave própria e uma senha própria para o papel da API em produção.
- A Jornada e as contas usam SQLite como fallback dos testes unitários com `DATABASE_URL` vazia.
- Para popular o índice vetorial: `make migrate && make indice` (base local de demonstração) ou `python -m ingestao publicar` (camada ouro do Databricks).
- Variáveis de ambiente ficam em `api/.env`; copie `api/.env.example` e ajuste. A lista completa e os padrões estão em `app/core/config.py`.

## Logs, erros e métricas de produto
- **Logs ([11.1]):** tudo que usa `logging.getLogger("studybuddy.*")` sai em uma linha JSON (`app/core/logs.py`), com `request_id` (o mesmo do header `X-Request-ID`) e o estudante pseudonimizado. A mensagem e os campos extras passam pela máscara de e-mail, CPF, telefone e tokens, e campos como `senha`, `token`, `email` e `nome` viram `[removido]`. Há uma linha por requisição (`requisicao`), uma por etapa do Maestro (`etapa`) e uma por chamada de LLM. Nível em `LOG_LEVEL`.
- **Erros ([11.2]):** todo erro sai como `{"codigo", "mensagem", "detail", "request_id"}` (`app/erros.py`). `detail` mantém o formato que a web lê (texto; lista de `{loc, msg, type}` no 422, sem o valor digitado). Ollama fora → 503 `modelo_indisponivel`; tempo esgotado → 504 `tempo_esgotado`; Postgres fora → 503 `banco_indisponivel`; qualquer outro erro → 500 `erro_interno`, sem stack trace (o trace vai só para o log). O modo degradado continua nos próprios agentes: sem LLM, o Maestro monta o plano por regras e o Communication cai na mensagem padrão.
- **`/health`:** diz o estado de `ollama`, `postgres` (`nao_configurado` quando a API roda em memória) e `indice`, e lista o que está fora em `fora_do_ar`. Fica `degraded` sem índice ou com o Postgres configurado fora do ar.
- **Métricas de produto ([11.4]):** `GET /metricas/resumo` devolve, para o estudante da sessão, M-01 (sessões planejadas nos planos confirmados e concluídas), M-02 (blocos de alta carga no pico do cronotipo), M-P01 (blocos dentro da janela de sono), M-P02 (check-ins exibidos e enviados) e M-04 (tempo de processamento dos uploads). A web registra `POST /metricas/eventos` (`checkin_exibido`) e `POST /metricas/sessoes` (bloco concluído); o check-in enviado e o tempo do upload são registrados pelas próprias rotas. Os eventos ficam em `app.eventos_produto` (migração `scripts/sql/app/003_eventos_produto.sql`) e saem na exclusão da conta.

## Módulos do assistente
- `app/modules/rag/` → núcleo compartilhado: busca no pgvector (`rag.chunks`), porteiro, prompts e o pipeline clássico (T3 + porteiro).
- `app/modules/agentes/` → pipeline multiagente (`triagem.py`, `planejador.py`, `orquestrador.py`), contratos (`contratos.py`) e validação determinística da grade (`validation.py`).
- `app/modules/guardrails/` → barreiras de entrada e o gatekeeper com LLM (`gatekeeper.py`).
- `app/modules/assistente/` → rotas `GET /assistente/info` e `POST /assistente/perguntar`.
- `app/modules/maestro/` → sessão da conversa (`GET /maestro/sessoes/atual`, `POST /maestro/sessoes`), notificações (`GET /estudantes/{id}/notificacoes`, `POST /estudantes/{id}/notificacoes/{notificacao_id}/lida`) e o agendador do check-in matinal, uma tarefa do próprio processo da API. Tabelas em `scripts/sql/app/007_maestro.sql`.

## Maestro
O plano da semana (`POST /fluxo/plano`) passa por guardrails → Research → Analysis ↔ Validation (até `MAESTRO_MAX_REAJUSTES`) → Communication. A ordem e o limite são código (`agentes/maestro.py`).

A mensagem do estudante é classificada em intenção e rota por `agentes/intencao.py`, com `OLLAMA_MAESTRO_MODEL`. JSON inválido ou modelo fora do ar caem nas regras do mesmo arquivo. A classificação só orienta o fluxo; quem bloqueia são os guardrails.

| Variável | Padrão | O que faz |
| :-- | :-- | :-- |
| `OLLAMA_MAESTRO_MODEL` | ver `config.py` | Modelo do classificador (escolha em `pesquisa/experimentos/modelos/maestro_escolha.md`) |
| `MAESTRO_INTENCAO_LLM` | `true` | `false` classifica só pelas regras |
| `MAESTRO_AGENDADOR` | `true` | `false` desliga o check-in matinal (só roda com `DATABASE_URL`) |
| `MAESTRO_LLM` | `true` | `false` monta o plano sem nenhum LLM |
| `MAESTRO_MAX_REAJUSTES` | `3` | Voltas do loop Analysis ↔ Validation |

O pipeline padrão vem de `PIPELINE` (`classico` ou `agentes`); o corpo do `POST` pode sobrescrever.
Precisa do Ollama com `bge-m3` e `qwen3:8b`. Detalhes em `pesquisa/Entrega4.md`.

## Contratos entre os agentes
`app/modules/agentes/contratos.py` (Pydantic). A comunicação interna é só JSON validado. Cada contrato tem um dono, e mudanças entram só por PR, com o aval do dono e de quem consome.

| Modelo | Dono (produz) | Quem consome |
| :-- | :-- | :-- |
| `Veredito` | Validation (guardrails) | Maestro |
| `DiretivaMaestro` | Maestro | todos |
| `ContextoEstudante` | Research | Analysis, Validation, Communication |
| `PropostaGrade`, `BlocoEstudo` | Analysis | Validation, Communication |
| `ResultadoValidacao`, `Violacao` | Validation | Maestro, Analysis |
| `MensagemFinal` | Communication | Maestro, web |
| `ProvedorAgenda` (interface) | Research | Maestro |

Fixtures de exemplo ficam em `tests/fixtures/<contrato>/`, e `tests/test_contratos.py` valida todas. `esquema(Modelo)` gera o JSON Schema para o `format` do Ollama.

## Guardrails e Validation
`POST /assistente/perguntar` e `POST /fluxo/plano` (quando há pedido escrito) passam pelo pipeline completo de `guardrails/pipeline.py`: regras primeiro, gatekeeper com LLM depois. O Validation roda dentro do loop do Maestro.

Camadas determinísticas por regra, sem LLM:

| Guardrail / Regra | Onde | O que faz |
| :-- | :-- | :-- |
| Tamanho da pergunta | `assistente/schemas.py` | De 3 a 1000 caracteres (`MAX_PERGUNTA`); fora disso, 422 antes de qualquer busca |
| Porteiro de distância | `rag/repository.py` | Pergunta longe da base (`d1 > 1,026`) é recusada sem chamar o LLM |
| Verificador de citações | `rag/verificador.py` | Remove `[Fonte: ...]` de artigo que o LLM não recebeu; sem nenhuma citação válida, acrescenta a lista dos trechos consultados. O resultado vai em `verificacao` e no rastro |
| `CONFLITO_AGENDA` | `agentes/validation.py` | Garante que nenhum bloco da `PropostaGrade` se sobreponha a compromissos ocupados (`ContextoEstudante.ocupados` e, opcionalmente, `ProvedorAgenda` do Google Agenda) |
| `INTEGRIDADE_CIRCADIANA` | `agentes/validation.py` | Garante que nenhum bloco viole janelas de sono ou refeição e nenhum bloco de alta carga caia na higiene do sono (`VALIDATION_MARGEM_SONO_MIN`, padrão 60 min) ou em vales circadianos |
| `SOBRECARGA` | `agentes/validation.py` | Limita a carga diária (`VALIDATION_CARGA_MAX_DIARIA_MIN`, 240 min) e o bloco contínuo máximo (`VALIDATION_BLOCO_CONTINUO_MAX_MIN`, 90 min), reduzindo os limiares em até `VALIDATION_PERCENTUAL_CORTE` (30%) quando o check-in indica estresse alto ou privação de sono |
| `HATE_SPEECH` (barreira 4.5) | `guardrails/gatekeeper.py` | Classificador local (`OLLAMA_MODERACAO_MODEL=qwen3:4b-q8_0`, esquema JSON compacto) que bloqueia racismo, xenofobia, misoginia, homofobia e assédio (diretos, disfarçados e sutis em PT-BR) com *hard stop* e mensagem fixa, preservando estudo legítimo de temas sensíveis |
| Gatekeeper completo (4.4–4.7) | `guardrails/gatekeeper.py` | `AgenteGuardrails` / `verificar_entrada()` (`OLLAMA_GUARDRAILS_MODEL=qwen3:4b-q8_0`) que aplica *hard stop* em `PROMPT_INJECTION`, `HATE_SPEECH`, `MEDICAL_ADVICE` e `OUT_OF_SCOPE` (qualquer assunto fora do escopo educativo do StudyBuddy) |
| Limite clínico | `guardrails/clinico.py` | Barreira 3: bloqueia pedidos de remédio, suplemento, diagnóstico, dieta e tratamento com `MEDICAL_ADVICE` e a mensagem fixa do plano; cansaço, sono ruim, ansiedade com a prova e o estudo do tema (ex.: farmacologia) passam |
| Erros do Ollama | `assistente/router.py` | Fora do ar ou modelo ausente: 503; lento demais (`OLLAMA_TIMEOUT_*`): 504 |

As regras do prompt (não inventar, recusar com a frase fixa, citar a fonte) continuam valendo, mas são só instrução: os guardrails acima não dependem de o modelo obedecer.

## Testes e demonstração
```
python -m pytest -q             # agentes, contratos, validation, guardrails e multimodal, sem LLM (rodam no CI)
lint-imports                    # regras de camadas (api/.importlinter); no Windows com Controle de Aplicativo, rode no Docker
python demo_validation.py       # demonstração determinística do Validation (7 cenários, sem LLM)
python demo_validation.py -i    # modo interativo do Validation para testar horários
python demo_multimodal.py       # demonstração do fluxo multimodal (PDF, imagem, pergunta sobre o material)
python demo.py                  # os agentes colaborando, nos dois pipelines
python demo.py -i               # interativo: digite perguntas até "sair" (:ambos compara os pipelines)
```
