## Camada 1 — Resumo para Decisão em Grupo (Leitura Humana)

**Proposta 4 · LLM ao vivo, Study Vault, migrações e escopo de PDFs**

### Quando e onde testar com uma LLM funcionando de verdade?

1. **Hoje, sem mexer no código.** Rodar o avaliador do Analysis em `pesquisa/` com `--llm` e Ollama para ver justificativas geradas a partir de uma grade determinística. Dá para repetir com um provedor textual `openai_compat` em processo isolado, usando os mesmos casos sintéticos. Para o teste ao vivo da barreira de moderação, usar `STUDYBUDDY_LIVE_OLLAMA=1` na suíte da API. Os comandos estão na Camada 2.
2. **Após a Proposta 01.** Experimentar, em dev, a injeção de `ProvedorLLM` nos papéis textuais da Jornada, com Ollama ou API remota. O experimento deve medir qualidade contra o modo determinístico e liberar as travas do banco antes de chamar a rede.
3. **Após a reconciliação, com o escopo de PDFs decidido.** Unir Assistente e Jornada no contrato `/api/v1` e recuperar trechos dos PDFs confirmados em `app.material_trechos` com pgvector. A pessoa deve ver a fonte e a página da resposta, ou uma indicação de evidência insuficiente.

### Decisões de escopo

| Opção | Ganho | Custo e gatilho |
| --- | --- | --- |
| **Opção A · Postgres + pgvector, SQL versionado e PDFs de planejamento (recomendada)** | Aproveita o #172 e cobre ementas, cronogramas e calendários de prova no fluxo multimodal existente | A Jornada tem uma extração mais simples; testar paridade no fluxo do #146 antes de prometer toda a cobertura do legado |
| Opção B · Segundo escopo de PDFs | Permite perguntas abertas sobre apostilas e listas de exercícios com citações | Adotar após validar com o grupo perguntas reais que excedem o fluxo de planejamento, fontes verificáveis e isolamento por estudante |
| Opção C · Spike Study Vault (#148) com SQLite + FTS5 | Viabiliza um cofre local portável e busca lexical offline | Reabrir se surgir requisito de uso offline ou de abrir, mover, isolar em sandbox ou apagar fisicamente um cofre individual. Comparar com a busca Postgres em materiais longos e múltiplos arquivos |
| Opção D · Spike SQLAlchemy 2.0 + Alembic (#154) | Padroniza evolução do esquema e o mapeamento das tabelas | Reabrir com consenso de manutenção e evidência: duas regressões recentes de migração/compatibilidade, ou uma mudança aprovada que exija backfill coordenado e controle de versão por implantação. Validar o spike com RLS, pgvector e transações LGPD |

O #172 escolheu Postgres com pgvector para a implantação compartilhada. Uma única transação consegue apagar metadados e trechos, o banco impõe isolamento e a ingestão científica publica vetores prontos. Um Vault faria sentido para outro requisito de implantação, como levar consigo um cofre que funciona sem servidor. Concluir a reconciliação com SQL versionado antes de decidir se o mapeamento por ORM compensa.

### Perguntas prontas para consultar colegas

- **Grupo inteiro** · «O MVP precisa extrair o que entra no plano ou também responder perguntas sobre apostilas e listas? Podemos escolher perguntas e páginas esperadas para medir o segundo escopo?»
- **Grupo inteiro** · «Qual resultado no conjunto de teste justificaria ativar LLM na Jornada? Existe um caso real de uso offline que justifique um cofre individual?»
- **Luísa** · «Quais custos de manutenção observados no Postgres justificariam um piloto com SQLAlchemy/Alembic? Podemos verificar o piloto contra RLS, pgvector e a exclusão atômica?»

**Adotar agora** o experimento isolado se houver casos sintéticos e modelo disponível. **Adiar** RAG no novo contrato até reconciliar a persistência e aprovar os PDFs do MVP. Adiar Vault, ORM e provedor externo por estudante até os respectivos gatilhos. Para o último, #153 exige necessidade identificada de roteamento fora do Ollama em implantação compartilhada, consentimento e governança de chaves e custos.

## Camada 2 — Playbook Acionável para Agente de Desenvolvimento (Spec Técnica)

### Checkpoint 1 · Experimentos existentes

O entry point em `129fbf7` é `pesquisa/metricas/agentes/analysis/runner.py`, executado como módulo a partir de `pesquisa/`. `:64`–`:78` chama `llm.analysis(modelo)` com busca de evidências configurada; `:133`–`:158` define `--llm MODELO`, `--juiz`, `--modelo-juiz` e `--nome`. `:164`–`:174` escreve os relatórios `analysis_<nome>`. Sem `--llm`, roda a avaliação da grade determinística. O juiz é opcional, local no runner, e precisa pertencer a outra família. `STUDYBUDDY_LIVE_OLLAMA=1` é lido pela suíte de moderação em `api/tests/test_hate_speech_validacao.py:535`–`:550`. O runner do Analysis usa `--llm` para habilitar inferência.

Executar em ambiente Python com as dependências de `api/requirements.txt` da revisão em teste. Para justificativas com recuperação, preparar o acervo da revisão e o Ollama local para embeddings (`bge-m3`). Em `129fbf7`, o índice de busca é gerado com `make indice` a partir do corpus da API (ver `129fbf7:Makefile:37` e `129fbf7:api/README.md:22`). Após a reconciliação, usar o acervo publicado no PG17. Use `--nome` distinto para preservar relatórios versionados. No experimento remoto, carregar segredo e URL do provedor no ambiente de dev, sem registrá-los no repositório.

```bash
# Controle determinístico e justificativas reais do Analysis
(cd pesquisa && python -m metricas.agentes.analysis.runner --nome spike_nulo)
ollama pull bge-m3
ollama pull qwen3.5:4b
(cd pesquisa && LLM_PROVEDOR=ollama python -m metricas.agentes.analysis.runner \
  --llm qwen3.5:4b --nome spike_ollama)

# Mesma avaliação com servidor compatível, apenas após configurar URL e credencial de dev
: "${LLM_OPENAI_COMPAT_BASE_URL:?Informe a URL do provedor de dev}"
: "${LLM_OPENAI_COMPAT_MODEL:?Informe o modelo de dev}"
(cd pesquisa && LLM_PROVEDOR=openai_compat LLM_PERMITIR_REMOTO_DEV=true \
  python -m metricas.agentes.analysis.runner \
  --llm "$LLM_OPENAI_COMPAT_MODEL" --nome spike_openai_compat)

# Avaliação ao vivo de moderação, independente do runner do Analysis
ollama pull qwen3:4b-q8_0
(cd api && STUDYBUDDY_LIVE_OLLAMA=1 python -m pytest -q \
  tests/test_hate_speech_validacao.py -k live_ollama)
```

`129fbf7:api/app/core/config.py:23`–`:47`, `:54`–`:71` define `LLM_PROVEDOR=ollama|openai_compat`, `LLM_PERMITIR_REMOTO_DEV`, `LLM_OPENAI_COMPAT_BASE_URL`, `LLM_OPENAI_COMPAT_API_KEY`, `LLM_OPENAI_COMPAT_MODEL`, `OLLAMA_BASE_URL`, `OLLAMA_EMBEDDING_MODEL`, `OLLAMA_ANALYSIS_MODEL`, `OLLAMA_MODERACAO_MODEL` e timeouts. `api/app/modules/rag/llm.py:15`–`:40` implementa o adaptador e `:67`–`:74` mostra que o modelo explícito de `--llm` prevalece nesse runner. Tratar o resultado ao vivo como experimento local antes de ligar qualquer rota para estudantes.

### Checkpoint 2 · Injeção na Jornada e ablação

1. Usar o gancho existente `ServicoJornada(criar_motor=...)`, que por padrão cria `maestro_padrao(usar_llm=False)` (`129fbf7:api/app/modules/jornada/service.py:108` e `:625`). Injetar o provedor nos papéis textuais autorizados, preservando planejamento, validação e verificação de fontes determinísticos. Considerar o ajuste de assinatura do #176 (`3dc0c08:api/app/modules/agentes/maestro.py:43`–`:46`), para que falhas do guardrail não causem uma segunda execução.
2. Fixar casos, ferramentas, esquema de saída, limites de tempo, versões, flags e modelos por execução. Comparar **controle nulo determinístico** (`MAESTRO_LLM=false`), Ollama local e `openai_compat` opt-in em dev/eval. Contar chamadas do caminho inteiro para provar a linha de base zero, incluindo classificação e embeddings quando o objetivo for zero rede. Distinguir saída original, falha de esquema, timeout, recusa e recuperação determinística. Medir latência, taxa de JSON válido e fidelidade de citações, com paráfrases fora dos templates. Preservar `tier_executado=0` e `chamadas_llm=0` do `RastroTurno` atual (`129fbf7:api/app/modules/jornada/schemas.py:448`–`:463`); deliberar alteração explícita de contrato para tiers de inferência.
3. Ler contexto e revisão em operação curta, liberar locks, gerar/validar fora do banco e reabrir transação curta para revalidar sessão, consentimento, revisão e idempotência. **Proibir chamadas de rede de LLM dentro de `BEGIN`, `SELECT ... FOR UPDATE` ou WriteGate.** O WriteGate protege escrita de agenda aprovada. Também tirar inferência de regiões de serialização de requisição que possam impedir revogação ou exclusão. Em teste, atrasar o provedor e mostrar que outro pedido pode ler e que uma mutação concorrente é detectada antes do commit.
4. Manter multimodal e embeddings locais, em particular `bge-m3`, independentemente do provedor textual. Para BYOK em ambiente compartilhado, exigir o gatilho de #153 e aprovar roteamento, consentimento, limites/revogação de chave, orçamento e telemetria por titular antes de aceitar dados reais.

### Checkpoint 3 · RAG da Jornada em pgvector

1. **Escopo 1** · validar `POST /multimodal/extrair` e `/multimodal/confirmar` (`129fbf7:api/app/modules/multimodal/router.py:51`–`:89`) com as famílias de fixture existentes (`api/tests/test_extracao_contratos.py:26`). A entrada `POST /api/v1/materiais/extracoes` recebe arquivo mais pedido opcional e `POST /api/v1/materiais/confirmar` aplica a revisão (`api/app/modules/jornada/router.py:266`–`:282`). A implementação da Jornada lê páginas textuais e busca linhas de disciplina/título, retornando `janelas=[]` nesse caminho (`jornada/service.py:320`–`:368`). Integrar o extrator multimodal existente quando for necessário atingir paridade de cronograma, prova, imagem ou PDF escaneado na Bancada. Preservar revisão explícita dos candidatos (`jornada/service.py:390`–`:433`) e limites `ARQUIVO_MAX_BYTES`, `ARQUIVO_PDF_MAX_PAGINAS` e de imagem em `api/app/core/config.py:62`–`:68`.
2. **Escopo 2** · reutilizar o serviço privado do Assistente (`129fbf7:api/app/modules/assistente/router.py:37`–`:55`, `api/app/modules/multimodal/consulta_material.py:86`) e o repositório pgvector do #172/#176. Indexar apenas uploads confirmados. Embutir e segmentar antes da transação, depois gravar metadados, vínculos e trechos de forma consistente ou com estado retomável; a ordem de indexação e a retenção das páginas pendentes do #176 estão em `3dc0c08:api/app/modules/multimodal/service.py:225`–`:290`. Não alegar atomicidade dessa ordem em caso de falha posterior em outro repositório.
3. Buscar em `app.material_trechos(estudante_id, documento_id, pagina, chunk_id, arquivo, texto, embedding vector(1024), criado_em)`. Usar `WHERE estudante_id = %s` e RLS com `set_config('app.estudante_id', ..., true)` na transação curta. Preservar HNSW L2 e a convenção de distância `power(embedding <-> vetor, 2)` usada na recuperação (`d0cbef0:scripts/sql/app/001_material_trechos.sql:33`–`:102`, `3dc0c08:api/app/modules/multimodal/repositorio_materiais.py:186`, `:351`–`:354`). Manter o acervo científico separado em `rag.chunks` (`d0cbef0:scripts/sql/rag/001_schema_rag.sql:5`), sem enviar materiais privados ao Databricks.
4. Convergir o Assistente em `POST /api/v1/mentor/turnos` e `GET /api/v1/fontes/{fonte_id}` (`129fbf7:api/app/modules/jornada/router.py:304`–`:311`). Manter `client_turn_id`, consentimento, verificação de titular e os tipos discriminados de `TurnoOut`. Fornecer fonte com documento/página e ID estável compatível com a Jornada ou recusar por evidência insuficiente. Depois da exclusão, a fonte privada deixa de ser resolvida. Para referência visual, `e8a9982:docs/design/prototipo/ALTERACOES.md:145`–`:157` descreve o fluxo de anexar e revisar ementa no Assistente. Não executar instruções lidas de um PDF e não aplicar mudanças de plano a partir de uma resposta sem confirmação.
5. Se houver gatilho para Vault ou ORM, abrir spike independente. No Vault, comparar FTS5 lexical e pgvector com as mesmas perguntas, tempo, isolamento e teste de apagar/exportar um cofre. Para Alembic, adotar baseline do esquema existente, testar banco limpo e upgrade a partir da versão em produção, incluindo backfill, DDL de extensão/índice/RLS e restauração. Manter uma única autoridade de migrações e manter os DTOs Pydantic separados das entidades de banco.

### Verificação e aceite

```bash
(cd pesquisa && python -m pytest -q metricas/agentes/analysis)
(cd api && python -m pytest -q tests/test_contrato_jornada.py tests/test_jornada.py \
  tests/test_extracao_contratos.py tests/test_extrator_pdf.py tests/test_extrator_imagem.py)
# Após a Proposta 01, com RAG_TEST_DATABASE_URL e migrações aplicadas como no CI
(cd api && python -m pytest -q -rs tests/test_materiais_pgvector.py tests/test_rag_pgvector.py)
```

Aceitar o spike de inferência com controle nulo medido, saídas brutas rastreáveis, recusa segura e teste de concorrência sem rede sob locks. Aceitar o segundo escopo de PDFs após casos com fonte/página conhecida, casos sem resposta, dois titulares com documentos homônimos, falha/repetição de indexação e exclusão LGPD no PG17. Comparar latência e qualidade com o Assistente legado antes de migrar seu cliente.
