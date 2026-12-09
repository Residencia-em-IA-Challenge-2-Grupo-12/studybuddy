# Decisões e próximos passos da Jornada StudyBuddy

Em `feat/migracao-study-atlas @ 129fbf7`, o épico #142 já tem o contrato `/api/v1`, o WriteGate e o CalendarPit 0.9.7 para demonstrar a confirmação no app e a sincronização explícita em uma agenda sintética. A Bancada Diária Unificada (#146) é a última entrega funcional da trilha. Em 9 de dezembro de 2026, #146 e #142 ainda constavam como abertas no GitHub, e a Bancada redesenhada ainda não estava em `129fbf7`. Para considerar essa etapa concluída, validar a Bancada ponta a ponta com CalendarPit e registrar o aceite no épico. O OAuth real no navegador pode ser entregue depois. [#142](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/142) · [#146](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/146) · [Contrato da Jornada (branch de migração)](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/blob/feat/migracao-study-atlas/docs/contrato-http-jornada.md) · [Compose](../../docker-compose.yml)

O recorte inicial de `origin/develop @ d0cbef0` contém o #172 de Luísa Brambilla (Postgres 17, pgvector e Databricks) e o #175 de `@redjsun` (exclusão LGPD transacional, sal de auditoria persistente e retirada dos resíduos de Chroma e do migrador SQLite). O #176 de `@redjsun`, revisado em `origin/fix/revisao-geral @ 3dc0c08`, **já foi integrado** à `develop` em `c3d5365`, hoje também em `origin/develop`. Esse merge e `3dc0c08` têm a mesma árvore. A reconciliação deve partir da `develop` remota atualizada e preservar as correções de OAuth legado, cifra, confirmação de upload, desempenho e Maestro. [#172](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/pull/172) · [#175](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/pull/175) · [#176](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/pull/176)

| Proposta | Objetivo | Urgência | Escopo e esforço relativo | Quem consultar | Issues e ADRs | Encaminhamento recomendado |
| --- | --- | --- | --- | --- | --- | --- |
| [01-reconciliacao-postgres-e-tabelas.md](01-reconciliacao-postgres-e-tabelas.md) | Integrar a migração com uma única persistência operacional e testar invariantes no Postgres real | Bloqueia o merge | Alto · esquema, dados, repositórios, LGPD e CI | Luísa, `@redjsun` e grupo | #145, #146, #174, PRs #172/#175/#176, ADR-0008 | Primeira implementação após o aceite da Bancada |
| [02-autenticacao-cookie-e-google-oauth.md](02-autenticacao-cookie-e-google-oauth.md) | Conectar uma conta Google pelo navegador com uma sessão mantida pelo FastAPI | Alta se a avaliação exigir contas reais | Médio · sessão, CORS, CSRF, Console e navegador | `@redjsun` e grupo | #146, #154, #173, #174, ADRs 0007–0008 | Depois da 01. CalendarPit cobre a demo reprodutível |
| [03-frontend-146-e-prototipo-e8a9982.md](03-frontend-146-e-prototipo-e8a9982.md) | Validar a Bancada contra o protótipo de Eliane e definir os fluxos do MVP | Alta para o aceite visual | Médio para o aceite · variável para os seis fluxos futuros | Eliane e grupo | #146, #174, ADRs 0007–0008 | Validar a Bancada agora e deliberar cada fluxo separadamente |
| [04-spikes-llm-vault-orm-e-pdfs.md](04-spikes-llm-vault-orm-e-pdfs.md) | Medir LLM real, decidir o escopo de PDFs e estabelecer gatilhos para Vault e ORM | Opcional · avaliação offline disponível hoje | Baixo para rodar o experimento · alto para evolução do produto | Grupo e Luísa | #148, #153, #154, #174, PR #172, ADR-0009 | Medir hoje, integrar após a 01 e abrir os demais recortes por evidência |
| [05-metricas-e-limpeza-legado.md](05-metricas-e-limpeza-legado.md) | Decidir a política de ocupação e retirar `/fluxo/*` com cobertura comprovada | Média para a decisão · retirada após paridade | Baixo para estratificar o relatório · médio para migrar clientes | Grupo e `@redjsun` | #146, #173, #174, PR #176, ADRs 0007–0008 | Estratificar a avaliação e planejar retirada com data e critérios |

### Ordem recomendada

1. Aceitar #146 e registrar a conclusão funcional de #142 após demonstrar a Bancada com CalendarPit, sem depender de credenciais Google de avaliadores.
2. Executar a Proposta 01, validar o Postgres 17 no CI e integrar a branch de migração à `develop` por PR.
3. Executar a Proposta 02 como recorte de #154 se houver data para o piloto com contas reais. Enquanto isso, cadastrar os usuários de teste somente para os ambientes aprovados.
4. Deliberar as Propostas 04 e 05. A avaliação isolada de LLM pode correr desde já. As mudanças persistentes de RAG e a retirada de rotas dependem da reconciliação. Manter na Proposta 03 o registro dos fluxos visuais aprovados para implementação posterior.

### Checklist de consultas rápidas

**Para Luísa e `@redjsun`**

- [ ] Luísa, podemos consolidar a Jornada nos esquemas Postgres do #172 e usar `app.contas`, `app.sessoes` e `app.documentos` como donos dos dados? Existe SQLite com dados que precisam ser importados?
- [ ] `@redjsun`, podemos preservar a transação LGPD do #175 e estendê-la às tabelas da Jornada, com testes de rollback, isolamento e concorrência no PG17?
- [ ] `@redjsun`, quais ambientes e clientes ainda usam o callback legado corrigido no #176? Podemos combinar uma data para migrá-los e retirar o URI antigo?

**Para Eliane**

- [ ] O commit `e8a9982` pode ser a referência de aceite do #146 em 390 px, desktop, temas claro/escuro e impressão A4?
- [ ] Podemos aprovar a cópia da agenda opt-in, o acesso direto a Materiais e Compromissos com o atalho `+` e a ação de exportar dados? Qual dos seis fluxos adiados merece ser retomado primeiro?

**Para o grupo inteiro**

- [ ] A avaliação será com a persona CalendarPit ou o professor e os avaliadores precisam conectar contas reais? Quem entra em **Test Users** e em qual data?
- [ ] Mantemos 75% como referência de avaliação estratificada ou vamos testar um limite de bem-estar opcional? Quais casos justificariam adiar sessões?
- [ ] O MVP cobre PDFs de planejamento ou também perguntas sobre apostilas e listas? Qual ganho medido justificaria o segundo escopo?
- [ ] Há requisito concreto de cofre individual portável ou de adoção de ORM, ou seguimos com as migrações SQL versionadas?

### ADRs no repositório de documentação

O ADR-0007 segue válido para a leitura pelos agentes e foi substituído em parte pelo ADR-0008, ainda em consolidação, para escrita opcional e aprovada. O ADR-0009 mantém Ollama em produção e admite outro provedor textual em processos isolados de desenvolvimento e avaliação. [ADR-0007](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/decisoes/0007-google-calendar-somente-leitura/) · [ADR-0008](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/decisoes/0008-escrita-agenda-writegate/) · [ADR-0009](https://residencia-em-ia-challenge-2-grupo-12.github.io/documentacao/decisoes/0009-modelos-locais-no-ollama/)
