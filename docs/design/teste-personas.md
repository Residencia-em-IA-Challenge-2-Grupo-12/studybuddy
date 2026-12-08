# Teste com as personas — épico 9

Status: roteiro pronto; sessões ainda não realizadas.
Data prevista: a definir com o grupo.
Protótipo: [docs/design/prototipo/index.html](prototipo/index.html) ou o arquivo único
[docs/design/prototipo/studybuddy.html](prototipo/studybuddy.html), que abre sem servidor.
Para o teste, sirva a pasta `prototipo/` com `python3 -m http.server 8000` e abra
`http://localhost:8000/index.html`.

## Objetivo

Validar a jornada clicável antes de fechar as telas do épico 10. O teste responde a três perguntas:

1. A pessoa entende o que o StudyBuddy faz e o que ele guarda?
2. O check-in e o plano cabem na rotina, sem virar mais uma tarefa?
3. As recusas e os estados de erro parecem decisão do produto, não falha do sistema?

## Método

- Três sessões de 20 a 25 minutos, uma por persona: Lucas (CLT), Lisa (overplanning) e Bob (autodidata).
- Participante pensa em voz alta. Quem conduz não explica a interface antes da tarefa.
- Registrar tempo, conclusão, tropeços e falas curtas.
- Consentimento verbal para gravação de áudio ou anotação.

## Tarefas e medidas

| # | Tarefa | Medida | Critério de sucesso |
|---|---|---|---|
| 1 | Criar conta e aceitar o consentimento | Consegue explicar o que é coletado e por quê | Explica em uma frase, sem ler o texto completo |
| 2 | Fazer o onboarding e conectar o Calendar | Diz se o acesso é leitura ou escrita | "Somente leitura" |
| 3 | Registrar um check-in | Tempo até concluir e abandono | Menos de 20 segundos; abandono abaixo de 25% (M-P02) |
| 4 | Enviar uma ementa em PDF e corrigir um item | Consegue revisar antes de confirmar | Corrige ou desmarca um item sem ajuda |
| 5 | Explicar por que um bloco está naquele horário | Confiança de 1 a 5 | 4 ou 5, citando a justificativa ou a fonte |
| 6 | Receber uma recusa de escopo | Acha que foi decisão do produto ou erro | "Decisão do produto" |
| 7 | Simular falha técnica e tentar de novo | Encontra a ação de repetir | "Tentar de novo" sem hesitar |

## Roteiro

1. Boas-vindas e consentimento.
2. Pedir que a pessoa abra o protótipo em `prototipo/index.html` ou `prototipo/studybuddy.html`.
3. Tarefa 1, sem orientação além do objetivo.
4. Tarefa 2, observando se a frase de somente leitura é notada.
5. Tarefa 3, cronometrando.
6. Tarefa 4, abrindo `prototipo/materiais.html?estado=revisao` e pedindo que confirme só depois de revisar.
7. Tarefa 5, abrindo `prototipo/plano.html` e pedindo que aponte um bloco e explique.
8. Tarefa 6, abrindo `prototipo/assistente.html?estado=recusa`.
9. Tarefa 7, abrindo `prototipo/assistente.html?estado=erro`.
10. Perguntas finais: o que mais incomodou, o que daria para tirar, o que faltou.

## Registro por participante

### Lucas (CLT)

| Tarefa | Concluiu? | Tempo | Tropeços | Fala |
|---|---|---|---|---|
| 1 |  |  |  |  |
| 2 |  |  |  |  |
| 3 |  |  |  |  |
| 4 |  |  |  |  |
| 5 |  |  |  |  |
| 6 |  |  |  |  |
| 7 |  |  |  |  |

### Lisa (overplanning)

| Tarefa | Concluiu? | Tempo | Tropeços | Fala |
|---|---|---|---|---|
| 1 |  |  |  |  |
| 2 |  |  |  |  |
| 3 |  |  |  |  |
| 4 |  |  |  |  |
| 5 |  |  |  |  |
| 6 |  |  |  |  |
| 7 |  |  |  |  |

### Bob (autodidata)

| Tarefa | Concluiu? | Tempo | Tropeços | Fala |
|---|---|---|---|---|
| 1 |  |  |  |  |
| 2 |  |  |  |  |
| 3 |  |  |  |  |
| 4 |  |  |  |  |
| 5 |  |  |  |  |
| 6 |  |  |  |  |
| 7 |  |  |  |  |

## Achados priorizados

| Prioridade | Achado | Evidência | Arquivo afetado | Status |
|---|---|---|---|---|
| P0 |  |  |  |  |
| P1 |  |  |  |  |
| P2 |  |  |  |  |

## Ajustes aplicados

| Data | Achado | O que mudou | Quem revisou |
|---|---|---|---|
|  |  |  |  |
