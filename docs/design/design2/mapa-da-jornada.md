# Mapa da jornada e navegação — design2

## Navegação principal

O cabeçalho global aparece em todas as rotas. A marca leva ao assistente e os cinco destinos
ficam em uma linha no desktop; no celular, a navegação quebra para a segunda linha.

| Destino | Rota | Observação |
|---|---|---|
| Assistente | `/` | Pergunta, resposta, fontes e detalhes técnicos. |
| Fluxo de estudo | `/onboarding` | Agrupa onboarding, check-in e plano; a casca numera os quatro passos. |
| Materiais | `/materiais` | Acervo, cadastro manual e entrada para o envio. |
| Upload | `/upload` | Etapa de envio, revisão e confirmação do acervo. |
| Compromissos | `/compromissos` | Rotina fixa e prazos de hoje e dos próximos 7 dias. |
| Conta | `/conta` | Perfil, dados, consentimento e exclusão. |

O tema claro/escuro fica no cabeçalho e é persistido em `localStorage`; sem escolha, segue
`prefers-color-scheme`.

## Jornada do fluxo de estudo

```mermaid
flowchart LR
  A["/cadastro<br/>conta e consentimento"] --> B["/onboarding<br/>cronotipo, sono e refeições"]
  B --> C["/check-in<br/>humor, estresse, sono e fadiga"]
  C --> D["/materiais<br/>acervo e cadastro manual"]
  D --> U["/upload<br/>envio, revisão e acervo"]
  D --> E["/plano<br/>mensagem, grade e justificativas"]
  U --> D
  E --> F["/<br/>assistente, pergunta, resposta e fontes"]
```

Cada passo depende do anterior. Sem o dado anterior, a casca mostra o que falta e um link
para o passo certo, em vez de uma tela quebrada.

## Rotinas paralelas

```mermaid
flowchart LR
  L["/login<br/>senha errada e recuperação"] --> A["/"]
  C["/compromissos<br/>rotina fixa e prazos"] --> P["/plano"]
  T["/conta<br/>dados, consentimento e exclusão"] --> L
```

## Estados por tela

| Tela | Vazio | Carregando | Erro | Bloqueio |
|---|---|---|---|---|
| Assistente | formulário com placeholder | cronômetro e cancelar | API fora do ar, tempo esgotado, validação e erro do servidor | guardrail, porteiro e recusa do modelo |
| Cadastro | formulário em branco | botão “Criar conta” | senhas diferentes | — |
| Login | formulário em branco | botão “Entrar” | senha incorreta, com `aria-invalid` | — |
| Conta | sem fluxo iniciado | exportação | — | exclusão confirmada por digitação |
| Onboarding | formulário em branco | botão “Carregando o contexto” | mensagem de falha | bloqueio por guardrail |
| Check-in | escalas sem seleção | botão “Registrando” | mensagem de falha | bloqueio por guardrail |
| Materiais | lista vazia com instrução | botão “Salvando” | mensagem de falha | bloqueio por guardrail |
| Upload | dropzone e exemplos do modo mock | “Analisando documento” | arquivo recusado | avisos da extração |
| Revisão | nenhum item confiável extraído | — | aviso de extração | itens com confiança baixa ou que exigem confirmação |
| Compromissos | lista fixa vazia com ação | — | — | dia cheio com aviso |
| Plano | “Montando a sua semana” | texto de carregamento | mensagem de falha | reprovado, redução de danos e recálculo |

## Coleta progressiva

O cadastro pede só e-mail, senha e consentimento. O onboarding pede cronotipo, sono e
refeições. O check-in pede as escalas e as horas de sono. Os materiais entram depois, com
disciplina, título, carga, horas, dificuldade e prazo opcional. Nenhum passo pede dado de um
passo futuro.
