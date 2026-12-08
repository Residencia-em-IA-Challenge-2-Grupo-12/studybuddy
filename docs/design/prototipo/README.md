# Protótipo do épico 9

Protótipo navegável do épico [9 — Design e prototipação](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/104),
com a linguagem visual do redesenho: painel claro, sidebar rotulada, cartões de
borda fina e laranja como acento. As telas e os estados cobrem as issues
[#105 a #114](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/105).

O conteúdo, os fluxos e a cobertura de estados seguem o épico do GitHub. Esta é a direção
visual aprovada.

## Como abrir

Na raiz desta pasta:

```sh
python3 -m http.server 8000
```

Depois abra `http://localhost:8000/index.html`. Também funciona abrir `index.html` direto no
navegador; servir por HTTP garante que as fontes carreguem igual em qualquer máquina.

O tema alterna pelo parâmetro `?tema=claro` / `?tema=escuro`; o botão aparece no mapa da
jornada, nos fundamentos, no onboarding, nas telas de entrada e em Conta.

Servido por HTTP, o protótipo funciona como SPA: o [`router.js`](router.js) intercepta links e
formulários internos, troca o conteúdo do `<body>` sem recarregar e mantém a URL e o histórico.
Voltar/avançar e os estados por query string continuam funcionando. Abrindo direto por
`file://`, o router não intercepta e a navegação volta a ser multipágina, porque o navegador
bloqueia `fetch` local.

Para um **arquivo único**, abra [`studybuddy.html`](studybuddy.html). Ele embute CSS,
JavaScript, as 15 telas, os logos e as fontes em data URI, e funciona inclusive por `file://`,
sem nenhuma requisição externa; a navegação usa hash (`#/hoje`, `#/plano?estado=reprovado`).
Para regerar depois de editar as páginas:

```sh
node gerar-unico.mjs
```

## Por onde começar

| Página | O que mostra |
|---|---|
| [`studybuddy.html`](studybuddy.html) | Arquivo único com todas as telas, CSS, JS, logos e fontes embutidos |
| [`index.html`](index.html) | Mapa da jornada e porta de entrada do protótipo (9.1 e 9.9) |
| [`00-fundamentos.html`](00-fundamentos.html) | Tokens, equivalência com `globals.css`, tipografia e componentes (9.0) |
| [`cadastro.html`](cadastro.html), [`login.html`](login.html), [`login-erro.html`](login.html?erro=1), [`conta.html`](conta.html), [`gerenciar-conta.html`](gerenciar-conta.html), [`editar-perfil.html`](editar-perfil.html) | Entrada, notificações, consentimento LGPD, erro de senha, edição do perfil e exclusão de conta (9.2) |
| [`onboarding.html`](onboarding.html) | Cronotipo, sono/refeições e Google Calendar somente leitura (9.3) |
| [`check-in.html`](check-in.html) | Energia, estresse, sono, check-in falado e ajuste do dia (9.4) |
| [`materiais.html`](materiais.html) | Acervo, cadastro manual, processamento, revisão e recusa (9.5) |
| [`compromissos.html`](compromissos.html) | Compromissos fixos e prazos de hoje e dos próximos 7 dias (9.6) |
| [`plano.html`](plano.html) | Grade no desktop, lista no celular, justificativa por bloco, impressão, revisão e metas da semana (9.7) |
| [`assistente.html`](assistente.html) | Conversa com ementa em PDF, resumo do plano, revisão, vazio, recusa e erro técnico (9.8) |
| [`bem-estar.html`](bem-estar.html) | Resumo da semana, energia e estresse, sono e leitura da semana |

## Estados por query string

Cada estado é endereçável para exportar PNG e para o teste com as personas:

- `login.html?erro=1`: senha incorreta.
- `onboarding.html?passo=1|2|3`: três passos reais.
- `onboarding.html?passo=3&calendar=conectando|negado|conectado`: permissão do Calendar.
- `check-in.html?resultado=mantido|ajuste`: o que acontece depois do check-in.
- `hoje.html?checkin=ajustado`: plano do dia ajustado depois do check-in.
- `materiais.html?estado=lista|processando|revisao|recusado|erro`: envio e revisão.
- `compromissos.html?estado=normal|vazio`: rotina e prazos.
- `plano.html?revisao=1`: tela de revisão do plano gerado.
- `hoje.html?plano=confirmado`: aviso de plano confirmado.
- `assistente.html?alterar=1`: foco no campo para pedir alterações.
- `assistente.html?estado=normal|vazio|recusa|erro`: conversa, recusa de guardrail e falha técnica.

Os diálogos também são navegáveis: “Cadastrar manualmente” em Materiais, “Novo compromisso” em
Compromissos, a justificativa de cada bloco no Plano e a exclusão de conta em Conta.

## Tokens

Os nomes centrais seguem `web/src/app/globals.css`: `--papel`, `--superficie`, `--tinta`,
`--tinta-secundaria`, `--linha`, `--acento`, `--acento-suave`, `--sucesso`, `--atencao`,
`--erro`, `--recusa`, `--texto-corpo`, `--texto-menor`, `--texto-micro`, `--raio` e
`--movimento`.

As extensões desta proposta estão documentadas em [`00-fundamentos.html`](00-fundamentos.html):
`--superficie-2`, `--superficie-3`, `--tinta-3`, `--linha-forte`, `--inverso`, `--destaque`,
`--cat-*`, `--grad-*` e `--grafico-*`. A tabela de equivalência registra o que mudou de nome
(`--fundo` → `--papel`, `--tinta-2` → `--tinta-secundaria`).

## Regras seguidas

- Navegação SPA com `router.js`: links e formulários internos trocam o conteúdo sem recarregar;
  voltar/avançar e as query strings de estado são preservados.
- Dois temas, contraste AA nos textos e nos chips, foco visível em todos os controles.
- Alvos de toque principais de 44px; a navegação móvel tem cinco destinos.
- Sem rolagem horizontal da página em 390px; no celular, o plano troca a grade pela lista por dia.
- Tipografia com duas famílias e três tamanhos de corpo; números com `tabular-nums`.
- Texto real em pt-BR, incluindo estados de processamento, recusa e erro.
- Movimento de 180ms em propriedades explícitas, com `prefers-reduced-motion`.
- Plano com versão de impressão (`@media print`), sem navegação nem ações.

A versão de impressão do plano foi validada em A4; o preview está em
[`capturas/plano-impressao-claro.png`](capturas/plano-impressao-claro.png).

## Exportar os PNGs

Com o Chromium do Playwright instalado:

```sh
node capturar.mjs
```

O script grava em [`capturas/`](capturas/) com 1440×900 no desktop e 390×844 no celular,
nos dois temas, e inclui os estados por query string. Aceita um filtro pelo nome:

```sh
node capturar.mjs plano
```

## Pendências de aceite

- Publicar a biblioteca de componentes no Figma e colar o link no corpo das issues #105 a #113.
- Capturas regeradas com `node capturar.mjs`; os PNGs estão em [`capturas/`](capturas/).
- Rodar o teste com Lucas, Lisa e Bob e registrar os achados em
  [`../teste-personas.md`](../teste-personas.md) (9.9).
