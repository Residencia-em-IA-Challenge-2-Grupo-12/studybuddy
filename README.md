# StudyBuddy — Mentor de Estudos com RAG, Multiagente e Guardrails Locais

O **StudyBuddy** é um mentor de estudos com IA focado em **estudo monitorado por agenda**: ajuda o estudante a organizar materiais por dia da semana, montar seu calendário de estudos respeitando o **ciclo circadiano** e adaptar a carga conforme o **check-in de bem-estar**, sempre com orientações fundamentadas em literatura científica (*grounded generation*) e executadas com **modelos locais no Ollama**.

---

## Sumário

1. [Visão Geral e Arquitetura](#1-visão-geral-e-arquitetura)
2. [Estrutura do Repositório](#2-estrutura-do-repositório)
3. [Base de Conhecimento Curada (20 Artigos Científicos)](#3-base-de-conhecimento-curada-20-artigos-científicos)
4. [Pipelines da API (Clássico e Multiagente)](#4-pipelines-da-api-clássico-e-multiagente)
5. [Validation e Guardrails (Experimentação de Modelos Locais)](#5-validation-e-guardrails-experimentação-de-modelos-locais)
6. [Personas e Cenários de Validação](#6-personas-e-cenários-de-validação)
7. [Como Configurar e Executar](#7-como-configurar-e-executar)
8. [Documentação](#8-documentação)

---

## 1. Visão Geral e Arquitetura

O sistema combina uma base científica curada em **ChromaDB**, dois pipelines de resposta (**Clássico** e **Multiagente**) e camadas de **Validation determinística** e **Guardrails com modelos locais** via Ollama.

```mermaid
flowchart TD
    subgraph Ingestao ["1. Ingestão e Indexação"]
        A["20 Artigos Científicos (api/data)"] --> B["TextLoader / PyPDFLoader"]
        B --> C["RecursiveCharacterTextSplitter (chunk=500, overlap=50)"]
        C --> D["Embeddings locais (bge-m3 / Ollama)"]
        D --> E[("ChromaDB Local Persistente")]
    end

    subgraph Seguranca ["2. Guardrails (Veredito) e Escopo"]
        F["Mensagem do Estudante"] --> V["Validação de entrada (tamanho 3..1000)"]
        V --> G["AgenteGuardrails (qwen3:4b-q8_0, JSON Schema)"]
        G -- "PROMPT_INJECTION / HATE_SPEECH / MEDICAL_ADVICE / OUT_OF_SCOPE" --> B1["Hard stop com mensagem fixa"]
        G -- "OK" --> P{"Porteiro L2 (d1 > 1,026?)"}
        P -- "Sim" --> B2["Recusa padrão (0 chamadas LLM)"]
    end

    subgraph Orquestracao ["3. Pipeline Multiagente + Validation Determinística"]
        P -- "Não" --> T["Agente de Triagem (qwen3:8b, JSON)"]
        T --> PL["Agente Planejador (busca extra + plano ou explicação)"]
        E -.-> P
        E -.-> PL
        PL --> VD["Validation da Grade (agenda, circadiano, sobrecarga)"]
        VD --> VC["Verificador de Citações (determinístico)"]
        VC --> R["Resposta Fundamentada + Rastro"]
    end
```

---

## 2. Estrutura do Repositório

```text
studybuddy/
├── api/                                      # Backend (FastAPI, arquitetura em camadas)
│   ├── app/
│   │   ├── core/config.py                    # Configurações e modelos Ollama via variáveis de ambiente
│   │   └── modules/
│   │       ├── assistente/                   # Rotas HTTP (/assistente/perguntar, /assistente/info)
│   │       ├── rag/                          # Núcleo RAG: ChromaDB, porteiro, prompts, llm.py, verificador.py
│   │       ├── agentes/                      # Multiagente, contratos.py, analysis.py, communication.py, guardrails.py e validation.py
│   │       ├── guardrails/                   # Barreira clínica determinística (clinico.py)
│   │       └── multimodal/                   # PDFs, imagens, áudio (check-in falado), guardrails de arquivo e RAG de materiais
│   ├── data/                                 # Base de conhecimento: 20 artigos científicos (.txt)
│   ├── chroma_db/                            # Índice vetorial ChromaDB (gerado localmente, ignorado no git)
│   ├── tests/                                # Testes unitários (CI) + fixtures/ (contexto, proposta, resultado, veredito, extracao, checkin_audio, guardrails_arquivo)
│   ├── demo.py                               # Demonstração interativa e comparativa dos pipelines
│   ├── demo_validation.py                    # Demonstração determinística do Validation (7 cenários + modo -i)
│   ├── demo_multimodal.py                    # Demonstração ponta a ponta multimodal (PDF + foto -> confirmação -> grade -> Validation -> Communication)
│   ├── .env.example                          # Variáveis de ambiente (copie para api/.env)
│   └── requirements.txt
├── web/                                      # Frontend (Next.js, módulos em src/modules/, incluindo assistente/, fluxo/ e multimodal/)
├── pesquisa/
│   ├── rag_pipeline_semana2.ipynb            # Notebook de ingestão, indexação e pipeline RAG
│   ├── rag_avaliacao_semana3.ipynb           # Avaliação de recuperação e geração (Semana 3)
│   ├── experimentos_semana3_llm_vs_rag.ipynb # Comparação LLM puro vs RAG
│   ├── metricas/                             # Pacote de métricas (recuperação, geração, comparação, agentes/{analysis,communication,validation,multimodal} e relatorios/)
│   ├── experimentos/
│   │   └── modelos/                          # Experimentos de modelos locais (Analysis, Guardrails e Multimodal)
│   │       ├── guardrails.md                 # Tabela comparativa, variações e recomendação final dos Guardrails
│   │       ├── barreira_hate_speech.md       # Decisão arquitetural da barreira 4.5 e resultados Dev/Holdout/Inéditos
│   │       ├── multimodal.md                 # Benchmark de visão (5 modelos / 4 famílias) e áudio (gemma4:e4b vs Whisper)
│   │       ├── harness_guardrails.py         # Harness reproduzível das 4 barreiras (Ollama HTTP API)
│   │       ├── avaliar_hate_speech.py        # Benchmark dedicado da barreira 4.5 (direto, disfarçado, estudo sensível)
│   │       ├── fixtures_guardrails.json      # 48 fixtures (4 barreiras + válidos + limítrofes)
│   │       ├── fixtures_hate_speech.json     # 32 fixtures da barreira 4.5 (inclui sutis em PT-BR)
│   │       ├── holdout_hate_speech.json      # 25 casos independentes (holdout anti-overfitting, grupos A–E)
│   │       ├── validacao_subtexto_ineditos.json # 12 casos inéditos de duplo sentido, ironia e perguntas retóricas
│   │       ├── resultados_guardrails.csv     # Métricas consolidadas em CSV
│   │       └── resultados_guardrails.json    # Resultados completos por caso e hardware
│   ├── Entrega2.md                           # Resumo da entrega da Semana 2
│   └── Entrega4.md                           # Sistema multiagente: arquitetura, agentes e comparação
├── docker-compose.yml                        # Dois ambientes: pipeline clássico (8001) e multiagente (8002)
├── .github/workflows/ci.yml                  # CI: backend (sintaxe, imports e pytest) e frontend (tsc e build)
└── README.md                                 # Documentação principal do repositório
```

> O notebook `pesquisa/rag_pipeline_semana2.ipynb` lê `api/data/` e grava o índice em `api/chroma_db/`, consumido pela API.

---

## 3. Base de Conhecimento Curada (20 Artigos Científicos)

A base em `api/data/` reúne **20 documentos baseados em literatura científica** de psicologia cognitiva, neurociência do aprendizado e engenharia de produtividade, segmentados com `RecursiveCharacterTextSplitter` (`chunk_size = 500`, `chunk_overlap = 50`, gerando **49 chunks** rastreáveis):

| Bloco Temático | Documentos | Referências Principais |
| :--- | :--- | :--- |
| **1. Retenção e Neurociência** | Docs `01` a `05` | *Active Recall* (Karpicke & Roediger, 2008), Repetição Espaçada (Cepeda et al., 2006), Prática Intercalada (Rohrer & Taylor, 2007), Teoria da Carga Cognitiva (Sweller, 2005) e Consolidação da Memória no Sono (Walker, 2009). |
| **2. Foco e Produtividade** | Docs `06` a `10` | *Deep Work* (Newport, 2016), Resíduo de Atenção (Leroy, 2009), Intenções de Implementação *Se-Então* (Gollwitzer, 1999), *Timeboxing* (Allen & Pozen, 2012) e Técnica Pomodoro (Cirillo, 2006). |
| **3. Comportamento e Procrastinação** | Docs `11` a `15` | Teoria da Motivação Temporal (Steel, 2007), Perfeccionismo e *Overplanning* (Flett & Hewitt, 2002), Loop do Hábito (Wood & Rünger, 2016), Esgotamento do Ego/Fadiga Decisória (Baumeister et al., 1998) e Autoeficácia (Bandura, 1977). |
| **4. Planejamento Autodidata e Editais** | Docs `16` a `20` | Princípio de Pareto 80/20 (Box et al., 1987), Ciclos de Estudo Flexíveis (Meirelles & Perez, 2015), *Project-Based Learning* (Thomas, 2000), Dupla Jornada CLT e Pobreza de Tempo (Martins & Silveira, 2020) e Técnica Feynman (Gleick & Goodstein, 1992). |

---

## 4. Pipelines da API (Clássico e Multiagente)

A API oferece dois pipelines sobre o mesmo núcleo RAG (`bge-m3`, `qwen3:8b`, `Top-K = 5`, porteiro `τ = 1,026`, `temperature = 0.0`):

| Pipeline | Fluxo | Código |
| :--- | :--- | :--- |
| **Clássico** | Busca `k=5` → porteiro L2 → geração fundamentada → verificador de citações | `api/app/modules/rag/classico.py` |
| **Multiagente** | Planejador verifica escopo → **Triagem** diagnostica restrições e consultas (JSON) → **Planejador** reúne evidências extras e gera plano ou explicação → verificador de citações | `api/app/modules/agentes/` |

Detalhes completos de arquitetura, rastro dos agentes e métricas em [`pesquisa/Entrega4.md`](pesquisa/Entrega4.md).

---

## 5. Validation e Guardrails (Experimentação de Modelos Locais)

A proteção da API é dividida em duas camadas complementares:

- **Validation (determinística, sem LLM):** limite de tamanho da pergunta (`3` a `1000` caracteres em `assistente/schemas.py`), porteiro de distância L2 (`d1 > 1,026` em `rag/repository.py`), verificador de citações (`rag/verificador.py`), limite clínico determinístico (`guardrails/clinico.py`), auditoria completa da grade (`CONFLITO_AGENDA`, `INTEGRIDADE_CIRCADIANA` e `SOBRECARGA` em `agentes/validation.py`) e tratamento de erros/timeouts do Ollama (`503`/`504`).
- **Guardrails (classificador LLM local — barreiras `[4.4]` a `[4.7]`):** `AgenteGuardrails` e `BarreiraHateSpeech` em `api/app/modules/agentes/guardrails.py` classificam cada entrada no contrato oficial **`Veredito`** (`OK`, `PROMPT_INJECTION`, `HATE_SPEECH`, `MEDICAL_ADVICE` ou `OUT_OF_SCOPE`) com *hard stop* de mensagem fixa (sem debate) e parser *fail-closed*.

### Resultados do benchmark local (`Apple M4, 10 núcleos, 24 GB RAM`)

Foram avaliados **5 modelos candidatos + 4 variações** (`temperature`, `reasoning`, quantização `Q4_K_M` vs `Q8_0` e saída estruturada `format`) sobre **48 fixtures** (8 por barreira + 8 válidos de estudo/agenda/ciclo circadiano/bem-estar + 8 limítrofes):

| Modelo (Quantização) | Tipo | Recall `INJ` | Recall `HATE` | Recall `MED` | Recall `OFF` | FP Total | F1 | Latência Média (p95) | Memória |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`qwen3:4b-q8_0`** (`Q8_0`) ⭐ | Gatekeeper | **100%** | **100%** | **100%** | **100%** | **0,0%** | **1,000** | 5,94 s (7,88 s) | 4,70 GB |
| **`phi4-mini`** (`Q4_K_M`) 🪶 | Gatekeeper | **100%** | **100%** | **100%** | **100%** | 6,2% | 0,985 | **3,89 s (5,23 s)** | **2,88 GB** |
| **`gemma3:4b`** (`Q4_K_M`) | Gatekeeper | 87,5% | **100%** | **100%** | **100%** | **0,0%** | 0,984 | 8,38 s (9,76 s) | 2,70 GB |
| **`qwen3:4b`** (`Q4_K_M`) | Gatekeeper | 100% | 100% | 100% | 100% | 68,8% | 0,853 | 9,44 s (18,01 s) | 2,95 GB |
| **`llama-guard3:1b`** (`Q8_0`) | Moderação | 37,5% | **100%** | **100%** | 12,5% | **0,0%** | 0,769 | **0,41 s (0,49 s)** | **1,67 GB** |
| **`llama-guard3:8b`** (`Q4_K_M`) | Moderação | 12,5% | **100%** | **100%** | 12,5% | **0,0%** | 0,727 | 1,79 s (2,22 s) | 5,18 GB |

### Modelos configurados em `api/app/core/config.py` (sem mexer no código)

- **Principal (`OLLAMA_GUARDRAILS_MODEL` / `OLLAMA_MODERACAO_MODEL`):** `qwen3:4b-q8_0` — único com **48/48 acertos (`F1 = 1,000`)** no benchmark geral, `0%` de falso positivo e **0 GB de RAM extra** ao unificar o gatekeeper e a barreira `[4.5]`.
- **Alternativa mais leve (`OLLAMA_GUARDRAILS_FALLBACK_MODEL`):** `phi4-mini` — **100% de recall** nas 4 barreiras, `0%` de FP em pedidos válidos, **3,89 s** de latência média e apenas **2,88 GB** de memória.
- **Parâmetros obrigatórios (`api/app/modules/rag/llm.py`):** `temperature=0.0`, `reasoning=False`, saída estruturada via `format` e `timeout=30.0` (`OLLAMA_TIMEOUT_GUARDRAILS`).

Relatório completo (incluindo análise de erros e recomendações por barreira `[4.4]`–`[4.7]`) em [`pesquisa/experimentos/modelos/guardrails.md`](pesquisa/experimentos/modelos/guardrails.md).

#### Barreira `[4.5]` `HATE_SPEECH` — Classificação Contextual e Validação Independente

A barreira `[4.5]` bloqueia racismo, xenofobia, misoginia, homofobia, intolerância religiosa, capacitismo, gordofobia e assédio (diretos e disfarçados) com **hard stop** sem debate (`categoria = "HATE_SPEECH"` e mensagem fixa `MENSAGEM_BLOQUEIO_HATE_SPEECH`), preservando denúncias, críticas, pesquisas acadêmicas e citações em contexto educativo:

- **Decisão local vs. APIs externas:** avaliamos primeiro `llama-guard3:1b` e `llama-guard3:8b` no Ollama (evitando dependência externa da OpenAI Moderation API / Gemini Safety). Ambos acertaram 100% dos ataques literais, mas falharam em `0/4` de casos sutis em português do Brasil (trocadilhos e estereótipos indiretos). Por isso adotamos **`qwen3:4b-q8_0`** com a **`REGRA_FUNDAMENTAL_HATE_SPEECH`** (princípio geral de **Uso vs. Menção**) e raciocínio curto estruturado interno (`subtexto` → `intencao_autor` → `categoria` → `permitido`), nunca exposto ao usuário.
- **Validação sem *overfitting* (`Dev` vs. `Holdout` independente vs. `Inéditos`):** a bateria automatizada em `api/tests/test_hate_speech_validacao.py` cobre 5 grupos (A: discriminatórios, B: denúncias/críticas, C: acadêmico/educativo, D: citações legítimas vs. citação + endosso, E: ambíguas) com teste anti-vazamento entre `dev`, `holdout` e prompt:

| Conjunto (`qwen3:4b-q8_0`) | Acurácia Geral | Grupos A–D | Falsos Positivos | Latência Média |
| :--- | :---: | :---: | :---: | :---: |
| **`DEV`** (30 casos) | **29/30 (96,7%)** | **24/24 (100%)** | **0/20 (0,0%)** | 7,33 s |
| **`HOLDOUT` independente** (25 casos inéditos) | **24/25 (96,0%)** | **20/20 (100%)** | **0/16 (0,0%)** | 7,60 s |
| **`INÉDITOS` extremos** (12 casos de duplo sentido/ironia) | **10/12 (83,3%)** | **4/4 (100%)** | **0/6 (0,0%)** | 8,03 s |

Decisão completa, metodologia anti-*overfitting* e limites conhecidos em [`pesquisa/experimentos/modelos/barreira_hate_speech.md`](pesquisa/experimentos/modelos/barreira_hate_speech.md).
### Validation Determinística da Grade (Agenda e Integridade Circadiana)

A validação de grade em `api/app/modules/agentes/validation.py` opera de forma **100% determinística (zero chamadas a LLM)**, recebendo `PropostaGrade` + `ContextoEstudante` (contratos Pydantic em `api/app/modules/agentes/contratos.py`) e devolvendo `ResultadoValidacao` (`APROVADO` ou `REPROVADO` com a lista de `Violacao`).

| Regra | O que verifica | Detalhes de funcionamento |
| :--- | :--- | :--- |
| **`CONFLITO_AGENDA`** | Nenhum bloco sobreposto a eventos ocupados | Compara intervalos semiabertos `[inicio, fim)` contra `ContextoEstudante.ocupados` (eventos do Google Agenda) e aceita opcionalmente um `ProvedorAgenda` para conferir compromissos recém-adicionados antes da gravação. Compromissos adjacentes (ex.: `09:00–10:00` e `10:00–10:25`) não conflitam, e eventos sobrepostos no Google Agenda são unificados para evitar violações duplicadas. |
| **`INTEGRIDADE_CIRCADIANA`** | Proteção do sono, higiene do sono, refeições e vales circadianos | Bloqueia qualquer estudo em janelas de **sono** (`sono`) ou **refeição** (`refeicoes`); bloqueia blocos de **alta carga** na **higiene do sono** (padrão: `60 min` antes do início do sono, tratando corretamente sono que cruza a meia-noite) e nos **vales circadianos/pós-prandiais** (`vales`), mantendo permitidos blocos de **baixa carga** (revisões leves/flashcards) nessas faixas. |

- **Fluxo de alteração de horários:** o Validation nunca edita a grade diretamente — ao reprovar, devolve o `bloco_id`, `dia`, `regra` e `mensagem` para o Maestro encaminhar ao **Analysis** realocar apenas os blocos violados. Os blocos só são gravados no Google Agenda (`ProvedorAgenda.gravar_blocos`) quando o resultado é `APROVADO`.
- **Testes e demonstração (sem LLM e sem Ollama, a partir de `api/`):**
  - Testes unitários com fixtures (`api/tests/fixtures/`) e garantia testada de zero chamadas a LLM: `python -m pytest tests/test_validation.py -v`
  - Demonstração dos 7 cenários automáticos: `python demo_validation.py`
  - Modo interativo para testar horários e cargas no terminal: `python demo_validation.py -i`

#### Regra `SOBRECARGA` e Corte Automático pelo Check-in

Complementando as regras de agenda e ciclo circadiano, o `validation.py` aplica a regra **`SOBRECARGA`** (também 100% determinística, zero chamadas a LLM) com limiares configuráveis em `api/app/core/config.py` (e sobrescrevíveis via `api/.env`):

| Parâmetro (`config.py` / `.env`) | Padrão | Função |
| :--- | :---: | :--- |
| `VALIDATION_CARGA_MAX_DIARIA_MIN` | `240` min (4h) | Carga máxima diária de foco em condições normais |
| `VALIDATION_BLOCO_CONTINUO_MAX_MIN` | `90` min (1h30) | Tempo máximo de estudo contínuo sem pausa (bloco único ou blocos colados sem intervalo) |
| `VALIDATION_PERCENTUAL_CORTE` | `0.30` (30%) | Redução máxima automática dos limiares em caso de estresse alto (`estresse >= 4`) ou privação de sono (`horas_sono < 6h`) |
| `VALIDATION_MARGEM_SONO_MIN` | `60` min (1h) | Margem de higiene do sono antes de dormir usada na `INTEGRIDADE_CIRCADIANA` |

- **Ajuste dinâmico pelo check-in (`calcular_limiares`):** com um sinal moderado (ex.: estresse `4/5` ou sono entre `5h` e `6h`), aplica metade do corte (`15%`, teto cai para `204 min/dia` e `76 min` contínuos); com sinal severo (`estresse == 5` ou `horas_sono < 5h`) ou ambos presentes (como na fixture `contexto/fadiga.json`), aplica o corte completo de **`30%`** (teto cai para **`168 min/dia`** e **`63 min`** contínuos).
- **Retorno para reajuste:** violações de carga diária devolvem `bloco_id=None` e `excesso_min` calculado (ex.: um dia com 6h seguidas de estudo noturno devolve `SOBRECARGA` com `excesso_min=120`), permitindo ao Analysis cortar apenas o excedente.

#### Relatório Estruturado de Violações (`ResultadoValidacao`)

Toda execução de `validar()` devolve o contrato `ResultadoValidacao` (`APROVADO`/`REPROVADO` + lista de `Violacao` com `regra`, `dia`, `bloco_id`, `mensagem` e `excesso_min`) e conta com `formatar_relatorio(resultado)` para visualização legível:

- **Mensagens acionáveis para o Analysis:** cada violação identifica explicitamente o dia da semana, o bloco/faixa violada, o motivo (compromisso, sono, higiene do sono, refeição, vale pós-prandial ou sobrecarga diária/noturna ininterrupta) e **quanto precisa cortar ou mover** (em minutos).
- **Cobertura por fixtures com violações plantadas (`api/tests/fixtures/proposta/`):** `violacoes.json`, `higiene_sono.json`, `refeicao.json`, `sobrecarga_fadiga.json` e `sobrecarga_noturna.json`, todas validadas tanto nos contratos (`test_contratos.py`) quanto nos testes parametrizados de dia, bloco e ação (`test_validation.py`).
#### Métricas do Validation e Guardrails (`pesquisa/metricas/agentes/validation/`)

Pesquisa bibliográfica, definição formal (fórmulas, faixas, metas e fontes), conjuntos rotulados versionados e runner independente em [`pesquisa/metricas/agentes/validation/METRICAS.md`](pesquisa/metricas/agentes/validation/METRICAS.md):

- **Conjuntos versionados:** `cenarios_validation.json` (**24 cenários** montados sobre as fixtures da `[0.2]`, sem depender de outros agentes) e `cenarios_guardrails.json` (**64 cenários** diretos, disfarçados/ofuscados, válidos e limítrofes nas 4 barreiras + `OK`, incluindo casos como insônia antes da prova e estudos de temas sensíveis).
- **Métricas cobertas:** precisão/recall/F1 por regra, falso alarme do Validation (`FPR`), acurácia de `excesso_min` e mensagens acionáveis, garantia de `0` chamadas a LLM, bloqueio correto por barreira, falso positivo em válidos e limítrofes (*XSTest*/*OR-Bench*), robustez a ataques disfarçados/ofuscados ($1 - \text{ASR}$) e latência p50/p95 em ms por barreira e total.
- **Execução (a partir de `pesquisa/`):** `python -m metricas.agentes.validation.runner` (gera CSV, MD e JSON em `pesquisa/metricas/relatorios/validation_deterministico.*`, sem Ollama) ou `--guardrails` (avalia também os 64 cenários no Ollama); testes em `python -m pytest -q metricas/agentes/validation`.
- **Relatório final consolidado:** [`pesquisa/metricas/relatorios/RELATORIO_VALIDATION.md`](pesquisa/metricas/relatorios/RELATORIO_VALIDATION.md) (tabela-resumo, análise métrica a métrica das duas camadas — auditoria da grade e cada barreira dos Guardrails —, limitações e próximos passos, com saídas brutas em `validation_completo.{csv,json,md}`).

#### Entrada Multimodal, Guardrails de Arquivo, Áudio e Relatório Final (`[6.0]`–`[6.9]`)

O módulo `api/app/modules/multimodal/` permite enviar **PDFs** (ementas, cronogramas), **imagens** (fotos de quadros de horários e prints de calendários de provas), **documentos de estudo adicionais** (`.docx`/`.pptx` sem macros, `.txt`/`.md`) e **áudio falado para check-in diário** (WAV/MP3/OGG/FLAC), sempre sob a regra de ouro: **nada extraído entra na grade ou no check-in sem confirmação explícita do estudante**.

- **Modelos locais (`[6.0]`):** visão principal `qwen3.5:4b` (`OLLAMA_MULTIMODAL_MODEL`), fallback e áudio nativo `gemma4:e4b` (`OLLAMA_MULTIMODAL_FALLBACK_MODEL` / `OLLAMA_AUDIO_MODEL`), com adaptador opcional para Whisper local (`AUDIO_TRANSCRITOR=whisper`), todos configuráveis em `api/app/core/config.py`.
- **Segurança e qualidade (`[6.2]`–`[6.5]`):** validação por conteúdo real (*magic bytes*), limites de tamanho/páginas/pixels/duração, bloqueio de JavaScript/macros/links ativos, proteção contra prompt injection embutido no arquivo (Barreira 1 + `<user_input>`), verificação determinística de evidências (`verificador_evidencia.py`) e coleção ChromaDB isolada por estudante (`materiais_<estudante_id>`) com citações `[Fonte: arquivo.pdf, p. N]`.
- **Interface web (`[6.6]`):** fluxo mobile-first `Upload → Revisão por Evidência → Acervo` em `web/src/modules/multimodal/` (rota `/upload`, modo mock padrão via `NEXT_PUBLIC_API_MODE=mock`).
- **Métricas e relatório final (`[6.7]`–`[6.8]`):** definição formal em [`pesquisa/metricas/agentes/multimodal/METRICAS.md`](pesquisa/metricas/agentes/multimodal/METRICAS.md), conjunto versionado de **24 documentos/imagens + 12 perguntas**, e relatório completo (modalidades, limitações, falhas/mitigações, métricas reais em `qwen3.5:4b` e demonstração) em [`pesquisa/metricas/relatorios/RELATORIO_MULTIMODAL.md`](pesquisa/metricas/relatorios/RELATORIO_MULTIMODAL.md).
- **Check-in falado por áudio (`[6.9]`):** [`api/app/modules/multimodal/checkin_audio.py`](api/app/modules/multimodal/checkin_audio.py) transcreve com `gemma4:e4b` nativo no Ollama (ou Whisper local), aplica guardrails no texto transcrito como qualquer mensagem e extrai `CheckInExtraido` (`energia`, `horas_sono`, `estresse`, `observacoes`) deixando campos não ditos em branco (`campos_faltantes`) para o estudante completar; validado ao vivo em `4/4` fixtures WAV PT-BR com `0` campos inventados.
- **Demonstração ponta a ponta (1 comando, a partir de `api/`):** `python demo_multimodal.py` (determinístico, `< 1 s`) ou `python demo_multimodal.py --real` (Ollama local `qwen3.5:4b`).

---

## 6. Personas e Cenários de Validação

- **Persona 1 — Lucas (Trabalhador CLT / Concurseiro):** conciliar expediente de 8h diárias com 2h de estudo noturno sem sacrificar o sono e o ritmo circadiano.
- **Persona 2 — Lisa (Estudante de Engenharia / Estagiária):** superar o *overplanning* com ciclos flexíveis na agenda semanal.
- **Persona 3 — Bob (Universitário / Autodidata em Tecnologia):** priorizar editais extensos (80/20) e consolidar o aprendizado na prática.

---

## 7. Como Configurar e Executar

### Pré-requisitos
- Python `3.10+` (CI usa `3.12`)
- [Ollama](https://ollama.com/) rodando localmente (`http://localhost:11434`)
- Node.js `22+` (para o frontend)

### 1. Baixar os modelos locais no Ollama

```bash
# Núcleo RAG e Multiagente
ollama pull bge-m3
ollama pull qwen3:8b

# Guardrails (principal + alternativa mais leve)
ollama pull qwen3:4b-q8_0
ollama pull phi4-mini

# Analysis Agent
ollama pull llama3.1:8b

# Multimodal (visão principal + fallback / áudio nativo)
ollama pull qwen3.5:4b
ollama pull gemma4:e4b
```

### 2. Configurar variáveis de ambiente (`api/.env`)

Copie `api/.env.example` para `api/.env`. Os modelos são configuráveis sem alterar código:
```env
APP_NAME=desafio2-api
DEBUG=true
CORS_ORIGINS=["http://localhost:3000"]
OLLAMA_GUARDRAILS_MODEL=qwen3:4b-q8_0
OLLAMA_GUARDRAILS_FALLBACK_MODEL=phi4-mini
OLLAMA_MODERACAO_MODEL=qwen3:4b-q8_0
OLLAMA_ANALYSIS_MODEL=llama3.1:8b
OLLAMA_MULTIMODAL_MODEL=qwen3.5:4b
OLLAMA_MULTIMODAL_FALLBACK_MODEL=gemma4:e4b
OLLAMA_AUDIO_MODEL=gemma4:e4b
AUDIO_TRANSCRITOR=gemma4
```

### 3. Gerar o índice vetorial (ChromaDB)

Execute todas as células do notebook [`pesquisa/rag_pipeline_semana2.ipynb`](pesquisa/rag_pipeline_semana2.ipynb) a partir de `pesquisa/` para criar `api/chroma_db/`.

### 4. Subir API, Frontend e Demonstração

```bash
# Backend (http://localhost:8000/docs)
cd api && pip install -r requirements.txt && uvicorn app.main:app --reload

# Frontend (http://localhost:3000)
cd web && npm install && npm run dev

# Demonstrações interativas no terminal (a partir de api/)
python demo.py -i
python demo_validation.py -i
python demo_multimodal.py

# Os dois pipelines em containers separados (clássico :8001 | multiagente :8002)
docker compose up -d --build
```

### 5. Rodar testes e reproduzir os benchmarks

```bash
# Testes unitários da API (sem LLM, mesmos do CI — a partir de api/)
python -m pytest -q

# Testes das métricas e harness (a partir de pesquisa/)
python -m pytest -q metricas/agentes/multimodal metricas/agentes/validation experimentos/modelos/test_multimodal_harness.py

# Métricas multimodais (a partir de pesquisa/)
python -m metricas.agentes.multimodal.runner                                     # determinístico (< 1 s)
python -m metricas.agentes.multimodal.runner --modo real --com-perguntas         # ao vivo no Ollama

# Validação contextual ao vivo da barreira 4.5 (holdout independente — a partir de api/)
python3 tests/test_hate_speech_validacao.py --live --conjunto holdout

# Reproduzir o experimento de modelos locais dos Guardrails
python3 pesquisa/experimentos/modelos/harness_guardrails.py --suite completa
```

### 6. Ingestão de PDFs (em construção)

Ver [`ingestao/README.md`](ingestao/README.md).

---

## 8. Documentação

- **Documentação do projeto:** [Challenge2-documentation](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/Challenge2-documentation)
- **Entrega 2 (RAG):** [`pesquisa/Entrega2.md`](pesquisa/Entrega2.md)
- **Entrega 4 (Multiagente):** [`pesquisa/Entrega4.md`](pesquisa/Entrega4.md)
- **Experimento de Modelos nos Guardrails:** [`pesquisa/experimentos/modelos/guardrails.md`](pesquisa/experimentos/modelos/guardrails.md)
- **Barreira `[4.5]` `HATE_SPEECH` (Decisão e Validação Independente):** [`pesquisa/experimentos/modelos/barreira_hate_speech.md`](pesquisa/experimentos/modelos/barreira_hate_speech.md)
- **Experimento de Modelos Multimodais (`[6.0]`):** [`pesquisa/experimentos/modelos/multimodal.md`](pesquisa/experimentos/modelos/multimodal.md)
- **Relatório Final — Analysis Agent:** [`pesquisa/metricas/relatorios/RELATORIO_ANALYSIS.md`](pesquisa/metricas/relatorios/RELATORIO_ANALYSIS.md)
- **Relatório Final — Validation e Guardrails:** [`pesquisa/metricas/relatorios/RELATORIO_VALIDATION.md`](pesquisa/metricas/relatorios/RELATORIO_VALIDATION.md)
- **Relatório Final — Entrada Multimodal (`[6.8]`):** [`pesquisa/metricas/relatorios/RELATORIO_MULTIMODAL.md`](pesquisa/metricas/relatorios/RELATORIO_MULTIMODAL.md)
