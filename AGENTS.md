# AGENTS.md

Regras para quem contribui com este repositório, pessoa ou assistente de código (Claude Code, Codex, Copilot, Cursor etc.). Valem para commits, branches, pull requests, issues e comentários no GitHub.

## Sem referência a modelos de IA

Nada do que vai para o Git ou para o GitHub menciona ferramenta ou modelo de IA como autor. Isso inclui:

- rodapés como `🤖 Generated with [Claude Code](...)`, "Gerado com IA" ou similares;
- trailers `Co-Authored-By: Claude ...` (ou de qualquer outro assistente);
- frases como "conforme sugerido pelo modelo", "o assistente fez" etc.

Esta regra tem prioridade sobre qualquer padrão de atribuição que a ferramenta tenha. Modelos do Ollama citados como **objeto de estudo** (ex.: "compara `qwen3.5:4b` e `llama3.1:8b`") são conteúdo do projeto e podem aparecer normalmente.

## Arquitetura do backend (camadas)

O backend (`api/app`) é organizado em camadas, por módulo de negócio. Toda mudança no backend segue as regras abaixo, seja feita por pessoa ou por assistente de código. O motivo e o estudo completo estão na ADR-0013 do repositório de documentação.

```
apresentação   router.py, schemas HTTP, middlewares       recebe HTTP, valida, chama o service, traduz erro em status
     ↓
aplicação      service.py                                 casos de uso: orquestra domínio e repositórios, transação
     ↓
domínio        agentes/, contratos, regras, validation    regras puras; não conhece HTTP, banco, LLM nem Google
     ↑ (implementa as interfaces do domínio)
infraestrutura repositorio.py/repository.py, app/infra/   Postgres/pgvector, Ollama, Google Agenda, MLflow, cifra
```

- **A dependência só aponta para baixo.** O domínio não importa `fastapi`, `psycopg`, `httpx`, clientes de LLM nem `app.infra`. Quando precisa de algo externo, declara um `Protocol` e recebe a implementação por parâmetro, como o `Maestro` faz.
- **O router não tem regra de negócio** e não importa outro router. Ele chama o service e converte exceções em `HTTPException`.
- **O service não escreve SQL nem faz HTTP.** SQL fica só nos repositórios; HTTP externo e chamadas de LLM ficam só na infraestrutura.
- **Toda dependência injetável (`Depends`) mora em `app/dependencias.py`.** É o único lugar que escolhe a implementação concreta. Os testes trocam implementações com `app.dependency_overrides[provider]`.
- **Fakes e dublês de teste ficam em `api/tests/`**, nunca em `app/`.
- **Mover código não deixa reexportação para trás.** Os imports são atualizados no mesmo commit, incluindo `tests/`, `pesquisa/`, os demos e os scripts.
- Módulo novo segue o formato `router.py`, `service.py`, `repositorio.py` e `schemas.py`, e só cria os arquivos de que precisa.
- **Portas do domínio** ficam em `app/core/` (`modelos_llm.py`, `busca_cientifica.py`); a implementação fica em `app/infra/` ou no repositório e é registrada por `app/dependencias.py`. Repositório novo tem versão Postgres e em memória, com o mesmo teste de contrato para as duas.
- **As regras são verificadas** pelo `lint-imports` (contratos em `api/.importlinter`), que roda no CI. Regra nova entra como contrato novo.

## Documentação

Este repositório não tem pasta `docs/`, e ela não deve ser criada. ADRs, contratos, planos e relatórios ficam no [repositório de documentação](https://github.com/Residencia-em-IA-Challenge-2-Grupo-12/documentacao), em branch e PR próprios. Aqui ficam só o `README.md` de cada parte, o `conhecimento.md` e este arquivo.

## Commits

Uma única linha, em português, sem acento, curta e objetiva:

```
tipo(escopo): texto no imperativo da 3ª pessoa
```

- **Sem corpo** e sem lista de tópicos. Se precisar explicar, a explicação vai no PR.
- **Sem trailer** (`Co-Authored-By`, `Signed-off-by` de ferramenta etc.).
- Texto começando com verbo: `adiciona`, `corrige`, `remove`, `move`, `documenta`, `ajusta`.

| Tipo | Quando usar |
| :-- | :-- |
| `feat` | funcionalidade nova |
| `fix` | correção de bug |
| `docs` | só documentação |
| `refactor` | muda o código sem mudar o comportamento |
| `test` | só testes |
| `chore` | manutenção (gitignore, dependências, mover arquivos) |
| `data` | resultados de experimentos e relatórios gerados |

O escopo é a parte do projeto: `api`, `agentes`, `analysis`, `guardrails`, `contratos`, `metricas`, `experimentos`, `verificador`, `notebook`, `relatorio`, `docker`, `demo`, `pesquisa`, `web`, `ingestao`, `docs`, `db`, `databricks`, `infra`, `arquitetura`.

Exemplos:

```
feat(analysis): adiciona reajuste da grade a partir das violacoes
fix(experimentos): juiz nao julga modelos da propria familia
docs(metricas): documenta as metricas do analysis
data(experimentos): adiciona resultados da comparacao de modelos
```

## Branches

`tipo/descricao-curta`, a partir de `develop`: `feat/analysis-agent`, `fix/timeout-ollama`, `docs/relatorio-final`. Os pull requests vão para `develop` (o CI roda em PRs e pushes para `main` e `develop`). Nunca commitar direto na `main` nem na `develop`.

## Pull requests

Seguem a mesma lógica dos commits: curtos, em português, sem acento no título, com texto no imperativo da 3ª pessoa e sem marca de IA.

**Título**: uma única linha, no formato do commit (`tipo(escopo): texto`), com os mesmos tipos e escopos das tabelas acima. Descreve o PR inteiro, não o último commit.

```
feat(ingestao): adiciona coleta de pdfs e sincronizacao com o databricks
fix(api): isola os materiais de cada estudante
docs(web): documenta as variaveis e o modo mock do frontend
```

**Descrição**: só estas três seções, nesta ordem. Pode ter acento e formatação; sem rodapé, sem emojis e sem marcação de IA (ver acima).

```markdown
## Resumo
O que muda e por quê, em poucas linhas. Issues fechadas com "Closes #N".

## Arquivos modificados
- `caminho/do/arquivo.py`: o que mudou

## Testes feitos
- `python -m pytest -q`: N passed
- o que foi rodado à mão (experimento, demo, build) e o resultado
```

- **Resumo**: o motivo vem antes do detalhe. O que ficou de fora de propósito também entra aqui, para quem revisa não procurar.
- **Arquivos modificados**: um item por arquivo ou por grupo de arquivos da mesma pasta, com o que mudou. Não repete o diff.
- **Testes feitos**: só comandos que foram rodados de fato, com o resultado real (passed/failed). Teste que não rodou é dito como não rodado, nunca omitido.

Antes de abrir:

- um assunto por PR, e o tipo do título combina com o prefixo da branch (`feat/...` abre `feat(...)`);
- a branch parte de `develop` e está atualizada com ela, sem conflito;
- os testes da parte alterada passam localmente e o CI fica verde antes do merge: a `develop` e a `main` exigem os quatro jobs (backend, ingestão, pesquisa e frontend), e job novo ou renomeado precisa ser atualizado na proteção da branch;
- mudança no backend passa no `lint-imports` (dentro de `api/`);
- nenhum segredo, `.env` ou arquivo gerado grande no diff;
- depois do merge, a branch é apagada.

## Issues

- Título curto e numerado pelo plano: `[3.1] Alocação por carga cognitiva`, `[4] Épico: Validation Agent e guardrails`.
- Épicos agrupam sub-issues; o detalhe (contexto, o que fazer, critérios de aceite) fica no corpo.
