## Camada 1 — Resumo para Decisão em Grupo (Leitura Humana)

**Proposta 5 · Ocupação da agenda (#174) e retirada de rotas legadas (#173)**

**O corte de 75% é uma meta do relatório de avaliação.** O planejador usa as janelas disponíveis depois de retirar sono, refeições e outros bloqueios e aplica as regras de carga e pausa. No cenário `sem_espaco`, a agenda já é apertada e a demanda de Cálculo sobe para 40 horas. A grade reserva 900 minutos, entre foco e pausa, em 1.050 minutos de janelas livres: **85,71%**. Parte do estudo fica de fora, com `DEFICIT_ESTUDO` de 1.975 minutos. O plano passa na validação; outros cenários de fronteira chegam a 100%, o que explica o máximo do relatório.

**O #176 de `@redjsun` corrigiu a verificação de estado do callback legado.** Em `129fbf7`, `GET /fluxo/agenda/callback` descarta o parâmetro e exige uma sessão que o redirecionamento do Google não envia. No código do #176, a rota de início gera um estado assinado, e o callback verifica o estado e recupera o titular. O PR já entrou na `develop` remota em `c3d5365`. A decisão de #173 que resta é como e quando mover os consumidores para `/api/v1/*` e retirar `/fluxo/*`. A agenda real da Jornada continua com os requisitos da [Proposta 02](02-autenticacao-cookie-e-google-oauth.md).

| Decisão | Opção | Ganho e trade-off |
| --- | --- | --- |
| Ocupação | **Opção A · Estratificar a avaliação (recomendada)** | Mostra a diferença entre semana típica, sobrecarga e fronteira sem mudar a experiência do usuário. Exige critérios claros e amostra suficiente por grupo. |
| Ocupação | Opção B · Limite de bem-estar opcional | Permite ao estudante reservar uma fração da agenda livre para descanso e imprevistos. Pode aumentar o déficit ou reduzir a cobertura de prazos. |
| Legado | **Opção A · Descontinuar por etapas após confirmar paridade (recomendada)** | Protege a demo e clientes existentes, com data, telemetria e instrução de migração. Há manutenção temporária de duas interfaces. |
| Legado | Opção B · Manter as rotas enquanto houver uso confirmado | Evita quebrar integrações que ainda não migram. Exige responsável e data de revisão para o custo de compatibilidade. |

### Perguntas prontas para consultar colegas

- **Grupo inteiro** · «Por enquanto, podemos manter 75% como referência no relatório, com casos de sobrecarga e fronteira visíveis? Se houver limite opcional, como mostrar a perda de cobertura de prazos ao estudante?»
- **`@redjsun`** · «Quem ainda usa `/fluxo/*` ou o callback antigo? Quando podemos atualizar esses clientes e remover o URI do Google Cloud Console?»
- **Grupo inteiro** · «Qual janela de aviso e de observação após a migração é suficiente para retirar as rotas sem afetar a banca ou integrações do grupo?»

**Adotar agora** a classificação dos cenários se o grupo aprovar os estratos. **Adiar** o limite de bem-estar até escolher regra, padrão e aceite de impacto. Começar a descontinuação só quando #146 cobrir os fluxos reais e cada consumidor tiver alternativa. Retirar depois da janela acordada e sem uso legítimo remanescente.

## Camada 2 — Playbook Acionável para Agente de Desenvolvimento (Spec Técnica)

### Ocupação e política de produto

- `129fbf7:pesquisa/metricas/agentes/analysis/metricas.py:71`–`:75` calcula `sum(foco_min + pausa_min) / minutos_disponiveis`, retornando 0 quando o denominador é zero. O runner arredonda por cenário (`runner.py:50`–`:59`) e agrega o maior valor das linhas de planejamento (`metricas.py:211`–`:225`); a meta numérica está em `:190`. A disponibilidade desconta bloqueios e margem de sono em `129fbf7:api/app/modules/agentes/analysis/janelas.py:65`–`:78`.
- O cenário `sem_espaco` está em `pesquisa/metricas/agentes/analysis/cenarios.json:37`–`:39`. O resultado está em `pesquisa/metricas/relatorios/analysis_deterministico.csv:15`; `:22` e `:23` mostram 100% em `cruza_fronteira_pico` e `sobra_no_vale`. `analysis_deterministico.md:14` registra que a meta global não foi atingida. O alocador de produção considera janelas contíguas, necessidade, pausas, prazos e limites de quantidade (`129fbf7:api/app/modules/agentes/analysis/alocacao.py:83`–`:118`).
- Se aprovada a **avaliação estratificada**, rotular casos a partir das condições de entrada, antes de medir: carga típica, demanda acima da capacidade e fronteira (janelas contíguas/vale). Publicar quantidade de casos, máximo, mediana e proporção acima de 75% por estrato, com cobertura de prazos, integridade e déficit. Manter o agregado comparável. Cobrir estrato vazio e casos com zero disponibilidade para que o 0 da convenção não esconda a falta de janelas.
- Se aprovado o **limite opcional**, projetar um campo explicitamente opt-in no contrato de prévia (`POST /api/v1/planos/previas`, `129fbf7:api/app/modules/jornada/router.py:314`–`:321`) e decidir se vira configuração no perfil ou só vale para a semana. Especificar unidade e arredondamento, aplicar o orçamento sobre janelas livres incluindo pausas e manter regras duras. Preservar a configuração durante o recálculo e comunicar o déficit/atraso. Ausência do campo mantém o comportamento atual. Se persistir, gravar no perfil canônico da [Proposta 01](01-reconciliacao-postgres-e-tabelas.md), sem tabela duplicada. A tela de referência para avaliar a cópia é Bem-estar (`e8a9982:docs/design/prototipo/ALTERACOES.md:190`–`:194`). Não transformar o indicador em veto da validação nem alterar gabarito com base no resultado observado.

### OAuth legado e substituições

| Evidência | Consequência |
| --- | --- |
| `129fbf7:api/app/modules/fluxo/router.py:296`–`:318` e `api/app/core/config.py:119` | O callback legado recebe `state`, descarta em `:315`, depende da sessão e é o padrão de `GOOGLE_CALENDAR_REDIRECT_URI`. `fluxo/service.py:521`–`:549` confirma só no produto. |
| `d0cbef0:api/app/core/cifra.py:26`–`:40` e `scripts/sql/app/002_estudantes_e_contas.sql:98`–`:106` | Credenciais de leitura persistem em `app.credenciais_agenda`, com `estudante_id TEXT PK/FK`, tokens `TEXT`, escopo, calendário e expiração. Ao migrar usuários, respeitar a distinção entre credencial de leitura e a autorização de escrita do ADR-0008. |
| `3dc0c08:api/app/modules/fluxo/router.py:298`–`:335`, `estado_oauth.py:21`–`:23`, `:44`–`:72` e `service.py:469`–`:486` do módulo | #176 emite `state` assinado a partir de sessão autenticada, com dez minutos de validade. O callback valida assinatura e validade e marca nonce como usado. A proteção contra reuso está em memória por processo; se for necessário manter o fluxo legado em múltiplos workers, exigir consumo compartilhado/atômico ou desligar a emissão antes dessa implantação. |
| `3dc0c08:api/app/modules/fluxo/service.py:77`, `:94`–`:152` | #176 restringe `GOOGLE_CALENDAR_ACCESS_TOKEN` ao modo sem login obrigatório e renova tokens de leitura quando possível. Preservar esses efeitos enquanto houver consumidores. |
| `129fbf7:web/src/modules/fluxo/service.ts:29`–`:67` | Há consumidores de `/fluxo/*` no frontend anterior. Migrar chamadas e estados de erro antes de remover os handlers. |

### Ordem de descontinuação e limpeza

1. Inventariar consumidores de `/fluxo` em web, documentação, configuração e clientes da demo. Usar métricas agregadas por método e template de rota, sem registrar valores de `code`, `state` ou dados pessoais. Preservar as correções de #176 no período de coexistência e confirmar a paridade com o grupo.
2. Mapear a substituição. Perfil e prontidão usam `GET /api/v1/eu` e `PUT /api/v1/eu/perfil`; contexto vira entrada preparada da prévia. Check-in passa por `GET /api/v1/checkins` e `PUT /api/v1/checkins/diarios/{data}` ou `/checkins/sessoes/{bloco_ocorrencia_id}`; materiais por `/api/v1/materiais`; compromissos por `GET/PUT /api/v1/eu/compromissos`. Conferir como prazos de hoje/próximos e plano confirmado aparecem em materiais, plano e calendário. Agenda usa `GET /api/v1/agenda/google/iniciar`, callback correspondente, `DELETE /api/v1/agenda/conexao` e status em `GET /api/v1/eu`, com a Proposta 02 aprovada. Não redirecionar automaticamente um callback legado ou conceder escrita sobre credencial somente leitura.
3. Migrar criação de plano para `POST /api/v1/planos/previas`, recálculo e confirmação para os subcaminhos de `{previa_id}`, e leitura para `GET /api/v1/planos?semana=...`. Conferir `revisao_entrada`, `digest_agenda`, idempotência e opção explícita de sincronizar (`129fbf7:api/app/modules/jornada/router.py:314`–`:338`, `schemas.py:370`–`:408`). O fluxo antigo de confirmar uma proposta e o novo DTO exigem adaptação semântica. Preservar 409 de prévia antiga e evitar encaminhar um POST legado para um handler com DTO incompatível.
4. Comunicar a migração e marcar as operações legadas no OpenAPI. Ao iniciar o período de aviso, devolver `Deprecation` com data no formato Structured Field Date (`@<timestamp Unix>`), `Sunset` com data HTTP em GMT para a retirada prevista e `Link` com `rel="deprecation"` para documentação aprovada. Definir as datas com o grupo, com Sunset igual ou posterior à data de depreciação, e expor os headers em CORS se a UI for exibi-los. Testar também os erros do caminho legado durante a convivência. [RFC 9745](https://www.rfc-editor.org/rfc/rfc9745) · [RFC 8594](https://www.rfc-editor.org/rfc/rfc8594)
5. Na data aprovada, se a telemetria e o inventário confirmarem ausência de clientes legítimos na janela acordada, remover o registro do router `/fluxo` e os imports estritamente legados. Remover ou substituir `GOOGLE_CALENDAR_REDIRECT_URI` e o URI antigo no Console conforme o mapa de consumidores. Preservar configurações, módulos e testes usados para leitura pelos agentes enquanto essa integração existir. Se o grupo combinar um período com `410 Gone`, usar um aviso com link de migração antes da remoção definitiva.
6. Antes de apagar testes, transferir garantias de negócio para a Jornada (sessão/titular, parâmetros, recusas, check-in, não sobrepor a agenda, aprovação, idempotência). Enquanto o legado estiver exposto, manter `api/tests/test_fluxo_rotas.py` e os casos de estado assinado, expirado e reutilizado (`3dc0c08:api/tests/test_agenda_somente_leitura.py:505`). Após retirar a rota, remover as asserções HTTP exclusivas do legado e manter testes de contrato dos provedores de leitura ainda usados.

### Verificação e aceite

```bash
git show 129fbf7:pesquisa/metricas/relatorios/analysis_deterministico.csv \
  | awk -F, 'NR == 1 || $1 == "sem_espaco" || $8 == "1.0"'
(cd pesquisa && python -m pytest -q metricas/agentes/analysis)
git grep -nE '/fluxo/|GOOGLE_CALENDAR_REDIRECT_URI' -- web api docs
# Durante a coexistência
(cd api && python -m pytest -q tests/test_fluxo_rotas.py tests/test_agenda_somente_leitura.py \
  tests/test_contrato_jornada.py tests/test_jornada.py)
# Depois da remoção definitiva, com a API de teste em execução
curl -fsS http://localhost:8000/openapi.json | python -c \
  'import json, sys; p = json.load(sys.stdin)["paths"]; assert any(x.startswith("/api/v1/") for x in p); assert not any(x.startswith("/fluxo/") for x in p)'
```

O aceite exige reproduzir os números a partir da revisão fixa, decidir e documentar a política de avaliação ou de produto, migrar todos os consumidores ativos, validar CalendarPit e o caminho de navegador necessário à demo, e conferir as datas/headers na fase de aviso. Depois da remoção, executar a suíte de Jornada, confirmar ausência de rotas no OpenAPI e conferir que a agenda de leitura dos agentes continua coberta quando habilitada.
