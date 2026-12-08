# Plano do épico 9 — Design e prototipação

Status: planejamento. Nenhum artefato de Figma produzido ainda.
Data: 2026-12-04
Épico: [#104](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/104)

> **Nota (2026-12-05):** este plano registra a direção do primeiro protótipo (`design3`). O
> [`prototipo`](prototipo/README.md) foi adaptado às issues reais do épico (#105 a #114) mantendo a
> linguagem do redesenho; a cobertura e as pendências estão no README dele.
>
> **Nota (2026-12-08):** os protótipos `design2` e `design3` e os frames de referência do
> `figma/` foram removidos. A direção aprovada é a do [`prototipo/`](prototipo/README.md); as
> referências a `design3/` abaixo são históricas.

Este documento organiza as dez sub-issues do épico 9 em direção visual, ordem de execução e critérios de entrega. Ele não substitui as issues: cada uma continua sendo a fonte dos critérios de aceite.

## Execução em andamento

Em 2026-12-04 a execução começou sem acesso ao Figma. O design system e as telas estão em [`design3/`](design3/), em HTML, CSS e JavaScript sem build, e os PNGs foram exportados para `design3/capturas/` com o Chromium do Playwright.

- **9.0:** tokens, tipografia, componentes e os dois temas em [`design3/00-fundamentos.html`](design3/00-fundamentos.html), com a tabela de equivalência na seção 1 deste documento.
- **9.1:** jornada, navegação e estados em [`design3/01-jornada.html`](design3/01-jornada.html).
- **9.2 a 9.8:** telas e estados em [`design3/`](design3/), incluindo conta, onboarding, check-in, upload, compromissos, plano e assistente.
- **9.9:** roteiro e planilha de registro em [`teste-personas.md`](teste-personas.md); as três sessões ainda não foram realizadas.

Os PNGs seguem o padrão `<issue>-<slug>-<tema>-<tela>.png`. Para regerar:

```sh
cd docs/design/design3
node capturar.mjs
```

O comando aceita um filtro, por exemplo `node capturar.mjs plano`, e exige o Chromium do Playwright (ou a variável `CHROME`).

**Pendência de aceite:** as issues 105 a 113 pedem link de arquivo no Figma. O protótipo HTML não cumpre esse critério por si só. Ele serve de fonte para montar o arquivo no Figma ou de substituto, se o grupo registrar essa decisão nas issues.

---

## 1. Direção visual

O StudyBuddy é uma ferramenta de rotina com grade, chat e formulários. A abertura entrega conteúdo, não banner de marketing, e a identidade precisa sobreviver em tela densa.

**Conceito: "caderno de campo".** A direção já presente no CSS, tinta sobre papel frio, é mantida e ganha convicção: papel acinzentado com undertone verde, tinta quase preta esverdeada e verde-tinta profundo como único acento de marca. Sem beige, sem terracota, sem neon sobre slate.

**Tipografia: 2 famílias.**

- **Bricolage Grotesque** no display (`h1` e wordmark): caráter editorial, sem virar serifa decorativa.
- **Instrument Sans** no corpo, UI e labels: neutra, legível em 13px, com `tabular-nums` para escalas, horas e datas. Carregar com `next/font/google`.

**Escala de corpo travada em 3 passos**, como já está em [`globals.css`](../../web/src/app/globals.css): `--texto-corpo: 1rem`, `--texto-menor: 0.875rem`, `--texto-micro: 0.8125rem` (13px, mínimo permitido acima da dobra). `--texto-display` e o wordmark são isentos. `h2` e `h3` se diferenciam por peso e cor, não por tamanho novo.

### Tokens (nomes iguais aos do CSS, como pede a 9.0)

| Token | Claro | Escuro | Contraste medido |
|---|---|---|---|
| `--papel` | `#F4F5F1` | `#0E1211` | — |
| `--superficie` | `#FFFFFF` | `#151B19` | — |
| `--tinta` | `#121717` | `#ECF0EC` | 16.5:1 / 16.4:1 |
| `--tinta-secundaria` | `#56615D` | `#A3ADA7` | 5.9:1 / 8.2:1 |
| `--linha` | `#D8DED7` | `#26302C` | — |
| `--acento` | `#0F5A50` | `#6FBFAD` | 7.4:1 / 8.7:1 |
| `--acento-suave` | `#E4EEE9` | `#17241F` | — |
| `--sucesso` | `#1F6B3A` | `#7CC79A` | 6.0:1 / 9.4:1 |
| `--atencao` | `#8A5A00` | `#E0B05A` | 5.4:1 / 9.5:1 |
| `--erro` | `#A32B23` | `#F09A93` | 6.6:1 / 8.8:1 |
| `--recusa` | `#4B4E6D` | `#A9AEDB` | 7.4:1 / 8.8:1 |

Todos os pares passam AA de texto; a maioria passa AAA. Texto sobre `--acento` usa branco no claro (8.1:1) e `--papel` no escuro (8.7:1).

**Categóricas da grade do plano** (disciplinas, não status): verde `#0F5A50`, ocre `#8A5A00`, ardósia `#3F5B7A`, ameixa `#6B4A66`; no escuro `#6FBFAD`, `#D9A94E`, `#8FB0D6`, `#C09BB8`. Todas ≥ 5.4:1. Uso em faixa de 3px e tinta de 8% (claro) / 15% (escuro) no fundo do bloco, com o texto sempre em `--tinta`. Nunca cor como único portador de informação: o bloco também mostra a disciplina por escrito.

**Medidas e movimento:** escala de espaço 4/8, alvos interativos de 44px, `--raio: 6px`, `--movimento: 180ms cubic-bezier(0.22, 1, 0.36, 1)` (já existe e está dentro da faixa de 140–240ms). Transições só em `transform`, `opacity` e `clip-path`; `prefers-reduced-motion` respeitado. Breakpoints: 390px, 768px, 1024px.

**Imagens:** nenhuma foto decorativa. Estados vazios com SVG inline derivados da geometria do logo ([`docs/assets/studybuddy-icone.svg`](../assets/studybuddy-icone.svg)). Isso evita banco de imagens e mantém a tela densa limpa.

---

## 2. [9.0] Identidade visual e guia no Figma

**Arquivo Figma "StudyBuddy — Design System", páginas:**

1. `00 Fundamentos`: tokens, tipografia, espaçamento, elevação, foco, movimento.
2. `01 Componentes`: botão (primário, secundário, destrutivo), campo, seleção segmentada 1–5, checkbox/radio, select, card, linha de lista, grade, aviso (sucesso, atenção, erro, recusa), diálogo, sheet, dropzone, citação/fonte, navegação (topo desktop, barra inferior mobile).
3. `02 Jornada`: mapa da 9.1.
4. `03 Telas`: uma página por issue.
5. `99 Exportação`: frames prontos para PNG.

**Componentes com variantes** `Modo = claro | escuro` e `Estado = repouso | hover | foco | desabilitado | carregando`. Biblioteca publicada. Nomes de token idênticos ao CSS, com uma tabela de equivalência na página 00 e copiada para o corpo da issue.

**Entrega:** link do Figma na [#105](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/105) + `docs/design/design3/capturas/00-fundamentos-claro-desktop.png`, `00-fundamentos-escuro-desktop.png`, `00-componentes-claro.png`, `00-componentes-escuro.png`.

**Gate:** nenhuma tela começa antes de a biblioteca estar publicada e revisada pelas duas pessoas. A [10.0] (tema claro/escuro do épico 10) só começa depois deste gate.

---

## 3. [9.1] Mapa da jornada e navegação

**Fluxo:** cadastro → consentimento LGPD → onboarding (cronotipo, sono/refeições, Calendar) → Hoje (check-in + prazos) → Materiais → Compromissos → Plano → confirmar → Assistente. O assistente fica disponível de qualquer tela e não interrompe a jornada.

**Navegação:**

- Desktop: uma linha, wordmark em Bricolage com presença maior que os links. Destinos: Hoje, Plano, Materiais, Compromissos, Assistente. Sem CTA concorrente na barra. Ao rolar, a barra ganha `--superficie` e uma linha de 1px.
- Mobile: barra inferior de 5 destinos, 44px cada, com rótulo de 13px; a conta fica no topo. Sem menu hambúrguer escondendo a jornada principal.

**Estados por tela:** vazio, carregando (esqueleto com a mesma geometria do conteúdo), erro (mensagem e ação de repetir), bloqueio por guardrail (tom `--recusa`, nunca `--erro`). Coleta progressiva (R-04): cada passo pede só o necessário, com o restante adiável.

**Entrega:** `docs/design/design3/capturas/01-jornada-claro-desktop.png` + link na [#106](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/106). Revisão do grupo antes de abrir as telas.

---

## 4. Telas (9.2 a 9.8)

Cada issue entrega link do Figma no corpo da issue e `docs/design/design3/capturas/<n>-<slug>-{claro,escuro}-{desktop,mobile}.png`.

### [9.2] Cadastro, login e consentimento

Coluna única de 28rem sobre `--papel`, wordmark no topo, sem herói. `h1` "Crie sua conta". Campos com erro inline e `aria-describedby`. Consentimento LGPD como checkbox com resumo em uma frase e `<details>` para o texto completo. Um CTA primário por tela ("Criar conta", "Entrar"); link de texto para a ação alternativa. Conta: resumo dos dados e, abaixo de um divisor, a zona de exclusão com diálogo de confirmação explícita. Estados: senha errada, rede fora, carregando, sucesso.

### [9.3] Onboarding e cronotipo

Sequência real de 3 passos, então o indicador "Passo 1 de 3" com linha fina é legítimo (sequência genuína não é numeração decorativa). Passo 1: grupo de rádio com três opções, cada uma mostrando uma faixa de 24h com a janela de pico; seleção por clique na faixa, não por cards empilhados. Passo 2: janela de sono e refeições como intervalos de horário sobre a mesma faixa de 24h. Passo 3: Google Calendar com a frase "Acesso somente leitura: não criamos nem alteramos eventos" visível, CTA primário "Conectar" e link "Agora não". Estados: conectando, permissão negada, conectado.

### [9.4] Check-in

Uma tela, sem rolagem em 390×844, preenchível em menos de 20 segundos. `h1` "Como você está agora?". Energia e estresse em seleção segmentada 1–5 com rótulos nas pontas e `tabular-nums`; horas de sono em stepper numérico. Check-in falado como controle secundário: microfone, estado gravando, transcrição revisável antes de salvar. Um CTA "Registrar check-in". Depois: estado "Plano mantido" ou "Propomos um ajuste" com motivo em uma frase e as ações "Ver ajuste" / "Manter plano". Nada de campos extras nem perguntas opcionais na mesma tela.

### [9.5] Materiais e upload

Rota única: lista + envio. Lista agrupada por disciplina em linhas tipográficas (título, carga, prazo, dificuldade), cadastro manual em diálogo. Upload: dropzone → processamento com etapas nomeadas ("Lendo a ementa", "Extraindo o cronograma", "Encontrando materiais") → revisão item a item com edição inline → confirmação no acervo. Arquivo recusado usa aviso neutro com o motivo e os formatos aceitos; falha técnica usa `--erro`. Mobile abre em sheet de tela cheia.

### [9.6] Compromissos e prazos

`h1` "Compromissos". Lista de compromissos fixos recorrentes com dia/hora e edição inline. Abaixo, "Próximos 7 dias" como agenda vertical agrupada por dia, não sete cards lado a lado. Prazos se distinguem por faixa de cor e rótulo textual, não por badge. Dia cheio gera aviso em `--atencao` com o motivo. Vazio: uma frase e uma ação.

### [9.7] Plano semanal

Desktop: grade de 7 colunas × horas (06–24), blocos posicionados, sem rolagem horizontal a partir de 1024px. Abaixo disso, lista por dia; no mobile, lista por dia com horário e disciplina. Justificativa de cada bloco em sheet, em linguagem simples, com as fontes citadas. Mensagem do mentor como parágrafo editorial acima da grade, não como card. Estados: aprovado, reprovado, redução de danos, proposta de recálculo com "Aceitar ajuste" / "Manter plano". CTA "Confirmar plano" e a linha de apoio "Não sincroniza com o Google Calendar". Versão de impressão em `@media print`: fundo branco, sem navegação nem ações, legível em A4. Nenhuma faixa de KPI no rodapé.

### [9.8] Assistente e estados de bloqueio

Conversa em coluna de 46rem; pergunta em texto simples, resposta com a voz do mentor, citações numeradas no corpo e lista de fontes ao final (título, ano, link, "ver trecho" que expande a citação). Recusa por escopo, guardrail ou limite clínico: superfície neutra em `--recusa`, título "Não consigo ajudar com isso", o motivo e uma sugestão de pergunta próxima. Nunca `role="alert"`, nunca vermelho, nunca "erro". Falha técnica é outra tela: `--erro`, "A resposta não chegou" e "Tentar de novo". Vazio: três perguntas de exemplo em texto, sem cards. No mobile, o campo fica fixo acima da safe area.

---

## 5. [9.9] Protótipo navegável e teste com as personas

Ligar tudo num fluxo clicável, incluindo pelo menos uma recusa de guardrail e um erro técnico. Roteiro de 20–25 minutos por participante, com os cenários já documentados de Lucas (CLT), Lisa (overplanning) e Bob (autodidata) em [`research_final_report.md`](../research_final_report.md#L68).

**Tarefas e o que medir:**

- Criar conta e consentir: compreensão do que é coletado e por quê.
- Fazer onboarding e conectar Calendar: a pessoa entende que é somente leitura? (sim/não)
- Check-in: tempo até concluir e abandono (meta M-P02: < 25%).
- Enviar um PDF e confirmar a extração: consegue corrigir um item errado?
- Ler o plano e explicar por que um bloco está naquele horário: confiança 1–5.
- Receber uma recusa: parece decisão do produto ou falha do sistema?

**Registro:** `docs/design/teste-personas.md` com tabela por participante, citações curtas, achados priorizados (P0/P1/P2) e o que mudou no protótipo. Link do protótipo no README.

---

## 6. Execução, divisão e gates

| Semana | Eliane | Maria Luisa | Gate |
|---|---|---|---|
| 04–10/12 | 9.0: tokens, tipografia, modos, tabela de equivalência | 9.0: componentes, ícones, biblioteca publicada | Biblioteca revisada |
| 11–17/12 | 9.1 + 9.2 + 9.4 | 9.1 + 9.3 + 9.5 | Fluxo revisado pelo grupo |
| 18–23/12 | 9.6 + 9.8 | 9.7 (grade, estados, impressão) | Telas exportadas |
| 24–30/12 | 9.9 em conjunto | 9.9 em conjunto | Achados e ajustes |

A 9.7 é a mais pesada (grade, quatro estados, impressão); por isso fica sozinha com a Maria Luisa enquanto a Eliane cobre duas telas mais simples. A 9.1 é curta e compartilhada no início da semana 2.

**Regra de sequência com o épico 10:** a [10.0] não começa antes de a 9.0 estar publicada e a 9.1 revisada. Sem isso, o front implementa um tema que o design vai mudar.

---

## 7. Riscos

1. **Acesso ao Figma:** publicar biblioteca exige assento de editor para as duas. Confirmar antes da semana 1.
2. **Deriva de tokens:** o Figma e o `globals.css` divergem em silêncio. Mitigação: a tabela de equivalência é copiada para a #105 e revisada no PR da 10.0.
3. **Copy de mentira:** protótipo com lorem ipsum invalida o teste da 9.9. Toda tela sai com texto real em pt-BR, incluindo os motivos do plano e as recusas.
4. **Escuro esquecido:** RNF02 pede os dois modos. Cada tela exporta claro e escuro; a 9.0 valida contraste antes das telas.
5. **Grade no celular:** a grade vira lista por dia, não mini-grade com scroll horizontal. Verificar em 390×844 para não haver overflow nem texto cortado.
6. **Travessão:** a proibição de em-dash vale para copy em inglês; o texto em pt-BR pode usar.

---

## 8. Checklist de entrega

- [ ] Nenhuma tela abre com banner de marketing; app abre no conteúdo útil.
- [ ] No máximo 2 famílias e 3 tamanhos de corpo abaixo da dobra.
- [ ] Zero kickers, chips decorativos, `01/02` ornamentais, "LIVE" ou faixas de KPI. Exceção legítima: "Passo 1 de 3" do onboarding.
- [ ] No máximo um CTA primário por seção; escolhas de modo/escala usam controle segmentado, não pilha de botões.
- [ ] Zero card dentro de card; agrupamento por espaço, divisor de 1px e tinta de superfície.
- [ ] Alvos de 44px, foco visível, contraste AA em claro e escuro.
- [ ] Sem overflow horizontal e sem palavra de display cortada em 390px e desktop.
- [ ] Movimento entre 140–240ms, propriedades explícitas, `prefers-reduced-motion`.
- [ ] PNG exportado e link do Figma no corpo de cada issue.
