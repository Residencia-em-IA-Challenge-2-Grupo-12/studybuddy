# Alterações aplicadas — protótipo

Registro da rodada de revisão do redesenho visual. As telas, os tokens em
[`estilo.css`](estilo.css) e as capturas em [`capturas/`](capturas/) refletem este estado.

## Adaptação ao épico 9 (issues #105 a #114)

- O `index.html` virou o mapa da jornada e a porta de entrada do protótipo, com links para
  todos os estados (9.1 e 9.9).
- `00-fundamentos.html` reúne tokens, tipografia, componentes, contraste e a tabela de
  equivalência com `web/src/app/globals.css` (9.0).
- Entrada: `cadastro.html` ganhou o texto completo do consentimento em `<details>` e
  `login.html?erro=1` mostra o erro inline com `aria-invalid` e `aria-describedby` (9.2).
- `conta.html` concentra perfil, dados, consentimento e exclusão com diálogo de confirmação
  explícita (“digite EXCLUIR”) (9.2).
- `onboarding.html` passou a ter três passos reais: cronotipo, sono/refeições e Google Calendar
  somente leitura, com estados de conexão, permissão negada e conectado (9.3).
- `check-in.html` reúne energia, estresse e sono em uma tela, com check-in falado simulado e
  os resultados “plano mantido” e “propomos um ajuste” (9.4).
- `materiais.html` cobre lista por disciplina, cadastro manual, processamento com etapas
  nomeadas, revisão item a item, recusa neutra e falha técnica (9.5).
- `compromissos.html` substitui a antiga tela de provas: compromissos fixos recorrentes,
  prazos de hoje e dos próximos 7 dias em agenda vertical e aviso de dia cheio (9.6).
- `plano.html` substitui a antiga agenda: mensagem do mentor, grade no desktop, lista no
  celular, justificativa por bloco com fontes, estados reprovado/redução/confirmado,
  confirmação sem sincronizar com o Calendar e versão de impressão (9.7).
- `assistente.html` cobre conversa com citações e fontes, estado vazio, recusa em `--recusa`
  e erro técnico em `--erro` (9.8).
- A navegação principal passou a ter cinco destinos (Hoje, Plano, Materiais, Compromissos e
  Assistente); Ciclo, Bem-estar e Conta ficam na barra lateral e no avatar.
- Tokens centrais renomeados para os nomes do CSS atual: `--fundo` → `--papel` e `--tinta-2`
  → `--tinta-secundaria`. `--recusa` foi adicionado aos dois temas.
- `capturar.mjs` passou a exportar os estados por query string e os diálogos.
- A navegação virou SPA com `router.js`: links e formulários internos trocam o conteúdo do
  `<body>` sem recarregar, atualizam título, foco, URL e histórico e chamam
  `StudyBuddy.iniciar()` para religar os comportamentos da nova tela. Em `file://` a navegação
  continua multipágina.
- `gerar-unico.mjs` produz [`studybuddy.html`](studybuddy.html): arquivo único com CSS, JS,
  as 14 telas, os logos e as fontes em data URI, com router por hash (`#/hoje`,
  `#/plano?estado=reprovado`) que funciona inclusive abrindo o arquivo direto no navegador,
  sem requisições externas.

**Pendente:** link da biblioteca no Figma nas issues e teste com as personas. Os PNGs já foram
regerados em [`capturas/`](capturas/).

## Conteúdo e dados

- A meta do ciclo foi corrigida: o hero fala em fechar as 12 sessões e o chip virou **meta: 12
  sessões**; `9 de 12 concluídas · 75%` no Ciclo.
- O filtro de prazos abre em **Todos os prazos**, coerente com a lista.
- Inglês Técnico passou a ter próxima prova em **Sex, 27 nov**, igual a Provas. O callout do
  Ciclo fala em **3 avaliações em 7 dias**.
- Cronotipo unificado em **19h às 22h** no onboarding e em Bem-estar.
- Cópias ajustadas: `processado em até 60 segundos`, `Meta: menos de 5% das sessões no horário
  de sono`, `Cada mudança vem com o motivo` e a sexta-feira da agenda alinhada ao Hoje
  (Cálculo 19h, História 20:45, Revisão 22h).

## Cores e semântica

- Mapa único de matéria → cor: Cálculo índigo, História mostarda, Estatística verde, Física
  terracota e Inglês ameixa, aplicado em Hoje, Ciclo, Provas e Materiais.
- Chips de energia/estado em Hoje ficaram neutros para não competir com a cor da matéria.
- O card de destaque ganhou borda própria no tema escuro, recuperando a hierarquia.
- Swatches do [`index.html`](index.html) sincronizados com os tokens reais.

## Semana e agenda

- Calendário, gráfico e agenda passaram a começar na segunda-feira.
- Rótulos do gráfico corrigidos e alturas proporcionais aos valores do `aria-label`.
- Calendário mostra os dias de outubro e dezembro como células fora do mês.
- Agenda ganhou navegação de semana (anterior, próxima e Hoje), grade até 23h e vista de dia com
  lista no celular.
- A carga da semana subiu para antes da tabela no mobile do Ciclo.

## Acessibilidade

- Tokens ajustados: `--tinta-3` `#64666d`, `--acento-escuro` `#b23d0b`, `--cat-mostarda`
  `#7d5f00` e `--cat-rosa` `#8a5a58`; pares de texto e chips acima de 4,5:1.
- Ícones de topo, avatar, período e links da navegação em 44px; topbar mobile alinhada à direita.
- Login e cadastro ganharam mostrar/ocultar senha e regras persistentes abaixo do campo.
- Removido o CTA duplicado de criar conta no login.
- Notificações com estado explícito de **permissão pendente**; exclusão de conta em **zona de
  risco** separada.

## Mobile

- Navegação principal em barra inferior com seis destinos e rótulos curtos.
- Correção do alinhamento da barra: o breakpoint de tablet trocava para `flex` e o mobile não
  voltava para `grid`; agora são seis colunas iguais.
- Agenda em vista de dia, Materiais sem truncar nomes de arquivo, filtros de Provas sem overflow.

## Topo

- O cabeçalho `.topo__acoes` passou a ser condicional por `data-tela`: Hoje mantém período,
  notificações e estudante; Materiais mantém só a busca; Conta mantém só o botão de tema; as
  demais telas internas ficam apenas com título e subtítulo.
- O botão de tema saiu do topo das telas internas; continua disponível nas telas de entrada,
  no mapa da jornada e nos fundamentos.
- `check-in.html` usa `data-tela="hoje"` e por isso recebe o mesmo conjunto de Hoje.

## Hoje

- O card “Sessões na semana” saiu da tela.
- A tela passou a uma grade única em três linhas: “Ciclo da semana” em 2/3 e “Pomodoro” em
  1/3; “Como você está agora?”, “Calendário” e “Próximos 7 dias” em três colunas; “Sessões de
  hoje” em largura total.
- O Pomodoro ganhou anel de progresso SVG em volta do tempo, tempo em Manrope Extrabold,
  seletores de foco/pausa em duas colunas, botão pílula e ações “Pular etapa” e “Zerar”.
- O card foi compactado, a frase de resumo saiu e um chime toca em loop ao fim de cada etapa
  até o botão principal (ou “Pular etapa”/“Zerar”) silenciar.
- Abaixo de 860px os cards empilham na ordem: Ciclo da semana, Pomodoro, Como você está agora,
  Calendário, Próximos 7 dias e Sessões de hoje.
- O topo da tela mantém apenas período, notificações e estudante; o avatar deixou de ser
  escondido no mobile.

## Ciclo semanal

- Saíram o card “Carga da semana” e o card informativo da lateral; a barra direita ficou só com
  “Limites de bem-estar”.
- O botão “Nova matéria” saiu do card “Matérias da semana”.
- O topo fica só com título e subtítulo.

## Compromissos

- O card “Compromissos fixos” saiu da coluna principal; adicionar e editar passam a ser
  acionados pelo Assistente.
- O card “Importar planilha (.csv)” saiu da coluna lateral.
- O topo fica só com título e subtítulo.

## Materiais

- O card “Enviar material” saiu do estado lista; o envio será migrado para o Assistente.
- A coluna lateral “Resumo gerado” saiu; a tela ficou em uma coluna, com “Seus materiais” em
  largura total.
- O topo mantém só o buscador.

## Assistente

- O campo do chat ganhou o botão + com menu de “Adicionar material” e “Adicionar compromisso
  fixo”, o microfone e o Enviar à direita. O microfone reaproveita `ligarVoz()` e preenche a
  pergunta com uma transcrição de demonstração.
- A tela passou a carregar os diálogos `enviar-material`, `material-manual` e `compromisso-fixo`.
- O envio abre um diálogo com a área de upload; o processamento e a revisão continuam em
  `materiais.html?estado=processando`.
- O chat, o card de resposta, as fontes e o campo passaram a ocupar a largura da página; o
  limite de 46rem e a medida de 65ch dos parágrafos foram removidos.
- A barra de estados do topo saiu; o campo de pergunta fica sempre visível e recusa/erro
  aparecem como mensagens na conversa. Os estados continuam acessíveis por `?estado=`, e
  enviar uma nova pergunta volta para a conversa.
- O topo fica só com título e subtítulo.

## Planejamento

- O card “Google Calendar” saiu da coluna lateral; a tela mantém “Esta semana” e “Fontes do plano”.
- O topo da tela fica só com título e subtítulo, sem ações.

## Bem-estar

- Saíram os cards “Seu cronotipo” e “Energia nos últimos 7 dias”; a grade passou a duas
  colunas com “Sono protegido”, “Limites de bem-estar”, “Notificações” e “Seus dados”.
- O botão “Exportar meus dados” e o bloco de zona de risco saíram de “Seus dados”.
- Os cards esticam na grade para igualar a altura dentro de cada linha.
- O botão “Ajustar limites” abre o diálogo `#ajustar-limites`, com sono, treino, carga máxima e
  pausas.
- O topo fica só com título e subtítulo.

## Conta

- O botão “Exportar meus dados” saiu de “O que fica na sua conta”.
- O card “Consentimento LGPD” virou “Gerenciar minha conta”, com um botão para a nova página.
- A “Zona de risco” e o card de ajuda saíram; a tela ficou em coluna única, com os três cards
  em largura total.
- O topo ganhou o botão de tema, também presente em “Gerenciar minha conta” e “Editar perfil”.

## Gerenciar conta

- Nova página `gerenciar-conta.html`, registrada no gerador e com `data-tela="conta"`.
- Reúne o consentimento LGPD, a zona de risco e os diálogos `revogar-consentimento` e
  `excluir-conta` (confirmação por digitação de EXCLUIR).
- Consentimento e zona de risco ficam empilhados em largura total, com o link de retorno acima.

## Editar perfil

- Nova página `editar-perfil.html` com nome, e-mail e troca de senha, acessível pelo botão
  “Editar” do perfil.
- Registrada no gerador e nas capturas.

## Paleta

- `--tinta` passou a `#231b26`; `--inverso` e `--destaque` a `#2b1e2e`, com hover `#1d1420` e
  borda de destaque `#412e45`.
- Barras de progresso e badges dentro de cards de destaque usam o laranja luminoso `#ff7b47`.
- Botões primários e o dia atual do calendário usam `#412e45` (`--inverso-controle`) para o
  ameixa ficar visível; superfícies inversas maiores seguem `#2b1e2e`.
- Papel, superfícies e acento principal seguem `#f2f2f0`, `#ffffff` e `#f05a1e`.

## Navegação

- O item “Plano” da barra lateral e o título “Plano semanal” passaram a “Planejamento” e
  “Planejamento semanal”; a URL e o arquivo continuam `plano.html`.

## Marca

- O símbolo passou do pássaro preenchido sobre disco escuro para o corvo em contorno
  (capelo, monóculo, livro e brilho laranja), com fundo transparente e versões clara e escura.
- Os lockups `logo-horizontal-claro.png` e `logo-horizontal-escuro.png` foram regerados a
  partir do novo símbolo; o lettering “StudyBuddy” foi mantido.
- `marca/gerar-corvo.py` gera o símbolo e os lockups a partir da referência em contorno;
  `marca/gerar-marca.py` ficou restrito aos wordmarks.

## Verificação

- `node capturar.mjs` regenerou as 97 capturas; a captura mobile da Assistente foi refeita após
  corrigir o overflow horizontal.
- `node --check app.js` passou.
- Todos os pares de contraste ajustados ficaram acima de 4,5:1.

## Pendências

- Estados vazios (Hoje sem sessões, Materiais sem arquivos, Provas sem prazos) e os estados de
  erro do protótipo antigo ainda precisam de telas próprias.
- Busca, sino, detalhe de sessão, filtros de prazos e navegação de semana continuam como
  demonstração visual neste mockup estático.
