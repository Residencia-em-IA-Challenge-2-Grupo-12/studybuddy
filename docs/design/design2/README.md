# design2 — protótipo implementado

Segunda iteração do redesenho visual do StudyBuddy, construída diretamente no app
Next.js (React). Diferente da [`design1`](../design1/), que é um mockup estático em HTML/CSS,
esta rodada foi aplicada sobre a estrutura real do app e as capturas vêm das telas em
execução. A base é o commit `fd3a2ef`.

Esta pasta cobre as issues **#105 a #114** do épico 9: identidade e tema claro/escuro,
navegação, cadastro/login/conta, onboarding, check-in, materiais e upload, compromissos,
plano com justificativas e impressão, e assistente com recusas e erro técnico.

## Direção visual

**Caderno de laboratório**: papel frio, tinta quase preta e um único acento marinho. A
interface lê como um caderno de anotações de pesquisa, não como um painel administrativo.

- **Paleta**: papel `#edf0ea`, tinta `#171c1d`, acento `#163e5c` no claro; superfícies
  elevadas e acento `#9fc1dd` no escuro. Os estados semânticos (sucesso, atenção, erro e
  recusa) ficam reservados para estado real.
- **Tipografia**: duas famílias. Uma serifada editorial (`Iowan Old Style`, `ui-serif`,
  Palatino, Georgia) nos títulos e na resposta longa; a sans do sistema na interface. Três
  tamanhos de corpo: `1rem`, `0.875rem` e `0.8125rem`. O `h1` de cada página e a marca do
  cabeçalho ficam fora dessa escala.
- **Composição**: o `h1` carrega a abertura de cada tela. O assistente abre direto no
  formulário, sem hero de marketing. As seções são separadas por fio e espaço, não por
  cartões aninhados.
- **Tema**: `prefers-color-scheme` define o padrão e o botão “Tema escuro/claro” grava a
  escolha em `localStorage`. O atributo `data-tema` no `<html>` vence o sistema.

## Navegação

O cabeçalho global aparece em todas as rotas. A marca leva ao assistente; os destinos são
**Assistente**, **Fluxo de estudo**, **Materiais**, **Compromissos** e **Conta**. Upload é
uma etapa de Materiais, não um destino separado.

| Destino | Rota | Observação |
|---|---|---|
| Assistente | `/` | Pergunta, resposta, fontes e detalhes técnicos. |
| Fluxo de estudo | `/onboarding` | Onboarding, check-in e plano; a casca numera os 4 passos. |
| Materiais | `/materiais` | Acervo, cadastro manual e entrada para o upload. |
| Upload | `/upload` | Etapa de envio, revisão e confirmação do acervo. |
| Compromissos | `/compromissos` | Rotina fixa e prazos de hoje e dos próximos 7 dias. |
| Conta | `/conta` | Perfil, dados, consentimento e exclusão. |

## Telas e estados

| Arquivo | Tela | Estado |
|---|---|---|
| [`capturas/assistente-vazio-desktop.png`](capturas/assistente-vazio-desktop.png) | Assistente | vazio |
| [`capturas/assistente-resposta-desktop.png`](capturas/assistente-resposta-desktop.png) | Assistente | resposta com fontes e citações |
| [`capturas/assistente-erro-desktop.png`](capturas/assistente-erro-desktop.png) | Assistente | API fora do ar |
| [`capturas/assistente-vazio-desktop-escuro.png`](capturas/assistente-vazio-desktop-escuro.png) | Assistente | vazio, tema escuro |
| [`capturas/onboarding-desktop.png`](capturas/onboarding-desktop.png) | Onboarding | cronotipo, sono e refeições |
| [`capturas/onboarding-desktop-escuro.png`](capturas/onboarding-desktop-escuro.png) | Onboarding | tema escuro |
| [`capturas/check-in-desktop.png`](capturas/check-in-desktop.png) | Check-in | escalas e horas de sono |
| [`capturas/check-in-desktop-escuro.png`](capturas/check-in-desktop-escuro.png) | Check-in | tema escuro |
| [`capturas/materiais-desktop.png`](capturas/materiais-desktop.png) | Materiais | acervo, cadastro manual e envio |
| [`capturas/materiais-desktop-escuro.png`](capturas/materiais-desktop-escuro.png) | Materiais | tema escuro |
| [`capturas/upload-desktop.png`](capturas/upload-desktop.png) | Upload | envio de PDF ou imagem |
| [`capturas/upload-revisao-desktop.png`](capturas/upload-revisao-desktop.png) | Upload | revisão da extração |
| [`capturas/plano-desktop.png`](capturas/plano-desktop.png) | Plano | mensagem do mentor e grade |
| [`capturas/plano-justificativa-desktop.png`](capturas/plano-justificativa-desktop.png) | Plano | justificativa de um bloco com fontes |
| [`capturas/plano-reprovado-desktop.png`](capturas/plano-reprovado-desktop.png) | Plano | violações e ajuste |
| [`capturas/plano-reducao-desktop.png`](capturas/plano-reducao-desktop.png) | Plano | redução de danos, aceitar ou manter |
| [`capturas/plano-confirmado-desktop.png`](capturas/plano-confirmado-desktop.png) | Plano | confirmado, sem sincronizar o Calendar |
| [`capturas/plano-desktop-escuro.png`](capturas/plano-desktop-escuro.png) | Plano | tema escuro |
| [`capturas/plano-impressao-desktop.png`](capturas/plano-impressao-desktop.png) | Plano | versão de impressão (`@media print`) |
| [`capturas/cadastro-desktop.png`](capturas/cadastro-desktop.png) | Cadastro | consentimento LGPD |
| [`capturas/login-desktop.png`](capturas/login-desktop.png) | Login | entrada |
| [`capturas/login-erro-desktop.png`](capturas/login-erro-desktop.png) | Login | senha incorreta |
| [`capturas/conta-desktop.png`](capturas/conta-desktop.png) | Conta | perfil, dados e consentimento |
| [`capturas/conta-exclusao-desktop.png`](capturas/conta-exclusao-desktop.png) | Conta | confirmação de exclusão |
| [`capturas/compromissos-desktop.png`](capturas/compromissos-desktop.png) | Compromissos | rotina fixa e próximos 7 dias |
| [`capturas/compromissos-desktop-escuro.png`](capturas/compromissos-desktop-escuro.png) | Compromissos | tema escuro |

As versões mobile estão em `capturas/*-mobile.png`; cada tela principal mantém a ação
primária na linha inteira e a navegação sem rolagem horizontal.

## Componentes e padrões

- **Cabeçalho global** ([`SiteHeader.tsx`](implementacao/web/src/app/SiteHeader.tsx)):
  símbolo, marca serifada, cinco destinos e alternância de tema.
- **Tema** ([`TemaToggle.tsx`](implementacao/web/src/app/TemaToggle.tsx)): `localStorage`,
  `prefers-color-scheme` e `data-tema`.
- **Passos do fluxo** ([`PassoShell.tsx`](implementacao/web/src/modules/fluxo/components/PassoShell.tsx)):
  `01 Onboarding`, `02 Check-in`, `03 Materiais`, `04 Plano`, com fio ativo e
  `aria-current="step"`.
- **Controles**: um segmentado para modo e escalas, não uma parede de botões. Ação primária
  única por seção; no celular ela ocupa a linha inteira.
- **Assistente**: corpo em serifada, fontes com fio de citação, detalhes técnicos em
  disclosure, recusa neutra e erro técnico com comando de recuperação.
- **Plano**: grade de sete colunas no desktop e lista por dia no celular; cada bloco abre a
  justificativa com as fontes; estados de reprovado, redução e confirmado; impressão em
  `@media print`; confirmação sem sincronizar o Google Calendar.
- **Materiais e upload**: `/materiais` reúne acervo, cadastro manual e a entrada para
  `/upload`, que é a etapa de envio, revisão e confirmação no acervo.
- **Compromissos**: rotina fixa editável e agenda vertical dos próximos 7 dias, com aviso de
  dia cheio.
- **Conta**: perfil, dados, exportação em JSON, consentimento e exclusão com confirmação
  explícita (“digite EXCLUIR”).

## Acessibilidade e responsividade

- Alvos de toque principais de 44px e foco visível em todos os controles.
- Contraste AA nos dois temas; `--tinta-secundaria` sobre `--papel` fica em cerca de 5,7:1
  no claro e acima de 7:1 no escuro.
- Atalho “Pular para o conteúdo”, `aria-current` correto na navegação e no fluxo.
- `prefers-reduced-motion` respeitado; transições nomeiam propriedades explícitas.
- Sem rolagem horizontal em 390px.
- Nenhum texto abaixo de 13px acima da dobra.

## Como reproduzir

A pasta [`implementacao/`](implementacao/) é um snapshot dos arquivos da rodada, espelhando
os caminhos de `web`. Para rodar a partir de um checkout na base `fd3a2ef`:

```sh
cp -R docs/design/design2/implementacao/web/src/. web/src/
cp -R docs/design/design2/implementacao/web/public/. web/public/
cd web && npm run build && npm run start -- -p 3100
```

As capturas foram feitas com Chrome headless e o protocolo DevTools. O script e os seeds
estão em [`ferramentas/`](ferramentas/):

```sh
# Chrome com depuração remota em 9223 e o app em 3100
node ferramentas/cdp-shot.mjs \
  --url=http://localhost:3100/plano \
  --width=1440 --height=900 \
  --seedFile=ferramentas/seed-completo.js \
  --out=capturas/plano-desktop.png --full=true
```

- `seed-contexto.js`: preenche o onboarding para abrir o check-in.
- `seed-completo.js`: preenche contexto, check-in e materiais para abrir o plano.
- `acao-resultado.js`: intercepta `/assistente/perguntar` com uma resposta de exemplo.
- `acao-erro.js`: envia a pergunta sem backend para capturar o estado de erro.
- `acao-fixture.js`: abre a revisão da extração no upload.
- `--media=print` no `cdp-shot.mjs`: captura a versão de impressão sem o cabeçalho nem as
  ações.

Para os estados do plano, o mock lê `localStorage["studybuddy.cenario"]`:
`valida`, `reprovado`, `reducao_danos` e `sobrecarga`. A própria tela tem um seletor de
demonstração no topo.

## Arquivo único

[`studybuddy2.html`](studybuddy2.html) é a versão de envio: CSS, telas, logo e JavaScript
embutidos, sem requisições externas. Abre direto por `file://`, inclusive em outro
computador; a entrada é o **mapa do protótipo** e as telas usam hash
(`#/plano?estado=reprovado`, `#/login?erro=1`, `#/conta?excluir=1`).

Para regerar depois de alterar o app:

```sh
# app em 3100 e Chrome com depuração em 9223
node gerar-studybuddy2.mjs
```

O gerador captura as telas renderizadas, incorpora o CSS e o logo e monta o roteador de
estados. As fontes são as do sistema, então não há dependência de rede.

## Escopo e limites

- O fluxo, o upload e a conta usam o **modo mock**; não há autenticação real nem persistência
  de conta no backend.
- A conta é de demonstração (Bob Const); exportação e exclusão limpam o `localStorage`.
- O plano confirma localmente e **não sincroniza com o Google Calendar**.
- Não há arquivo no Figma. Esta pasta é o artefato de design, com tokens, capturas, mapa da
  jornada e o código de referência.

## Cobertura do épico 9

- **9.0** tokens, tipografia, componentes, tema claro/escuro, logo, contraste e PNGs. A
  biblioteca no Figma segue pendente.
- **9.1** navegação comum, mapa da jornada e estados de vazio, carregando, erro e bloqueio.
- **9.2** cadastro com consentimento, login com erro e conta com exclusão confirmada.
- **9.3** onboarding com cronotipo, sono/refeições e Calendar somente leitura.
- **9.4** check-in com escalas, horas de sono e continuidade para materiais.
- **9.5** materiais e upload no mesmo fluxo, com processamento, revisão e recusa.
- **9.6** compromissos fixos e prazos de hoje e dos próximos 7 dias.
- **9.7** plano com justificativa por bloco, estados e impressão, sem sincronizar o Calendar.
- **9.8** assistente com fontes, recusas neutras e erro técnico.
- **9.9** rotas navegáveis; o teste com as personas ainda precisa ser realizado e registrado
  em [`../teste-personas.md`](../teste-personas.md).

**Pendente:** publicar a biblioteca no Figma e colar o link nas issues #105–#113; rodar o
teste com Lucas, Lisa e Bob.
