# web (frontend - Next.js)

Next.js 15 (App Router), React 19 e TypeScript. Organizado por módulos em `src/modules/<modulo>/`
(`components`, `service.ts`, `types.ts`); rotas em `src/app/`; utilitários em `src/lib/`.

## Rodar
```
npm ci
npm run dev        # http://localhost:3000
```

Scripts de `package.json`: `dev`, `build`, `start` e `typecheck`. O CI roda `npx tsc --noEmit`
e `npm run build` (Node 22).

## Variáveis (`.env.example`)
| Variável | Padrão | Efeito |
| :-- | :-- | :-- |
| `NEXT_PUBLIC_API_MODE` | `real` | `real` chama a API FastAPI; `mock` responde com fixtures locais apenas sob configuração explícita |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | endereço da API no modo `real` |

Sem `.env.local` ou sem `NEXT_PUBLIC_API_MODE`, a aplicação opera em modo `real`. Para usar fixtures locais sem backend, defina explicitamente `NEXT_PUBLIC_API_MODE=mock`.

## Modo real e modo mock
O modo `real` é o padrão: todas as rotas da jornada usam os módulos `/conta`, `/fluxo`, `/multimodal`
e `/assistente` do FastAPI, exigindo sessão autenticada em `/entrar` para páginas protegidas.
Nenhuma falha de rede ou erro HTTP aciona substituição silenciosa por dados simulados.

Em `NEXT_PUBLIC_API_MODE=mock`, o shell exibe um aviso explícito de desenvolvimento e o fluxo responde
com as fixtures de `src/mocks` (`localStorage["studybuddy.cenario"]` escolhe o plano e os bloqueios simulados).

## Rotas
| Rota | Tela | Principais endpoints |
| :-- | :-- | :-- |
| `/` | redirecionamento inicial (`/hoje` se autenticado, `/entrar` se sem sessão) | `GET /conta/eu` |
| `/entrar` | login com retorno seguro (`?volta=`) | `POST /conta/login` |
| `/cadastro` | criação de conta com aceite explícito do termo LGPD | `GET /conta/termo`, `POST /conta/cadastro` |
| `/hoje` | painel diário (sessões do dia, concluir/adiar, ciclo da semana, mini calendário, prazos de 7 dias e check-in rápido) | `GET /fluxo/plano/confirmado`, `GET /fluxo/historico`, `POST /fluxo/sessoes/concluir`, `GET /fluxo/prazos/proximos`, `GET /fluxo/checkin/ultimo`, `POST /fluxo/checkin`, `POST /fluxo/plano/recalcular`, `POST /fluxo/confirmar` |
| `/onboarding` | cronotipo, sono, refeições, expediente e OAuth 2.0 real somente leitura do Google Calendar (`?passo=3&calendar=conectado\|negado`) | `GET/PUT /fluxo/perfil`, `POST /fluxo/contexto`, `GET /fluxo/agenda/status`, `GET /fluxo/agenda/oauth-url`, `DELETE /fluxo/agenda` |
| `/check-in` | registro diário manual ou por voz (WAV / MediaRecorder), guardrail em `--recusa` e proposta de ajuste pós-check-in | `GET /fluxo/checkin/ultimo`, `POST /fluxo/checkin`, `POST /multimodal/checkin-audio`, `POST /fluxo/plano/recalcular`, `POST /fluxo/confirmar` |
| `/materiais` | acervo agrupado por disciplina, CRUD manual, documentos indexados e upload multimodal com revisão inline | `GET/POST/PUT/DELETE /fluxo/materiais`, `GET /multimodal/documentos/metadados`, `DELETE /multimodal/documentos/{id}`, `POST /multimodal/extrair`, `POST /multimodal/confirmar` |
| `/compromissos` | compromissos fixos recorrentes (`0..6`), painel de prazos e aviso dinâmico de "Dia cheio" | `GET/POST/PUT/DELETE /fluxo/compromissos`, `GET /fluxo/prazos/hoje`, `GET /fluxo/prazos/proximos?dias=7`, `GET /fluxo/plano/confirmado` |
| `/plano` | grade semanal (desktop, mobile e impressão A4) com compromissos fixos, sono protegido, metas `−`/`+`, diálogo "Por que este horário?" e modo revisão (`?revisao=1`) | `GET /fluxo/plano/confirmado`, `GET /fluxo/compromissos`, `GET /fluxo/perfil`, `GET /fluxo/historico`, `GET/POST/PUT/DELETE /fluxo/metas`, `GET /fluxo/prazos/proximos`, `POST /fluxo/plano`, `POST /fluxo/plano/recalcular`, `POST /fluxo/confirmar` |
| `/bem-estar` | resumo semanal real com 4 KPIs + deltas, gráficos SVG + tabelas (Energia/Estresse e Sono com meta) e leitura estruturada da semana | `GET /fluxo/bem-estar/resumo` |
| `/assistente` | chat RAG com citações e referências expansíveis, menu `+` (anexar material e compromisso fixo) e pedidos de geração/alteração de plano (`?alterar=1`) | `GET /assistente/info`, `POST /assistente/perguntar`, `POST /multimodal/transcrever` (botão "Falar", na pergunta e no pedido de plano), `POST /fluxo/plano`, `POST /multimodal/extrair`, `POST /multimodal/confirmar`, `POST /fluxo/compromissos` |
| `/conta` | resumo de perfil, plano ativo, status do Google Calendar, preferências de notificação e logout | `GET /conta/eu`, `GET /fluxo/plano/confirmado`, `GET /fluxo/agenda/status`, `POST /conta/sair` |
| `/conta/editar` | edição de nome, e-mail e troca de senha | `PUT /conta/eu` |
| `/conta/gerenciar` | revogação de consentimento LGPD e exclusão atômica da conta (`EXCLUIR` + senha) | `GET /conta/termo`, `POST /conta/consentimento/revogar`, `DELETE /conta` |
| `/upload` | redirecionamento permanente para `/materiais` | — |

Todos os grupos `/conta/*`, `/fluxo/*`, `/multimodal/*` e `/assistente/*` estão implementados no backend FastAPI sobre PostgreSQL + pgvector (`pgvector/pgvector:pg17`) e cobertos também em `src/lib/mock.ts` para o modo `NEXT_PUBLIC_API_MODE=mock`.

## Mocks
As fixtures de `src/mocks` são cópias das de `api/tests/fixtures` e `pesquisa/fixtures/communication`.
```
node scripts/sincronizar-mocks.mjs           # copia e gera o índice
node scripts/sincronizar-mocks.mjs --check   # sai com 1 se houver divergência
python scripts/validar-mocks.py              # valida os mocks contra os contratos pydantic (precisa do venv do api/)
```

## Registro técnico do épico #115

### #116 · Navegação, layout e tema

- O shell mantém as URLs existentes e usa os tokens, a marca e as fontes locais do
  [protótipo HTML](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/blob/feat/prototipo/docs/design/prototipo/studybuddy.html).
  Na bancada #146, o shell serviu de base para os atalhos, o salto para o conteúdo, a indicação
  da página atual e a observação da sessão. Os serviços usados são os de `develop`.
- No desktop a navegação fica na sidebar de 264 px. Até 1023 px os cinco destinos ficam
  na barra inferior e o menu Mais reúne onboarding, upload e conta. O Check-in ocupa a entrada
  diária disponível. Compromissos e prazos aparecem como destino indisponível até a #121.
- O primeiro tema segue o sistema. Uma escolha explícita fica no navegador. Os tokens
  adaptam a aparência dos componentes existentes, inclusive o upload. Os avisos de licença
  das fontes ficam em `public/fontes`.
- Em modo real, o shell aguarda a leitura da sessão antes de mostrar páginas protegidas.
  A expiração local ou um `401` autenticado levam a `/entrar`. O retorno conserva a rota,
  os parâmetros e a âncora quando o destino é interno. A API continua validando o token Bearer.
- A conferência formal com o Figma segue pendente. O HTML e as capturas da branch do protótipo
  orientam a comparação visual local.
- O Chrome validou o shell em 390 px e 1440 px, a persistência do tema e o retorno após
  autenticação. O teste de sessão usou o FastAPI com SQLite isolado para cadastro, login,
  consulta de conta e revogação. O Docker local retornou erro 500, impedindo o teste com PostgreSQL.
- No checkout Windows, a checagem de mocks já apontava divergências em `evidencias.json`
  e `src/mocks/index.ts`. Em uma cópia de `develop` com LF, a divergência de
  `evidencias.json` permaneceu e a suíte da API passou com 572 testes e 28 pulados.
  No checkout Windows, a conversão CRLF em dois PDFs causou quatro falhas de hash.

### #117 · Cadastro, login e conta

- Login e cadastro têm formulários próprios em `/entrar`. O modo é definido pela URL e o
  destino de retorno segue a validação interna da #116. O painel em degradê usa os tokens
  de tema do protótipo.
- O cadastro envia a versão obtida em `GET /conta/termo` a `POST /conta/cadastro`.
  Quando a API devolve conflito, o cliente consulta a versão atual e pede novo aceite
  caso o termo tenha mudado. A confirmação de senha é uma validação do formulário.
- A página de conta usa `GET /conta/eu` para perfil e consentimento, `POST /conta/sair`
  para revogar a sessão e `DELETE /conta` para a exclusão confirmada por senha.
  Depois de uma ação bem-sucedida, a web limpa a sessão e o estado local da jornada.
- A interface contempla as ações expostas pelo contrato de conta. A integração da
  exclusão completa requer PostgreSQL e pgvector para apagar os materiais do estudante.
  A validação formal com o Figma segue pendente.
- O Chrome validou cadastro, login, consulta da conta, logout e recusa de exclusão por
  senha incorreta contra FastAPI com SQLite isolado. Também verificou teclado, tema,
  390 px, desktop e redirecionamento após expiração. O typecheck e o build passaram
  com Node 22. Os testes direcionados da API registraram 16 aprovados e 1 pulado.

### #118 · Onboarding

- A tela recupera o perfil com `GET /fluxo/perfil`. Um `404` inicia o preenchimento
  com os horários padrão do contrato. O estudante declara o cronotipo e informa
  seus horários de sono, refeições e expediente.
- `POST /fluxo/contexto` salva o perfil pelo repositório do estudante e devolve o contexto
  semanal usado no check-in. O Research usa o cronotipo para calcular picos e vales,
  transforma sono e refeições em janelas protegidas e considera o expediente na
  formação das janelas de estudo. Em produção, o perfil fica em `app.estudantes`
  no PostgreSQL. A persistência foi exercitada em SQLite isolado.
- O Google Calendar é opcional. A web solicita a URL OAuth ao FastAPI e consulta
  o estado pelo endpoint autenticado. Se for iniciar a autorização, um rascunho
  com os campos já preenchidos fica na aba do navegador, vinculado ao estudante.
  O callback valida o `state` e troca o código no servidor. O retorno para a web
  contém somente um indicador de resultado. A confirmação de conexão usa a API.
- Para testar com Google, configure no servidor `GOOGLE_CALENDAR_CLIENT_ID` e
  `GOOGLE_CALENDAR_CLIENT_SECRET` da aplicação OAuth e registre como URI de
  redirecionamento o valor exato de `GOOGLE_CALENDAR_REDIRECT_URI`, que aponta
  para `/fluxo/agenda/callback`. Defina `GOOGLE_CALENDAR_WEB_ORIGIN` com a
  origem da web também listada em `CORS_ORIGINS`. O callback omite parâmetros
  do OAuth no log de acesso do Uvicorn. Se houver proxy ou coletor de acesso
  externo, configure-o para omitir a query dessa rota.
- A validação formal com o Figma, a integração com PostgreSQL e o consentimento
  e a leitura de eventos contra o Google real seguem pendentes.
- Em modo real com SQLite isolado, o Chrome verificou os três passos, campos inválidos,
  recuperação do perfil, conclusão no check-in e a opção de seguir com o Calendar
  indisponível. Também verificou 390 px, desktop, temas, teclado e regressões de conta
  e sessão. O typecheck e o build passaram. Os testes direcionados da API registraram
  34 aprovados e 1 pulado, incluindo os retornos OAuth com um provedor controlado em teste.

### #119 · Check-in diário

- Energia e estresse de 1 a 5 e horas dormidas de 0 a 24 compõem o registro manual.
  Humor, qualidade do sono e fadiga de 1 a 5 são opcionais. A API guarda as respostas
  no histórico do estudante e calcula o índice para o planejamento. A tela consulta o
  último registro e impede submissões simultâneas enquanto o envio está em andamento.
  O banco mantém o histórico de envios e o contrato atual não oferece chave de idempotência.
- O índice exibido vem do backend. O Research normaliza energia como `(energia - 1) / 4`,
  estresse como `(5 - estresse) / 4` e sono como `(horas - 4) / 4` limitado entre 0 e 1.
  A fórmula é `0,2 + 0,5 × energia_normalizada + 0,1 × sono_normalizado + 0,1 × estresse_normalizado`,
  limitada entre 0 e 1 e arredondada a duas casas. Se a API receber só fadiga,
  calcula a energia como `6 - fadiga`. A tela prioriza a energia que a pessoa declarou.
- A opção de recálculo aparece após o registro se houver plano confirmado para a
  semana da data devolvida pela API. O Maestro consulta o contexto do Research, escolhe
  a diretiva de reajuste ou redução de danos, aciona Analysis para sugerir a grade e
  Validation para revisar a proposta. Communication prepara a explicação quando aplicável.
  No código, fadiga 5/5 ou índice abaixo de `MAESTRO_INDICE_REDUCAO_DANOS` (padrão 0,2)
  direcionam a redução de danos. A escolha de manter o plano encerra a revisão sem
  gravar. Aceitar uma proposta aprovada chama `POST /fluxo/confirmar`.
- O módulo de áudio transcreve com Gemma 4 via Ollama ou com o adaptador Whisper local.
  Em seguida, aplica guardrails ao texto, extrai as escalas via Ollama e confere se
  cada valor tem evidência na fala. O contrato `CheckInExtraido` contém transcrição,
  campos opcionais, evidências, avisos e indicação de revisão obrigatória. O módulo
  é exposto pela rota autenticada `POST /multimodal/checkin-audio/extrair`.
- A suíte direcionada registrou 44 testes aprovados e 1 pulado, incluindo o extrator
  de áudio com dependências de teste. No Chrome, o FastAPI com SQLite e o Maestro
  determinístico confirmaram envio único, índice de 20% no cenário de baixa energia,
  recuperação do registro, proposta sem gravação, manutenção do plano e confirmação
  explícita do ajuste. A validação visual cobriu 390 px, desktop, teclado e os dois temas.

#### Integração de áudio

- A rota recebe o campo multipart `arquivo`, exige Bearer e devolve `CheckInExtraido`
  com `Cache-Control: no-store`. O servidor valida o conteúdo WAV PCM, a integridade
  dos quadros e a duração. A web grava WAV mono com Web Audio e AudioWorklet, em HTTPS
  ou localhost. O limite é 10 MiB e 600 s, valendo o que for atingido primeiro.
- A extração tem duas vagas por processo e prazo HTTP de 180 s. Após cancelamento ou
  timeout, um trabalho já em execução mantém a vaga até terminar. O navegador libera
  o microfone, aborta o upload quando possível e descarta respostas antigas. O servidor
  usa mensagens fixas em falhas do provedor e fecha o upload temporário. Áudio e
  transcrição ficam fora da persistência do check-in e dos logs da rota.
- A revisão mostra a transcrição e deixa campos sem evidência em branco. O estudante
  pode completar ou corrigir os valores antes de confirmar. Só a confirmação chama
  `POST /fluxo/checkin`, que calcula o índice no backend e habilita o fluxo de recálculo.
- Respostas principais da extração: `401` para sessão inválida, `400` para áudio
  vazio, incompleto ou longo demais, `413` para tamanho, `415` para formato,
  `422` para áudio que não pôde ser interpretado, `429` para limite de concorrência,
  `503` para indisponibilidade e `504` para timeout.
- Na validação do complemento, 46 testes direcionados do backend passaram. O Chrome
  usou um dispositivo de áudio de teste para verificar permissão negada, gravação
  WAV, cancelamento e repetição. O FastAPI local recebeu o WAV e retornou
  indisponibilidade do modelo. Uma resposta de extração controlada permitiu testar
  a revisão e a correção de campos antes de gravar pela API real com SQLite.
  Os roteiros de check-in manual, recálculo, onboarding e conta passaram.
  A transcrição ponta a ponta com o modelo real segue pendente.

#### Separação dos commits

- #116 agrupa shell, fundamentos, recursos visuais, sessão e retorno seguro. Em
  `web/src/lib/api.ts`, selecionar os trechos de redirecionamento.
- #117 agrupa entrada, cadastro, conta e limpeza da jornada, com o tratamento de
  `204` em `web/src/lib/api.ts`.
- #118 agrupa onboarding, contrato de perfil e retorno do Calendar no FastAPI,
  com as alterações de `EntradaOnboarding` em `web/src/modules/fluxo/types.ts`.
- #119 agrupa `web/src/app/check-in`, `web/src/modules/checkin` e os trechos de
  check-in e recálculo em `web/src/modules/fluxo/service.ts` e `types.ts`.
  Selecionar neste README apenas o trecho que corresponde a cada entrega.
- O complemento de voz da #119 agrupa a rota multimodal e seus testes, o processador
  `web/public/checkin-pcm.js`, o componente `CheckinVoz` e os trechos de alternância e
  revisão em `CheckinForm.tsx` e `checkin.css`.

### #120 · Materiais e upload

- Em modo real, o acervo usa `GET /fluxo/materiais`, `POST /fluxo/materiais/itens`
  e `PUT/DELETE /fluxo/materiais/{id}`. As operações atualizam a lista que também
  alimenta o plano. O acervo fica acessível após a autenticação e o plano mantém
  os pré-requisitos da jornada.
- O upload usa `POST /multimodal/extrair` para PDF, PNG, JPEG e WebP. Os limites
  padrão são 10 MiB, PDF com até 50 páginas e imagem de pelo menos 200 px por lado
  e até 25 MP. A API valida o conteúdo e bloqueia PDFs com senha ou conteúdo ativo.
  O leitor usa a camada textual do PDF quando disponível e o pipeline multimodal
  existente processa imagens e páginas que exigem visão. A extração roda fora do
  loop HTTP; cancelar na web interrompe a espera e descarta respostas antigas.
- A revisão apresenta evidências e permite corrigir, aceitar ou descartar itens.
  Somente `POST /multimodal/confirmar` grava os itens escolhidos. A web recarrega o
  acervo após sucesso. Se a confirmação falhar, a revisão permanece disponível.
  O fluxo atual usa etapas separadas de indexação e gravação no acervo.
- O backend indexa páginas extraídas disponíveis no cache e um resumo dos itens
  aceitos. Divide o texto por página em trechos de até 500 caracteres com
  sobreposição de 50, usa `bge-m3` via Ollama por padrão e armazena vetores de
  1024 dimensões no PostgreSQL com pgvector, em `app.material_trechos`.
  A busca usa distância L2, filtro de estudante e RLS. O assistente pode consultar
  os trechos do estudante pelo caminho de materiais e devolver referências ao
  arquivo e à página. Nenhum pipeline novo de RAG foi adicionado.
- Se embeddings ou pgvector falharem na etapa de indexação, a confirmação
  devolve erro antes de gravar materiais, prazos ou compromissos. A exclusão de um
  material pode remover os trechos quando ele é o último vínculo. Os logs de
  processamento registram duração e contagens, sem texto ou nomes de documentos.
- O Figma, o prazo de 60 s do RNF06 com modelos reais e o ciclo completo com
  PostgreSQL, pgvector e Ollama seguem pendentes.
- A suíte direcionada terminou com 79 aprovados e 1 pulado. O Chrome verificou
  autenticação, isolamento, cadastro, edição e recuperação com FastAPI e SQLite
  isolado, além de arquivo inválido e indisponibilidade real da extração e da
  indexação. A revisão usou uma resposta controlada; a confirmação, a atualização
  do acervo e a exclusão passaram em uma instância de teste do FastAPI com SQLite
  e dependência vetorial controlada.
- Para separar o commit da #120, agrupe as páginas `materiais` e `upload`, o
  módulo de materiais, os componentes e o serviço de upload/revisão e esta seção.
  No FastAPI, selecione os trechos de upload e confirmação no roteador multimodal
  e os ajustes de logs no serviço e no repositório. A rota de áudio, nesse mesmo
  roteador, pertence à #119. Os tokens em `multimodal.css` pertencem à #116.

### #121 · Compromissos e prazos

- A Agenda da #116 abre `/compromissos` no menu inferior e na sidebar. A rota
  usa o mesmo layout autenticado. O módulo aproveita a organização em cartões
  e o padrão de edição da bancada da #146 com os contratos de `develop`.
- `GET/POST /fluxo/compromissos` lista e cadastra. `PUT/DELETE
  /fluxo/compromissos/{id}` edita e remove. A API guarda título, dias da semana
  (segunda = 0) e intervalo local em `compromissos_fixos`, por estudante.
  Cada compromisso repete semanalmente, com início e fim no mesmo dia.
- `GET /fluxo/prazos/hoje` e `GET /fluxo/prazos/proximos?dias=7` recebem
  `data_referencia` no calendário local do navegador. O segundo endpoint
  inclui o dia inicial. A tela exibe hoje uma vez e mantém o painel dos sete
  dias entre amanhã e o sétimo dia, inclusive. A ordem cronológica vem da API,
  com desempate por dificuldade ou prioridade e título. As datas civis são
  exibidas sem deslocamento de fuso. A consulta é refeita ao reabrir a Agenda,
  ao voltar o foco à janela e após a mudança de dia.
- O Research expande os compromissos para a semana planejada e combina a
  ocupação recorrente com os eventos importados do Google Calendar ao
  calcular janelas livres. A rotina do onboarding delimita as janelas candidatas.
  Os prazos materiais e as metas alimentam a priorização por urgência e
  dificuldade. A integração externa continua em modo de leitura.
- A suíte direcionada de API teve 90 testes aprovados e 1 teste de pgvector
  pulado. O Chrome com a API real e SQLite isolado cobriu CRUD, persistência,
  isolamento, preenchimento inválido, confirmação e cancelamento por teclado,
  prazos em UTC−3, limites do intervalo, atualização após editar material,
  proteção de rota, tema e larguras de 390 e 1440 px. Typecheck, build e
  `git diff --check` passaram. Validação formal pelo Figma, PostgreSQL e
  integração ao vivo com Google Calendar seguem pendentes.
- Para separar a #121, reúna a página e o módulo `compromissos`, esta seção,
  a nova entrada na tabela de rotas e os trechos de destino ativo e estilo
  de `AppShell.tsx` e `app-shell.css`. O restante do shell pertence à #116.

### #122 · Plano semanal

- A rota autenticada `/plano` busca `GET /fluxo/plano/confirmado?semana_inicio=…`.
  A seleção parte da segunda-feira da semana local e consulta semanas adjacentes
  por data. Se a semana ainda não tiver plano, o estudante pode pedir uma proposta
  com `POST /fluxo/plano`. A grade exibe sete colunas ordenadas por horário no
  desktop e uma lista por dia no celular. A carga cognitiva vem de cada bloco.
- Em `api/app/modules/fluxo/service.py`, `gerar_plano`, `_executar` e `_research`
  passam estudante, semana e escalas do último check-in ao Maestro.
  `agentes/maestro.py::Maestro.planejar` orquestra os agentes no mesmo processo.
  Eles trocam contratos de `agentes/contratos.py`, como `ContextoEstudante`,
  `PropostaGrade`, `ResultadoValidacao` e `MensagemFinal`. O pedido textual,
  quando existe, passa primeiro pelos guardrails.
- `agentes/research/agente.py::AgenteResearch.montar_contexto` monta as janelas
  com perfil, cronotipo, sono, refeições e expediente, expande compromissos
  fixos e cruza a ocupação com eventos importados do Google Calendar quando
  disponíveis. Também recupera o acervo e o check-in.
  `research/circadiano.py::calcular_indice_capacidade` combina energia (0,5),
  sono (0,1) e estresse invertido (0,1), já normalizados, com base 0,2.
- `agentes/analysis/agente.py::AgenteAnalysis.propor` usa as janelas e a
  demanda. `analysis/prioridade.py::ordenar` ordena pelos prazos e dificuldade.
  `analysis/alocacao.py` tenta pico e depois neutro para carga alta. Para carga
  baixa, tenta vale, neutro e depois pico. O bloco precisa ocorrer antes do
  prazo. Urgência e dificuldade podem aumentar o número de blocos.
  `analysis/pomodoro.py::ritmo` usa a capacidade para escolher foco e pausa.
  A diretiva determinística do Maestro entra em redução de danos
  quando a fadiga é 5/5 ou o índice fica abaixo do limiar configurado.
- `agentes/validation.py::validar` verifica conflitos, integridade circadiana
  e sobrecarga. `Maestro._loop` devolve violações ao Analysis para um número
  limitado de reajustes. A interface só habilita confirmação para proposta
  aprovada e exibe as violações devolvidas pelo servidor.
- Com `MAESTRO_LLM=true`, partes como o gatekeeper, a justificativa do
  Analysis e a abertura de Communication podem usar modelo. `Maestro._justificar`
  só enriquece grade aprovada. `Maestro._comunicar` usa `mensagem_padrao` como
  fallback. Com `MAESTRO_LLM=false`, a geração local usa as regras e devolve a
  mensagem determinística. A tela exibe justificativas e fontes quando a API
  as devolve.
- `POST /fluxo/plano/recalcular` reaproveita o fluxo da #119. O servidor
  devolve o plano vigente, a proposta e o resumo de mudanças. Por check-in, usa
  as escalas mais recentes. Para sessões não cumpridas, recebe IDs selecionados
  e restringe as janelas a partir do dia atual. Essa rota mantém o plano salvo.
  O estudante pode manter o plano anterior ou usar **Confirmar plano**.
  `POST /fluxo/confirmar` persiste apenas no repositório do StudyBuddy, como
  previsto pela ADR-0007. Nenhuma operação de calendário externo é feita pela tela.
- A impressão em `@media print` usa A4 paisagem com fundo branco, cabeçalhos
  por dia e horários, ocultando navegação, ações e justificativas expansíveis.
  O modo compacto é acionado quando algum dia tem mais de nove blocos.
- A suíte direcionada de API teve 86 testes aprovados com SQLite e dependências
  de teste. Chrome com FastAPI real, SQLite isolado e Maestro determinístico
  verificou autenticação, isolamento, geração, confirmação, recarga, adaptação
  e preservação da versão salva após recusa de redistribuição e falha de rede
  controlada. Os PDFs do Chrome de 9 e 84 blocos tiveram uma folha A4 cada,
  com todos os horários extraídos e fonte mínima de 8 e 7,5 pontos,
  respectivamente. O cenário de 84 blocos
  foi preparado para testar a impressão, sem medir a capacidade dos agentes.
  Figma, PostgreSQL, Google Calendar ao vivo e modelos reais seguem pendentes.
- Para separar a #122, inclua `web/src/app/plano/page.tsx`, o módulo
  `web/src/modules/plano/` e este registro. No serviço e nos tipos de fluxo,
  selecione somente os trechos de plano semanal e a validação compartilhada.
  Em `RecalculoCheckin.tsx`, separe os imports e a reutilização da regra do
  restante do componente entregue na #119.

### #123 · Assistente

- A rota `/` mantém as mensagens em memória enquanto a página está aberta.
  Cada envio faz `POST /assistente/perguntar` com a pergunta de 3 a 1.000
  caracteres e o pipeline escolhido. `GET /assistente/info` fornece o pipeline
  inicial, modelos, configuração de busca e publicação ativa. Uma nova tentativa
  repete a pergunta com o mesmo pipeline. Cancelar interrompe a espera local.
- `api/app/modules/assistente/router.py` resolve o estudante pelo token da
  sessão. `assistente/service.py::responder` aplica guardrails, seleciona
  `classico` ou `agentes` e encaminha perguntas sobre documentos ao acervo
  quando o roteamento de `agentes/triagem.py` encontra materiais indexados.
  Perguntas de técnica de estudo podem seguir pela base científica mesmo
  quando o estudante tem documentos no acervo.
- O gerador usa Ollama por `rag/llm.py`. O padrão de geração é
  `OLLAMA_LLM_MODEL=qwen3:8b`. A Triagem tem `OLLAMA_TRIAGEM_MODEL`
  próprio, também `qwen3:8b` por padrão. A configuração fica em
  `api/app/core/config.py` e inclui `OLLAMA_BASE_URL`,
  `OLLAMA_EMBEDDING_MODEL`, `TOP_K`, `PORTEIRO_TAU` e timeouts.
  O embedding padrão é `bge-m3`. A recuperação de artigos usa o modelo
  e a versão da publicação ativa quando configurados.
- `rag/repository.py::buscar` consulta `rag.chunks` no PostgreSQL com pgvector
  e ordena pelo operador L2, com HNSW no índice. A pontuação comparada ao
  limiar é a distância L2 ao quadrado. O padrão é cinco trechos por busca.
  No multiagente, `agentes/planejador.py::reunir_evidencias` busca até três
  trechos por consulta adicional da Triagem, filtra resultados acima do limiar, elimina
  duplicatas e aplica o orçamento padrão de oito trechos no contexto.
- O upload confirmado da #120 associa o material ao estudante. Em
  `multimodal/repositorio_materiais.py`, `_fatiar_texto` divide o conteúdo por
  página em trechos de até 500 caracteres, com sobreposição de 50.
  `RepositorioMateriaisPgvector.buscar` consulta `app.material_trechos` com
  filtro explícito de `estudante_id` e contexto de RLS na transação. O
  navegador envia a pergunta com a sessão e não seleciona a coleção por ID.
- `rag/fontes.py::formatar_trechos` prepara fragmentos numerados para os
  prompts da base científica. `multimodal/consulta_material.py` acrescenta
  arquivo, página e identificador de trecho no contexto dos documentos,
  avalia injeção indireta e encapsula a pergunta e o contexto como dados.
  O prompt de materiais orienta a responder apenas a partir dos fragmentos
  e a citar arquivo e página. `rag/verificador.py::verificar` confere as
  referências contra os fragmentos fornecidos. Essa conferência verifica
  citações, sem avaliar a correção de cada afirmação.
- A interface usa `origem_fonte`, `fontes`, `referencias`, `sem_evidencia`,
  `verificacao` e `veredito`. As citações numeradas vêm de
  `verificacao.citadas`, cruzadas com as fontes devolvidas, e a lista
  de consulta usa os metadados reais de cada fonte. O contrato traz páginas
  nas citações verificadas de materiais, sem fornecer trechos para abrir
  como prévia. Respostas são renderizadas em React, com Markdown limitado
  e links do texto do modelo desativados. Links bibliográficos vêm de
  DOI e URL HTTP(S) no campo de referência.
- Longe do limiar da base de artigos, a API pode responder com
  `sem_evidencia=true`. No acervo, falta de trechos ou distância excessiva
  pode gerar recusa antes da geração. O modelo pode recusar por insuficiência
  após ler o contexto. Guardrails também podem recusar por política. A tela
  apresenta recusa em tom neutro e sinaliza separadamente indisponibilidade,
  timeout e resposta HTTP com corpo inesperado. Ela não imprime corpos de
  erro nem detalhes brutos do rastro interno.
- A equipe mede recuperação e geração separadamente em
  `pesquisa/metricas/{recuperacao,geracao}/metrics.py`. O relatório
  `pesquisa/relatorio/03-por-que-metricas-no-rag.md` registra, em um gabarito
  histórico com 18 perguntas válidas, Hit@3 de 0,44 com embedding offline
  por hash e 1,00 com bge-m3, ambos com chunk 500 e k=3. Esses valores são
  da comparação registrada, sem medir a interface da #123 ou a publicação
  ativa. Os relatórios comparativos ficam em `pesquisa/metricas/relatorios/`.
- A suíte direcionada teve 168 testes aprovados e um pulado por exigir
  PostgreSQL com pgvector. Os testes de material verificaram a API com
  recuperação e geração controladas, inclusive isolamento entre contas.
  Os cenários controlados de Ollama verificaram HTTP 503 e 504. Uma consulta
  autenticada com o código real do pipeline, SQLite para a conta e sem DSN
  vetorial retornou HTTP 503. O Ollama local estava indisponível. A validação
  ponta a ponta de upload, indexação e resposta com os modelos e pgvector
  reais continua pendente, assim como a conferência formal pelo Figma.
- No Chrome, a API local autenticou a conta, devolveu 401 sem sessão e 422
  para pergunta inválida. A consulta real de teste devolveu recusa do
  guardrail. Respostas HTTP controladas verificaram origem, referência com
  página, remoção de citação fora das fontes, texto seguro, ausência de
  evidência, erro técnico, retomada e resposta incompleta. O fluxo de
  conversa passou em 390 e 1440 px, com teclado, temas e cancelamento.
- A separação da #123 inclui `web/src/app/page.tsx`, os arquivos do módulo
  `assistente`, esta seção e o parâmetro para controlar links no Markdown
  compartilhado. O comportamento padrão desse renderizador pertence à #122.

### #124 · Modo real por padrão e estados de erro

- `web/src/lib/modo.ts` passa a adotar `real` sempre que `NEXT_PUBLIC_API_MODE` não for
  explicitamente `"mock"`. `.env.example`, `README.md`, `conhecimento.md` e este guia refletem
  o novo padrão. Em modo `mock`, `AppShell` exibe aviso explícito de dados simulados locais,
  mantendo compatibilidade com as fixtures existentes de desenvolvimento e testes.
- `web/src/lib/api.ts` amplia `ApiError` com `codigo`, `categoria`, `requestId` e `recuperavel`,
  aceitando tanto os formatos atuais do FastAPI (`{detail}` textual, lista 422 do Pydantic,
  `204` vazio e `text/plain`) quanto o envelope global previsto na #127
  (`{codigo, mensagem, request_id}` na raiz ou aninhado, além do header `X-Request-ID`).
  A issue #127 segue aberta no backend para handlers globais e diagnóstico completo em `/health`.
- O cliente HTTP sanitiza mensagens antes de exibi-las, bloqueando stack traces, nomes de
  exceções internas, URLs de infraestrutura, strings de conexão, tokens Bearer, identificadores
  internos e corpos HTML/JSON brutos. Respostas HTTP 200 vazias ou com estrutura inválida em
  `/assistente/perguntar`, `/multimodal/extrair` e `/multimodal/checkin-audio/extrair` são
  tratadas como `RESPOSTA_INVALIDA`, sem falha de renderização.
- Falhas de conexão (`status = 0`), indisponibilidade (`502`/`503`) e timeout (`408`/`504`)
  preservam a sessão local e nunca provocam logout indevido nem fallback silencioso para mocks.
  Apenas `401` em rota autenticada (ou expiração do prazo local em `sessao.ts`) limpa a sessão,
  redireciona preservando `?volta=` e sinaliza `Sessão expirada` em `/entrar`.
- O componente compartilhado `AvisoErro` (`web/src/modules/fluxo/components/AvisoErro.tsx`)
  padroniza alertas, protocolo `Código para suporte: <request_id>` e ações de recuperação em
  cadastro/login, conta, onboarding, check-in manual e por voz, materiais/upload, compromissos/prazos,
  planejamento semanal e assistente, preservando entradas digitadas, áudio gravado em memória,
  dados já carregados, revisões multimodais e propostas de plano não confirmadas.
- `web/src/modules/plano/processamento.ts` diferencia no planejamento e no recálculo do check-in
  quatro estados distintos a partir do `rastro` do Maestro e de `MODO`: processamento com modelo
  de linguagem, processamento determinístico previsto pela arquitetura (`MAESTRO_LLM=false`),
  degradação controlada para fallback determinístico quando o modelo falha e modo `mock`.
  Funcionalidades dependentes de serviços ausentes (Ollama em voz/upload/assistente e OAuth do
  Google Calendar no onboarding) exibem avisos explícitos de indisponibilidade a partir de
  `/health` e `/fluxo/agenda/oauth-url`.
- Na investigação de mocks, `node scripts/sincronizar-mocks.mjs --check` apontou duas divergências
  preexistentes fora do escopo da #124: `src/mocks/communication/evidencias.json` ficou defasado
  após a renomeação de fontes em `pesquisa/fixtures/communication/evidencias.json` no commit `a936c00`
  (família `COMMUNICATION`, não importada pelas telas), e `src/mocks/index.ts` acusa diferença de
  fim de linha no Windows (`core.autocrlf=true` em checkout CRLF contra `join("\n")` no script).
  `python web/scripts/validar-mocks.py` validou 20 mocks com 0 falhas.
- No Chrome headless real via CDP, 26 verificações passaram com a API local efetivamente desligada
  (rotas públicas e autenticadas, preservação de dados e sessão, ausência de mocks, temas claro e
  escuro, 390 e 1440 px), 33 verificações passaram na recuperação da API, regressão integrada de
  #116 a #123 com FastAPI + SQLite isolado + Maestro determinístico e cenários HTTP controlados
  (contrato #127, sanitização de 500/stack trace/DSN/Bearer e HTML 200 inválido, timeout 504,
  cancelamento, preservação de proposta e revisão multimodal em 503, manutenção de prazos já
  carregados e revogação real de sessão 401), além da verificação em modo `mock` explícito.
  `npx tsc --noEmit`, `npm run build` (em `real` padrão e `mock`) e `git diff --check` passaram.
  Na suíte `pytest` do backend, 580 testes passaram, 28 foram pulados e restaram apenas as 4 falhas
  preexistentes de hash CRLF nos dois PDFs de fixture no Windows.
- Para separar o commit da #124, agrupe `web/src/lib/modo.ts`, `web/.env.example`, os trechos de
  modo nos guias (`README.md`, `conhecimento.md`, `web/README.md`), `AvisoErro.tsx`,
  `processamento.ts`, os estilos `.falha--bloco`/`.aviso-servico`/`.nota-processamento` em
  `globals.css`, a ampliação de `ApiError`/sanitização em `web/src/lib/api.ts`, o aviso de
  expiração em `web/src/lib/sessao.ts` e a integração de `AvisoErro`, consulta de saúde e
  preservação de estado nos módulos entregues nas issues #116 a #123.
