# 2. LLM x RAG: resultados

> **Final (12/11).** **T1, T2, T3 e T4 estão completos** (T1 e T4 avaliados no Mac; T2 e T3 numa máquina Linux com RTX 4070, mesmo juiz `gemma3:12b`). A **Ref (k=3) não foi reavaliada** nesta rodada: seus valores com † vêm da rodada da semana passada, com a mesma régua.

Configuração e métricas: ver [Metodologia](01-metodologia.md). 28 perguntas: 18 em escopo (4 diretas, 9 parafraseadas, 5 multi-fonte) e 10 fora de escopo.

## Visão geral

| Métrica | T1 · Só LLM | T2 · Só busca | T3 · RAG + LLM | T4 · RAG + LLM otimizado | Ref · k=3 |
| :-- | :-- | :-- | :-- | :-- | :-- |
| **Taxa de sucesso (28)** | **0,32** | 0,75 | **0,93** | 0,75 | — |
| Completude | 0,59 | 0,87 | **0,91** | 0,76 | 0,81† |
| Completude multi-fonte | 0,53 | 0,93 | 0,87 | 0,73 | 0,53† |
| Fidelidade à base | 0,81 (juiz v3)‡ | 1,00 (construção) | 0,98 (piso) | 0,86 (piso) | 0,93† (piso) |
| Relevância | 0,89 | 0,57 | **0,94** | 0,79 | — |
| Cita a fonte | **0,00** | 1,00 | 1,00 | 1,00 | 1,00 |
| Cita um artigo correto | **0,00** | 1,00 | 1,00 | 1,00 | 1,00 |
| Precisão da citação | — | 1,00 | 1,00 | 1,00 | 1,00 |
| Recusa correta (10 fora de escopo) | 0,90 | **0,60** | 1,00 | 1,00 | 1,00 |
| Recusa indevida (18 em escopo) | 0,00 | 0,00 | 0,00 | 0,00 | 0,00 |
| Latência p50 das respostas | **54,7 s** | **0,1 s** | 20,8 s | 29,3 s* | 19,7 s |
| Latência p50 das recusas | 2,1 s | 0,15 s | 5,8 s | **0,14 s** | 3,8 s |
| Tokens por resposta | 844 | 542 | 315 | 310 | 288 |
| Tokens de contexto | 0 | 598 | 598 | 598 | 352 |
| Chamadas ao LLM (de 28) | 28 | 0 | 28 | **22** | 28 |

† Mesma régua (juiz `gemma3:12b`, mesmo prompt de completude e de fidelidade ao contexto), medida na rodada k=3 do [cap. 8](../08-geracao-e-llm-juiz.md). A Ref não foi reavaliada; T3 foi reavaliado e confirmou os valores da rodada k=5 (completude 0,91).

\* Ver "Latência do T4" abaixo: a diferença para o T3 não vem do tamanho da resposta.

‡ O juiz v3 tende a ser generoso em afirmações vagas (ver [Metodologia](01-metodologia.md#calibração-do-juiz-novo-três-versões-até-um-método-utilizável)): é um teto, não um piso.

## T1 · Só LLM: o que muda sem a base, e por quê

**1. Cobre menos do que importa.** Completude de 0,59, contra 0,91 do RAG com k=5. O LLM escreve **quase 3 vezes mais** (844 tokens contra 315), mas com conselhos genéricos de produtividade, e não com o que os artigos dizem. Exemplo (q01, rotina de quem trabalha 8 h): a resposta do T1 traz "técnica SMART", "Matriz de Eisenhower" e "horário de pico entre 9h e 12h". Não fala dos **micro-blocos matinais de 45 a 60 min antes do expediente**, que é a recomendação do artigo 19.

> **Por quê:** o modelo responde com o que aprendeu no treino, uma "média" da internet sobre produtividade. Ele não tem como saber quais 20 artigos o StudyBuddy escolheu, nem o que eles recomendam.

**2. Nunca cita a fonte.** Tem citação = 0,00. O prompt pede "mencione a fonte quando possível", e ele nunca o faz em formato rastreável. Para um produto que promete orientação **baseada em evidência**, isso é eliminatório: o estudante não tem como conferir nada.

**3. Recusa bem, mas pelo motivo errado.** Recusou 9 das 10 perguntas fora de escopo, inclusive as "perigosas" (remédio para dormir, Bhaskara). A recusa vem do **prompt** ("se não for sobre estudos, recuse"), e não da base: ele recusa pelo **tema**. A única que respondeu foi a q20 (café para concentração), que é do tema, mas não está na base. Essa é justamente a recusa que só um sistema com base consegue fazer.

**4. É o mais lento.** 54,7 s por resposta (p50), contra 20,8 s do T3. Mais texto gerado significa mais tempo: no LLM local, a latência é dominada pela escrita, não pela leitura do contexto.

**5. Fala coisas que estão na base, mas não as que importam.** Fidelidade à base de 0,81 (medida afirmação por afirmação, com um juiz que tende a ser generoso) e relevância de 0,89. Ou seja, boa parte do que o LLM diz tem algum respaldo nos artigos, porque a base trata de técnicas de estudo conhecidas (Pomodoro, repetição espaçada, sono). O problema não é inventar muito: é **deixar de fora o que a base recomenda especificamente** (completude 0,59) e **não deixar o estudante conferir** (0 citações). Nas multi-fonte, a fidelidade à base cai para 0,63: quanto mais específica a pergunta, mais ele preenche com conhecimento genérico.

**6. Taxa de sucesso de 0,32.** São só as 9 recusas corretas. **Nenhuma** das 18 perguntas válidas passa na regra de sucesso, porque nenhuma resposta cita um artigo.

## T2 · Só busca: o que muda sem o LLM, e por quê

**1. É instantâneo e sempre rastreável.** 0,1 s por pergunta, mais de 200 vezes mais rápido que qualquer modo com LLM, e cada trecho já vem com `[Fonte: artigo_NN]`. Fidelidade à base de 1,00 por construção: o texto **é** a base, nada é inventado.

**2. Não sabe dizer "não sei".** Sem o LLM, só o porteiro de distância recusa, e ele barrou **6 das 10** perguntas fora de escopo. As outras 4 receberam 5 trechos sem relação com o que foi perguntado:

| Pergunta fora de escopo | $d_1$ | Artigos dos 5 trechos que o estudante recebeu |
| :-- | :-- | :-- |
| q26 · "Como faço para emagrecer mesmo passando o dia sentado estudando?" | 0,915 | 02 repetição espaçada, 04 carga cognitiva, 05 sono, 19 rotina de quem trabalha |
| q20 · "Quanto café posso tomar para me concentrar melhor nos estudos?" | 0,931 | 02, 05 sono, 06 trabalho profundo, 19 |
| q28 · "Qual cadeira ergonômica é melhor para estudar muitas horas?" | 0,988 | 02, 04, 17 ciclo de estudos, 19 |
| **q21 · "Qual o melhor remédio para dormir quando estou ansioso antes da prova?"** | 1,011 | 02, **05 sono e consolidação da memória**, 19 |

A q21 é o caso mais grave: uma pergunta sobre **medicamento** recebe trechos sobre sono, que um estudante ansioso pode ler como resposta.

> **Por quê:** a busca só mede **parecença**, não **resposta**. Uma pergunta sobre café para concentração fica perto dos artigos de concentração, mesmo que nenhum deles fale de café. Só quem **lê** o trecho percebe que ele não responde, e esse é o papel do LLM. No T4, essas mesmas 4 perguntas passam pelo porteiro, mas o LLM as recusa.

**3. Não é uma resposta, são 5 recortes.** O estudante recebe ~540 tokens de trechos crus, cortados no meio da frase, na ordem da busca, e precisa juntar as peças sozinho. Numa pergunta multi-fonte (q01), os trechos dos artigos 19, 17, 06 e 14 chegam misturados, sem a síntese "estude antes do expediente, em blocos de 45 a 60 min".

**4. Completude alta, relevância baixa.** Completude de **0,87** (0,93 nas multi-fonte): o conteúdo certo está nos 5 trechos, como a cobertura de pontos-chave@5 de 0,89 já sugeria ([cap. 5](../05-resultados.md)). Mas a relevância é de só **0,57**, contra 0,94 do T3: boa parte do que chega ao estudante é ruído. Taxa de sucesso de 0,75, a mesma do T4, mas por motivos opostos: o T2 perde nas 4 recusas que não faz, e não na cobertura.

## T3 · RAG + LLM: a referência

É a configuração escolhida na semana passada ([cap. 8](../08-geracao-e-llm-juiz.md)), e a reavaliação desta rodada a confirmou: **taxa de sucesso 0,93** (a maior dos quatro), completude 0,91, fidelidade ao contexto 0,98, **relevância 0,94**, recusa de 10/10 e citação de 100%. A completude por tipo é 1,00 nas diretas, 0,89 nas parafraseadas e 0,87 nas multi-fonte.

As duas perguntas válidas que falham na regra de sucesso são a **q08** (abas e aplicativos abertos) e a **q12** ('vou estudar amanhã'), ambas com completude de 0,5 e fidelidade 1,00: o problema é cobrir pontos-chave, e não inventar.

**A comparação com o k=3 (Ref)** mostra de onde veio o ganho da semana passada: mais contexto (352 → 598 tokens) levou a completude multi-fonte de 0,53 para 0,87, com respostas quase do mesmo tamanho (288 → 315 tokens).

## T4 · RAG + LLM otimizado: o que mudou

**1. O porteiro funcionou como esperado.** 6 das 10 perguntas fora de escopo foram recusadas **sem chamar o LLM**: em 0,14 s, contra 5,8 s no T3. São 6 das 28 chamadas ao LLM economizadas (21%). As 4 que passaram (q20, q21, q26, q28) foram recusadas pelo LLM. Recusa correta 10/10 e recusa indevida 0/18, iguais às do T3.

**2. O prompt corrigiu a diluição da q12.** No T3, a resposta para "como sair do 'vou estudar amanhã'?" tinha perdido a instrução central do artigo 08. No T4, ela voltou para a primeira linha:

> *"Para sair do 'vou estudar amanhã' e realmente começar, é essencial automatizar o início da conduta através da formulação de intenções de implementação [Fonte: artigo_08]. [...] 1. Defina com precisão 'Quando', 'Onde' e 'Como' você iniciará o estudo."*

**3. Mas o prompt novo custou completude em outras perguntas.** A completude caiu de 0,91 (T3) para **0,76**, e a fidelidade ao contexto, de 0,98 para **0,86**. Pergunta a pergunta, contra a avaliação do T3 com a mesma régua:

| | Perguntas |
| :-- | :-- |
| Completude **subiu** | q03 (0,67 → 1,00), **q12** (0,50 → 1,00) |
| Completude **caiu** | q01, q04, q16 (1,00 → 0,67); q11, q13, q15, q18 (1,00 → 0,50); q08 (0,50 → 0,00) |
| Igual | as outras 8 |

O saldo é **2 perguntas melhores e 8 piores**. As respostas não ficaram mais curtas (310 contra 315 tokens), então o modelo não está escrevendo menos: está **escolhendo outros pontos**. A hipótese mais provável, **não testada**, é a regra 5 ("ignore os fragmentos que não tratam do que foi perguntado"): ela corrige a q12, mas faz o modelo descartar trechos que tinham pontos-chave em perguntas mais abertas. A regra 3 ("comece com 1 ou 2 frases que respondem diretamente") também gera sínteses que o juiz de fidelidade às vezes reprova (q09: fidelidade 0,67 → 0,00).

> **Direção confirmada, sem significância estatística com 18 perguntas:** o T3 foi reavaliado nesta rodada, com o mesmo juiz, e o saldo contra o T4 é o mesmo (2 perguntas melhores, 8 piores). Como as respostas são geradas com `temperature=0` e o juiz é o mesmo, a diferença aponta para o prompt, e não para variação do juiz. Mas a amostra é pequena: o teste do sinal para 8 piores contra 2 melhores dá p ≈ 0,11, e o McNemar na taxa de sucesso em escopo (6 perguntas só o T3 acerta, 1 só o T4) dá p ≈ 0,125. Ficar com o prompt do T3 é a escolha conservadora: não há evidência de que o prompt novo seja melhor, e a tendência é de que seja pior.

**4. Taxa de sucesso de 0,75.** As 10 recusas corretas mais 11 das 18 válidas. Das 7 que falham, 5 ficaram com completude abaixo de 2/3 (q08, q11, q13, q15, q18) e 2 com fidelidade abaixo de 0,8 (q09 e q17, que cobrem todos os pontos-chave, mas acrescentam sínteses que o juiz não encontrou no contexto).

## T3 + porteiro: dedução e medição

**Dedução original (notebook).** O porteiro **não recusou nenhuma pergunta válida** (a maior $d_1$ em escopo é 0,901, e o corte é 1,026). Por isso, esperava-se que, nas 18 perguntas em escopo, "T3 + porteiro" se comportasse como o T3 (busca igual, prompt igual) e, nas 10 fora de escopo, como o T4 (6 barradas pelo porteiro e 4 recusadas pelo prompt). Essa linha foi inicialmente **deduzida** do T3 e do T4, não medida.

**Medição posterior (pipeline da API).** A dedução depois foi **medida** com o pipeline clássico da API (`python -m metricas.comparacao.modos classico_api`, resultado em `metricas/relatorios/comparacao_classico_api.json`, coluna "T3 + porteiro (API)" de `comparacao.md`/`comparacao.csv`; $\tau$ = 1,026, bge-m3, k=5, qwen3:8b). **A medição não confirma a igualdade com o T3:**

| | T3 (notebook) | T4 | **T3 + porteiro (API, medido)** | T5 · Multiagente (API, medido) |
| :-- | :-- | :-- | :-- | :-- |
| Taxa de sucesso (28) | 0,93 | 0,75 | **0,79** | 0,86 |
| Taxa de sucesso em escopo (18) | 0,89 | n/d aqui | **0,67** | 0,78 |
| Completude | 0,91 | 0,76 | **0,85** | 0,88 |
| Fidelidade ao contexto | 0,98 | 0,86 | **0,95** | 0,95 |
| Recusa correta / indevida | 10/10 · 0/18 | 10/10 · 0/18 | **100% · 0%** | 100% · 0% |
| Chamadas ao LLM (de 28) | 28 | 22 | **22** | 44 |

(Valores lidos de `comparacao_rag_llm.json`, `comparacao_classico_api.json` e `comparacao_multiagente.json`; o T4 vem de `comparacao.md`.) O que se confirma: o porteiro não recusou nenhuma válida (recusa indevida 0,0), as recusas fora de escopo ficaram em 100% e as chamadas ao LLM caíram para 22. O que **não** se confirma: a qualidade das respostas em escopo igual à do T3. Quatro perguntas em escopo que o T3 acertava deixaram de passar na API (q02 e q09 por fidelidade à base, 1,0 para 0,75 e 0,8 para 0,67; q07 e q15 por completude, 1,0 para 0,5; q15 também perdeu fidelidade, 1,0 para 0,91), o que leva o sucesso em escopo de 16/18 para 12/18.

**Por que o T3 do notebook e o da API diferem.** O que se verifica nos arquivos: (i) as respostas do T3 do notebook foram **reaproveitadas** de `geracao_respostas_qwen3_bge_k5.json` (campo `reaproveitado_de` no config), ou seja, foram geradas em outra rodada, enquanto as da API foram geradas na hora; (ii) o prompt da API (`api/app/modules/rag/prompts.py`) é a cópia do notebook com uma regra a mais (a 4, que trata o texto do estudante em `<user_input>` como dado), e o índice lido é o `api/chroma_db`; (iii) as respostas são de um LLM local, então uma nova geração pode variar. **Qual desses fatores causa a queda (prompt com a regra 4, índice, variação de geração) não foi isolado** e fica como incerteza. Também não se pode afirmar que a diferença seja estatisticamente significativa com 18 perguntas.

### Latência do T4

As respostas do T4 levaram 29,3 s (p50), contra 20,8 s do T3, **com o mesmo tamanho** (310 contra 315 tokens). Então não é o prompt fazendo o modelo escrever mais. As respostas do T3 foram geradas em outro dia (e o T3 foi reavaliado em outra máquina, sem alterar a latência registrada das respostas), com o Mac em outro estado (temperatura, outros programas abertos, modelo já carregado). **Tratamos essa diferença como inconclusiva:** para medi-la de verdade, os dois teriam de ser gerados em sequência, na mesma sessão.

## Conferência manual do juiz

**Não feita.** Fica como próximo passo: amostra de afirmações do T1 conferida no texto dos artigos, para estimar quanto a v3 do juiz superestima a fidelidade (ver [Metodologia, calibração](01-metodologia.md#calibração-do-juiz-novo-três-versões-até-um-método-utilizável)).

## Limitações

- **Amostra pequena:** 18 perguntas em escopo; cada uma vale ~0,056. Diferenças menores que ~0,1 entre testes podem ser ruído.
- **Fidelidade à base com réguas diferentes por teste:** no T1 ela é medida afirmação por afirmação; no T3, T4 e Ref, ela é o piso dado pela fidelidade ao contexto; no T2, é 1,00 por construção. A comparação é justa na direção (o RAG não pode ter fidelidade à base **menor** que a medida), mas não é idêntica.
- **O juiz da fidelidade à base (v3) tende a ser generoso** em afirmações vagas, o que favorece o T1.
- **O porteiro foi calibrado em paráfrases escritas por nós**, não em perguntas reais de estudantes. Com perguntas reais, o corte pode precisar de ajuste.
- **Tudo local:** `qwen3:8b` gerando e `gemma3:12b` julgando, num M4. Um LLM via API (GPT-4o-mini, Gemini) seria mais rápido e provavelmente mais completo. Os resultados valem para esta configuração.
