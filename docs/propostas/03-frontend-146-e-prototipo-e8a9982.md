## Camada 1 — Resumo para Decisão em Grupo (Leitura Humana)

**Proposta 3 · Aceite da Bancada do #146 com o protótipo de Eliane**

A referência proposta para o #146 é o redesenho de Eliane em `e8a9982`. Ele reúne fundo `#F2F2F0`, tinta `#231b26`, contraste `#2b1e2e`, acento `#f05a1e`, temas claro e escuro, Manrope e Instrument Sans e marca do corvo em contorno. Hoje concentra a leitura do dia e leva ao Planejamento; Matérias da semana passa para o Planejamento, a tela Ciclo sai da navegação e o plano tem impressão A4. O recorte `129fbf7` contém o contrato e a estrutura de telas anterior; a adoção visual é critério de aceite da entrega do #146.

### Três adaptações do protótipo ao produto

1. **Agenda** · Usar a cópia da Jornada com sincronização opt-in e aprovação explícita conforme o ADR-0008. Demonstrar com CalendarPit. A leitura dos agentes segue o ADR-0007.
2. **Acesso direto aos cadastros** · Dar acesso a `/materiais` e `/compromissos` para consultar, criar, editar e remover itens, com atalho `+` no Assistente para iniciar inclusão de material. A confirmação da extração continua explícita.
3. **Controle dos dados** · Restabelecer **Exportar meus dados** nas opções de conta, usando a exportação autenticada da Jornada.

Ficam para deliberação seis fluxos que ainda precisam de contratos ou integração própria: **editar nome/e-mail/senha**, **revogar o consentimento geral sem excluir a conta**, **steppers de carga por matéria**, **troca de energia em um clique**, **notificações push** e **check-in por voz com transcrição revisável**. Há peças reutilizáveis, como o check-in completo e o módulo de transcrição, para reduzir o tamanho das entregas.

| Opção | Ganho | Custo |
| --- | --- | --- |
| **Opção A · Aceitar o visual com as três adaptações (recomendada)** | Entrega os fluxos que a Jornada suporta e deixa claro o que a demo consegue executar | Os seis fluxos aguardam decisão e implementação |
| Opção B · Escolher um fluxo adicional com contrato aprovado | Resolve uma necessidade específica identificada na avaliação | Acrescenta testes de API, dados e interação ao recorte |
| Opção C · Fazer a paridade de todos os fluxos agora | Maior cobertura do protótipo | Aumenta o prazo e exige decisões sobre identidade, LGPD, notificações e voz |

### Perguntas prontas para consultar Eliane e o grupo

- **Eliane** · «Podemos usar `e8a9982` para o aceite visual de Hoje, Planejamento, temas e A4? Quais diferenças em 390 px e desktop impediriam o aceite?»
- **Eliane** · «Você aprova a cópia de sincronização opcional, o atalho `+` para materiais e a volta de “Exportar meus dados”? Qual dos seis fluxos adiados faz mais falta na jornada demonstrada?»
- **Grupo inteiro** · «Há algum fluxo que precisa entrar antes da banca? Quem valida a regra de negócio e o contrato do fluxo escolhido?»

**Adotar agora** o passe visual e as três adaptações quando cada ação tiver um caminho real e um estado de falha compreensível. **Adiar** cada fluxo extra até haver decisão de produto, dono do contrato e um cenário de aceite verificável.

## Camada 2 — Playbook Acionável para Agente de Desenvolvimento (Spec Técnica)

### Referências e integração

- `origin/feat/prototipo @ e8a9982`: `docs/design/prototipo/estilo.css:9`–`:36` define fontes e cores, `:101` e `:170` os seletores do tema escuro e `:4449`–`:4450` o A4 paisagem. `ALTERACOES.md:118`–`:123` registra a retirada do Ciclo e `:230`–`:245` a nomenclatura Planejamento e a aplicação da marca. `marca/README.md:3`–`:14` identifica variantes oficiais. A página de referência `plano.html` mantém sua URL no protótipo.
- `129fbf7`: `api/app/modules/jornada/router.py:149`–`:183` expõe agenda Google, CalendarPit e desconexão. `router.py:210`–`:218` cobre exportação e exclusão; `:228`–`:240` lê/substitui compromissos como uma coleção por `GET/PUT /api/v1/eu/compromissos`. A tela pode oferecer CRUD por item sobre essa coleção, observando concorrência e sem chamar rotas individuais inexistentes. `:242`–`:282` cobre CRUD de materiais e extração/confirmar. `:324`–`:337` cobre confirmação, plano e calendário. Acompanhar `revisao_entrada`, `digest_agenda`, `client_request_id` e escolha explícita de sincronização (`api/app/modules/jornada/schemas.py:370`–`:408`). Renderizar estados do contrato e testar impressão com plano confirmado.
- `d0cbef0`: a identidade e a sessão do legado estão em `scripts/sql/app/002_estudantes_e_contas.sql:118`–`:136` e documentos isolados em `scripts/sql/app/001_material_trechos.sql:10`–`:45`. Aplicar a fronteira da [Proposta 01](01-reconciliacao-postgres-e-tabelas.md) para evitar duplicar estado.
- `3dc0c08`: preservar `destinoInterno()` no login (`web/src/lib/destino.ts:8`–`:18`) e os comportamentos reais de listagem/remoção de documentos (`api/app/modules/multimodal/router.py:111`–`:129`). O novo frontend usa os caminhos do seu contrato; adaptar os clientes que ainda usam o legado com a [Proposta 05](05-metricas-e-limpeza-legado.md).

### Fluxos adiados e especificação se aprovados

Os nomes de novas rotas e campos abaixo são propostas. Cada recorte deve manter a sessão canônica, autorização por titular e CSRF da [Proposta 02](02-autenticacao-cookie-e-google-oauth.md) em mutações via cookie.

| Fluxo no protótipo | Lacuna verificada | Recorte proposto e aceite |
| --- | --- | --- |
| Editar perfil (`e8a9982:docs/design/prototipo/editar-perfil.html:79`) | `PUT /api/v1/eu/perfil` recebe `PerfilIn` de planejamento (`129fbf7:api/app/modules/jornada/router.py:197`, `schemas.py:160`); cadastro/login e leitura de conta cobrem identidade, sem endpoint de edição do trio. | Criar `PATCH /api/v1/eu/conta` para nome/e-mail e um comando separado para senha. Pedir reautenticação para mudança sensível, verificar novo e-mail antes de substituir, preservar unicidade e vínculo por `google_sub`, manter hashes e revogar sessões conforme política. Exercitar conta local, conta somente Google e colisão de e-mail. |
| Revogar consentimento geral (`e8a9982:docs/design/prototipo/gerenciar-conta.html:91`) | A Jornada permite aceitar LGPD, alterar consentimento LLM e excluir a conta (`129fbf7:api/app/modules/jornada/router.py:144`, `:205`, `:215`). Falta a revogação geral com conta retida. | Aprovar com o grupo as bases legais, o que deve ser apagado, a retenção e o fluxo de novo aceite. Propor `DELETE /api/v1/eu/consentimentos/lgpd`, operação idempotente que revoga efeitos aprovados, encerra integrações e mantém acesso às ações de direitos definidas. Testar que revogar LLM, desconectar agenda, revogar consentimento geral e apagar conta têm efeitos distintos. |
| Steppers por matéria (`e8a9982:docs/design/prototipo/plano.html:381`, `:398`) | O DTO de materiais permite editar estimativa e o planejamento usa criação/recalcular/confirmar de prévia. Falta representar a revisão da meta por matéria sobre uma prévia (`129fbf7:api/app/modules/jornada/router.py:247`–`:259`, `:314`–`:328`). | Definir unidade (sessões ou minutos), mínimos/máximos, efeito nos prazos e natureza temporária ou persistente. Proposta: aceitar ajustes por material na criação de uma nova prévia, validar titularidade e recomputar grade/avisos/deficit. Inutilizar confirmação antiga e mostrar diferenças antes de confirmar. |
| Energia rápida (`e8a9982:docs/design/prototipo/hoje.html:100`–`:111`) | `PUT /api/v1/checkins/diarios/{data}` recebe `CheckinDiarioIn`, cujas quatro escalas obrigatórias no envio completo são humor, estresse, qualidade do sono e fadiga. Energia e horas de sono são opcionais (`129fbf7:api/app/modules/jornada/router.py:290`, `129fbf7:api/app/modules/jornada/schemas.py:276`–`:290`). Falta atualização parcial com semântica para o dia sem check-in. | Propor `PATCH /api/v1/checkins/diarios/{data}` para energia de um registro existente, com proteção contra atualização concorrente. Acordar mapeamento da escolha de três níveis para a escala de cinco. Quando faltar check-in, abrir o formulário com energia pré-selecionada. Testar que estresse, humor e sono são preservados e a revisão de entrada muda. |
| Push (`e8a9982:docs/design/prototipo/conta.html:81`–`:110`) | O protótipo mostra preferências; as rotas da Jornada em `129fbf7:api/app/modules/jornada/router.py` não expõem inscrição push ou agendamento. | Propor inscrição/remoção em `/api/v1/eu/notificacoes/assinaturas`, permissões solicitadas por gesto, service worker e preferências de categoria/horário por titular. Decidir política de conteúdo na tela bloqueada, descarte de inscrições expiradas e remoção integral na exclusão LGPD. Testar negar, permitir, desativar e ausência de segunda inscrição em repetição. |
| Check-in por voz (`e8a9982:docs/design/prototipo/check-in.html:53`–`:64`) | Existe `api/app/modules/multimodal/checkin_audio.py` em `129fbf7`, mas a Jornada recebe escalas no check-in e não oferece endpoint de transcrição para esse fluxo. | Propor `POST /api/v1/checkins/transcricoes` multipart autenticado. Aplicar `ARQUIVO_MAX_BYTES`, `ARQUIVO_AUDIO_MAX_SEGUNDOS` e validação por conteúdo (`api/app/core/config.py:62`–`:68`), definir formatos do gravador e reutilizar o transcritor interno. A resposta oferece texto para revisão, sem gravação automática de check-in nem retenção do áudio. Testar recusa, transcrição editável e envio pelo `PUT` após confirmação humana. |

### Ordem e verificação

1. Fixar tokens, marca, contraste e estados visuais com Eliane. Integrar Hoje e Planejamento por navegação clara no desktop e no celular, com A4 e sem tela avulsa de Ciclo.
2. Ligar as ações do MVP aos DTOs reais, incluir a escolha de sincronização, encaminhar o `+` ao material e restaurar a exportação. Testar exclusão, consentimento e falhas sem recorrer a dados fictícios no modo real.
3. Fazer a conferência de aceitação nos modos mock e real com `NEXT_PUBLIC_API_MODE=mock|real` e `NEXT_PUBLIC_API_URL` (`129fbf7:web/.env.example:1`–`:3`). Aprovar fluxos extras individualmente após o aceite do MVP. Manter o mapa de telas e o contrato HTTP atualizados conforme cada decisão.

```bash
git ls-tree -r --name-only e8a9982 docs/design/prototipo | grep -E '\.(css|html)$'
(cd web && npm ci && npm run typecheck && npm run build)
(cd api && python -m pytest -q tests/test_contrato_jornada.py tests/test_jornada.py)
```

Gate manual: desktop e 390 px, claro/escuro, navegação completa por teclado e retorno de foco ao fechar diálogos. Confirmar sem sincronização e com CalendarPit, simular 409 de prévia desatualizada e conferir impressão A4 a partir do plano confirmado. Em Materiais e Compromissos, conferir criação, edição, remoção e recarregamento. Na Conta, conferir arquivo de exportação e isolamento após troca de usuário.
