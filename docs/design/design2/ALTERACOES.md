# Alterações aplicadas — design2

Registro da rodada de redesenho feita sobre o app Next.js na base `fd3a2ef`. Os arquivos
finais estão em [`implementacao/`](implementacao/), espelhando os caminhos de `web/src`.

## Adaptação ao épico 9

- **9.2** cadastro (`/cadastro`), login (`/login`) e conta (`/conta`) com consentimento LGPD,
  erro de senha, exportação em JSON e exclusão confirmada por digitação.
- **9.6** compromissos (`/compromissos`): rotina fixa editável, prazos de hoje e dos próximos
  7 dias, aviso de dia cheio e estado vazio.
- **9.7** plano: cada bloco abre a justificativa com as fontes; estados de reprovado, redução
  de danos (aceitar/manter) e confirmado; botão “Imprimir” e `@media print`; confirmação sem
  sincronizar o Google Calendar.
- **9.5** materiais e upload no mesmo fluxo: `/materiais` ganhou a entrada de envio e
  `/upload` virou a etapa de revisão, com link de volta ao acervo.
- **9.0** tema escuro com `prefers-color-scheme` e alternância manual persistida; símbolo da
  marca no cabeçalho; tokens escuros documentados em `tokens.css`.
- **9.1** navegação principal com Assistente, Fluxo de estudo, Materiais, Compromissos e
  Conta; Upload deixou de ser destino separado.
- Novas rotas: `/cadastro`, `/login`, `/conta`, `/compromissos`.
- [`studybuddy2.html`](studybuddy2.html) reúne as telas em um único arquivo para envio:
  CSS, logo e JavaScript embutidos, mapa inicial e navegação por hash. É gerado por
  [`gerar-studybuddy2.mjs`](gerar-studybuddy2.mjs).
- A base de estilo ganhou tokens de tema escuro, estilos de autenticação, conta, compromissos,
  justificativa do plano, estados e impressão.

**Verificação:** `npm run typecheck` e `npm run build` passam com 13 rotas estáticas; capturas
claras e escuras foram regeradas em [`capturas/`](capturas/).

**Pendente:** biblioteca no Figma e teste com as personas.

## O que mudou, por arquivo

| Arquivo | Alteração |
|---|---|
| [`web/src/app/globals.css`](implementacao/web/src/app/globals.css) | Tokens, tipografia, cabeçalho global, workbench do assistente, formulários, botões, resposta, recusa, erro, fluxo, materiais e grade do plano. |
| [`web/src/app/SiteHeader.tsx`](implementacao/web/src/app/SiteHeader.tsx) | **Novo.** Marca e navegação principal (Assistente, Fluxo de estudo, Upload), com `aria-current` por rota. |
| [`web/src/app/layout.tsx`](implementacao/web/src/app/layout.tsx) | Cabeçalho no layout, atalho “Pular para o conteúdo” e alvo de foco `#conteudo`. |
| [`web/src/app/page.tsx`](implementacao/web/src/app/page.tsx) | Barra do workbench com o seletor de modo; o formulário segue como ação principal. |
| [`web/src/modules/fluxo/components/PassoShell.tsx`](implementacao/web/src/modules/fluxo/components/PassoShell.tsx) | Passos numerados (`01`–`04`), rótulos em sentence case e fio ativo. |
| [`web/src/modules/multimodal/multimodal.css`](implementacao/web/src/modules/multimodal/multimodal.css) | Upload e revisão passam a usar os tokens do app; sem selos, cápsulas ou cartões aninhados. |
| [`web/src/modules/multimodal/components/FluxoUploadConfirmacao.tsx`](implementacao/web/src/modules/multimodal/components/FluxoUploadConfirmacao.tsx) | Título orientado à ação e modo como texto simples, sem badge. |

## Decisões de design

- **Paleta**: papel frio `#edf0ea`, tinta `#171c1d` e acento marinho `#163e5c`. O verde e o
  azul de sistema que existiam antes foram substituídos por um único acento.
- **Tipografia**: serifada editorial nos títulos e na resposta longa; sans do sistema na
  interface. Três tamanhos de corpo, sem passos intermediários.
- **Navegação**: um cabeçalho global resolve as páginas soltas. Os quatro passos do fluxo
  aparecem como sequência numerada dentro da casca de cada página.
- **Estados**: o status semântico virou texto tipográfico. Recusa continua neutra; erro
  técnico tem fio e comando de recuperação. Nenhum ícone decorativo.
- **Plano**: a semana virou uma tabela editorial de sete colunas no desktop e uma lista por
  dia no celular.
- **Upload**: mesma linguagem do app; dropzone tracejada, revisão com campo e evidência lado
  a lado, confirmação fixa no rodapé.
- **Mobile**: a ação principal ocupa a linha inteira; a navegação quebra em duas linhas sem
  overflow horizontal.

## Verificação

- `npm run typecheck` passou.
- `npm run build` passou (9 rotas estáticas).
- Capturas em 1440×900 e 390×844 no app em execução.
- `document.documentElement.scrollWidth === 390` em todas as rotas móveis.
- Nenhum `transition: all`; transições nomeiam propriedades.
- `prefers-reduced-motion` coberto pela regra global.

## Estado do repositório

Nesta rodada, a implementação está aplicada em `web/src` e `web/public` para permitir rodar o
app e gerar as capturas. O snapshot em [`implementacao/`](implementacao/) espelha esses
arquivos e pode ser copiado para um checkout na base `fd3a2ef` para reaplicar o redesenho.

## Pendências

- Tema escuro (`prefers-color-scheme`) e alternância manual.
- Logo do StudyBuddy no cabeçalho.
- Unificar `/materiais` e `/upload` num fluxo só.
- Cadastro, login, consentimento e rotas protegidas.
- Compromissos e prazos.
- Justificativa por bloco, aceitar/manter recálculo e versão para impressão do plano.
