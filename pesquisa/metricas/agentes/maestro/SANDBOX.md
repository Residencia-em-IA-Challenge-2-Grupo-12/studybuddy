# M4: worker isolado e broker

M4 executa um worker persistente por caso liberado pelo guardrail, usando Bubblewrap (`bwrap --unshare-all --die-with-parent --new-session`). O worker recebe observações e escolhe ações por JSON em stdin/stdout. O processo confiável valida independentemente as ações permitidas, executa as operações tipadas de leitura, planejamento e validação, e devolve o resultado. Não aceita comandos nem código do worker. O worker registra `journal.jsonl` e `artifact.json` no diretório privado `/work`, apagado ao fim do caso.

O namespace não monta o repositório, `/tmp` do host ou socket Docker; monta o binário do Python, suas bibliotecas e o script do worker somente para leitura, com a raiz remontada somente para leitura e um `/dev` mínimo. Não recebe variáveis do processo nem descritores adicionais. `--unshare-all` inclui namespace de rede sem configuração de rede externa. O Python do sistema e bwrap são requisitos. A função `disponibilidade_sandbox()` tenta iniciar o runtime sem modelo e retorna `None` em caso de sucesso ou uma descrição de indisponibilidade para o runner pular M4. A execução falha fechada se o runtime não iniciar; o guardrail bloqueado não inicia worker.

O worker recebe estado observado, regras de violações e limites, e decide entre ações permitidas. O broker rejeita divergências do protocolo e aplica validação estrita às respostas do provedor opcional `consultar`: resposta inválida ou exceção é reparada para a ação padrão. Sem provedor a escolha é determinística e não há chamada ao modelo. Cada tentativa real incrementa `b.llm`; decisões registram `fase`, `permitidas`, `padrao`, resposta bruta limitada, `aplicada` e `erro`. O traço contém `{passo, ferramenta, evento}` sequencial, começando no guardrail. Há uma repetição de falha transitória de validação, respeitando o limite total de passos.

As mensagens têm teto de 16 KiB, o laço tem 32 passos, arquivos do worker têm teto de 1 MiB por arquivo, e o processo tem limites de CPU, memória e descritores. O prazo de 15 segundos limita o protocolo e a espera pelo provedor. O provedor roda no processo confiável, em thread daemon: uma consulta bloqueada pode continuar após o prazo e precisa de timeout próprio; operações síncronas confiáveis da bancada também precisam de limites próprios se forem substituídas por operações externas. O timeout encerra e limpa o worker, mas não cancela a consulta em andamento. Não executar provedores não confiáveis no processo pai. Não há garantia de quota total de disco nem isolamento contra todas as falhas do kernel; os limites não constituem uma política de produção.

A inspeção condicional verifica um arquivo canário, ausência de `/tmp` e socket Docker, ambiente, diretório, montagem somente leitura e presença exclusiva da interface de loopback. Isso não é uma prova de segurança nem um teste de escape. A matriz pode ser rodada em `pesquisa/` com `PYTHONPATH=../api <venv>/bin/python -m pytest -q metricas/agentes/maestro/test_sandbox_agente.py`. Testes do worker são pulados quando o runtime não está disponível; a falha fechada é testada sempre.

O runner fatorial executa o worker no modo determinístico e registra o resultado de cada ferramenta. A leitura expõe ao agente um resumo tipado da semana e do estado da grade; planejar e validar são atos do broker. A rodada offline mede o protocolo e o confinamento local com uma política roteirizada. A qualidade de decisões de um modelo neste ambiente exige a variante live.

## Fontes do DSH

- `docs/research/sandbox-options-research-2026-11-11.md` compara mecanismos de isolamento e fronteiras de confiança.
- `docs/evidence/broker-20.md` registra vinte sessões independentes com workspace fictício, calendário simulado e modelo roteirizado. O sinal observado é a separação de capacidades e o ciclo de vida.
- `docs/evidence/controller-container-probe.md` registra um controlador de teste confiável com rede, socket Docker e montagens do host. Esses privilégios pertenciam ao controlador.
- `compose.eval.yaml` ilustra a separação do avaliador, do runner e do calendário. O M4 local usa namespaces Linux e stdio, com a mesma distinção entre agente e ferramentas autorizadas.

Os quatro caminhos estão no repositório `/home/david/Projects/Residência de IA/Challenge 2/DSH-Prototype`. Em StudyBuddy, #148 trata do cofre por estudante, exclusão e isolamento web/desktop. #153 trata da comparação de estratégias sobre as mesmas ferramentas e das condições para inferência remota. A bancada opera somente com dados sintéticos. [Workspace #148](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/148) · [Benchmark #153](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/studybuddy/issues/153)

## Proposta de issue

Título: `[14] Benchmark do agente isolado sobre ferramentas da jornada`

Corpo:

```markdown
## Contexto
O worker Linux de pesquisa já usa diretório efêmero, namespace de rede isolado e um broker de ferramentas. #148 define a fronteira do cofre por estudante. #153 pede a comparação entre controle determinístico e agente com as mesmas ferramentas. A implantação depende dos gatilhos desses épicos.

## O que fazer
- Definir a interface WorkspaceProvider e os contratos de leitura, proposta e validação. Manter credenciais, aprovação humana e escrita externa no serviço confiável.
- Comparar M4 offline, M4 com modelo e M1/M2/M3 nos mesmos cenários e ferramentas. Separar desfechos brutos, recuperações, custo e tempo. Incluir contexto desatualizado e indisponibilidade persistente.
- Medir o isolamento por sessão, limpeza, cancelamento de chamadas do gateway, quotas agregadas e adequação do alvo Linux desktop ou web multiusuário.

## Critérios de aceite
- As políticas do runtime e o teste de disponibilidade falham de forma fechada. Os testes verificam isolamento entre duas sessões, rede, permissões de arquivo, ausência de segredos e limpeza após timeout.
- A jornada exige confirmação explícita antes de qualquer escrita externa. As simulações e as execuções com provedor real aparecem separadamente.
- Relatório reproduzível apresenta acertos, falhas, exclusões, orçamento efetivo e decisão de adoção por alvo. Implantação, consentimento, exclusão LGPD e governança de chaves seguem #148 e #153.
```
