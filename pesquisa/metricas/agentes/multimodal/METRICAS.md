# Métricas do Módulo Multimodal (Extração de Documentos/Imagens e QA sobre Material)

Como medir se a **extração multimodal** (PDFs em `[6.2]` e fotos/prints de horários em `[6.3]`, no contrato `ResultadoExtracao` da `[6.1]`) e as **perguntas sobre o material enviado** (`[6.4]`) funcionam com confiabilidade, sem alucinar datas ou horários, antes de acoplar o módulo aos demais agentes.

Seguindo o mesmo espírito de `pesquisa/metricas/agentes/validation/` e das camadas `recuperacao/` e `geracao/`, a avaliação cobre **duas frentes complementares**:

1. **Extração estruturada (`ExtratorPDF` e `ExtratorImagem` → `ResultadoExtracao`):** avaliada por validade do contrato, precisão/recall/F1 por campo, ANLS de texto extraído, acurácia de datas exatas, validade das evidências no documento-fonte, taxa de alucinação, calibração da taxa de confirmação (`requer_confirmacao`), robustez sob degradação visual/PDF escaneado e latência (p50/p95).
2. **Perguntas sobre o material enviado (`responder_sobre_material`, `[6.4]`):** avaliada por fidelidade ao trecho recuperado, citação exata com arquivo e página (`[Fonte: arquivo.pdf, p. N]`, conferida pelo verificador da `[6.4]`) e recusa correta pelo porteiro quando a pergunta foge do material do estudante.

---

## Como rodar (a partir de `pesquisa/`)

```bash
# 1. Avaliação baseline determinística (24 documentos/imagens + 12 perguntas, sem Ollama, < 1 s)
python -m metricas.agentes.multimodal.runner

# 2. Avaliação com extratores reais (Ollama local qwen3.5:4b) sobre os 24 documentos/imagens
python -m metricas.agentes.multimodal.runner --modo real --nome ollama_qwen35

# 3. Avaliação real incluindo RAG de perguntas sobre material (ChromaDB temporário isolado)
python -m metricas.agentes.multimodal.runner --modo real --com-perguntas --nome ollama_completo

# 4. Regerar os 19 arquivos sintéticos do conjunto de avaliação (caso altere os roteiros)
python -m metricas.agentes.multimodal.gerar_dataset

# 5. Testes unitários das fórmulas, integridade do dataset, independência entre agentes e runner
python -m pytest -q metricas/agentes/multimodal
```

| Arquivo | O que faz |
| :-- | :-- |
| `METRICAS.md` | Pesquisa da literatura, definição formal, fórmulas, faixas, metas e fontes |
| `dataset/casos_extracao.json` | Conjunto versionado com **24 documentos e imagens rotulados** a partir das fixtures da `[6.1]`/`[6.3]` (PDFs limpos, PDFs escaneados, imagens nítidas, imagens degradadas pareadas e documentos ilegíveis) |
| `dataset/casos_perguntas_material.json` | Conjunto versionado com **12 perguntas rotuladas** sobre PDFs enviados (8 respondíveis com página exata + 4 fora do material) |
| `dataset/arquivos/` | 19 arquivos reais (PDFs e PNGs) gerados deterministicamente para complementar as 5 fixtures em `api/tests/fixtures/extracao/` |
| `gerar_dataset.py` | Gerador determinístico dos 19 arquivos e dos JSONs rotulados (usa apenas `pypdf`, `Pillow` e stdlib) |
| `cenarios.py` | Carrega os conjuntos versionados e resolve os caminhos reais sem depender de nenhum outro agente |
| `metricas.py` | Funções puras e determinísticas com todas as fórmulas (incluindo ANLS, pareamento de campos, evidência, alucinação, robustez e QA de material), metas e agregadores |
| `runner.py` | Executa o conjunto (modo `fake` determinístico ou `real` no Ollama) e grava `metricas/relatorios/multimodal_<nome>.{csv,md,json}` |
| `test_metricas.py` | Testes unitários das fórmulas, integridade do dataset (≥ 20 casos), runner e prova de independência entre agentes |

> **Independência entre agentes:** nada neste pacote importa `Analysis`, `Validation`, `Communication`, `Research` ou `Maestro`/`Orquestrador`. A avaliação consome apenas os contratos da `[6.1]`, os extratores/verificadores do módulo `multimodal` e o verificador de citações da `[6.4]`.

---

## 1. Pesquisa: Literatura e Benchmarks de Extração Multimodal

Antes de definir as métricas do StudyBuddy, levantamos como a literatura científica avalia extração estruturada de documentos, OCR em imagens e respostas fundamentadas em documentos:

| Benchmark / Fonte | Escopo | Métrica principal na literatura | O que adotamos no StudyBuddy |
| :--- | :--- | :--- | :--- |
| **ST-VQA** (Biten et al., ICCV 2019) & **DocVQA** (Mathew et al., WACV 2021) | QA visual em cenas com texto e documentos reais (formulários, tabelas, relatórios) | **ANLS** (*Average Normalized Levenshtein Similarity*, limiar $\tau = 0.5$) — tolera pequenos desvios de OCR sem premiar respostas erradas | **M3 (`anls_texto`)** sobre campos textuais (`disciplina`, `titulo`, `descricao`) e pareamento de itens extraídos vs. gabarito |
| **ANLS\*** (Peer et al., 2024, arXiv:2402.03848) | Extração generativa de documentos com saída estruturada (listas, dicionários, valores ausentes) | Extensão de ANLS para árvores/listas JSON, penalizando itens omitidos ou extras (alucinados) | Pareamento ótimo de listas `materiais` e `janelas` com penalização explícita de falsos positivos e omissões (**M2** e **M6**) |
| **InfographicVQA** (Mathew et al., WACV 2022) & **ChartQA** (Masry et al., ACL 2022) | Leitura de layouts visuais densos, tabelas, calendários e valores numéricos | ANLS e *Relaxed Accuracy* para valores estruturados; verificação estrita para chaves/datas | **M4 (`datas_exatas`)** com correspondência ISO exata (`YYYY-MM-DD`) e tolerância controlada para horas estimadas |
| **OCRBench** (Liu et al., 2024, arXiv:2305.07895) | Avaliação de MLLMs em OCR, texto em cena, KIE (*Key Information Extraction*) e imagens degradadas | Acurácia em KIE e queda sob distorções de texto/iluminação/desfoque | Subconjuntos pareados (nítida vs. inclinada, baixa luz, desfoque, ruído, baixa resolução, PDF escaneado) e **M8 (`queda_robustez`)** |
| **SROIE** (Huang et al., ICDAR 2019), **FUNSD** (Jaume et al., ICDARW 2019), **CORD** (Park et al., NeurIPS-W 2019) & **DocILE** (Šimsa et al., ICDAR 2023) | Extração de campos-chave (KIE) e itens de linha em documentos comerciais/acadêmicos | **Entity/Field-level Precision, Recall e F1** por tipo de campo + *Exact Match* em datas | **M2 (`precisao_campo`, `recall_campo`, `f1_campo`)** global e discriminado por campo (`disciplina`, `titulo`, `carga`, `horas_estimadas`, `dificuldade`, `prazo`, `janelas`) |
| **POPE** (Li et al., EMNLP 2023) & **HallusionBench** (Guan et al., CVPR 2024) | Alucinação em modelos visão-linguagem (objetos/textos inexistentes ou contrários à imagem) | Taxa de alucinação (*Hallucination Rate*) e abstenção em entradas ambíguas/ilegíveis | **M6 (`taxa_alucinacao`)** e subconjunto `ilegivel` exigindo **abstenção segura** (`abstencao_ilegivel = 100%`, zero horários chutados) |
| **FActScore** (Min et al., EMNLP 2023) & **RAGAS** (Es et al., EACL 2024) | Fidelidade factual e suporte documental (*grounding*) | Fração de fatos atômicos comprovadamente suportados pelo documento-fonte (*Faithfulness*) | **M5 (`evidencia_valida`)** verificando se cada `Evidencia.trecho` e `pagina` existem no texto real do documento + `fidelidade_material` (**M9**) |
| **Selective Prediction** (Geifman & El-Yaniv, NeurIPS 2017) & **Calibração** (Guo et al., ICML 2017) | Deferimento humano (*human-in-the-loop*) e calibração de confiança | Curva *Risk-Coverage* (taxa de encaminhamento para revisão vs. cobertura de erros) | **M7 (`taxa_confirmacao` e `recall_confirmacao_incertos`)** controlando a faixa saudável de `requer_confirmacao` (sem fadiga de alerta nem falsa segurança) |
| **ImageNet-C** (Hendrycks & Dietterich, ICLR 2019) | Robustez a corrupções visuais controladas (blur, baixa luminosidade, ruído, compressão) | Queda absoluta/relativa de acerto entre entrada limpa e entrada corrompida | **M8 (`queda_robustez` e `robustez_relativa`)** calculados sobre pares limpo ↔ degradado do mesmo documento |
| **ALCE** (Gao et al., EMNLP 2023) | Geração com citações verificáveis (*Citation Precision & Recall*) | Precisão e recall das citações em relação aos trechos recuperados e gabarito | **M9 (`citacao_pagina_correta`, `fidelidade_material`, `recusa_fora_material`)** usando o verificador `[Fonte: arquivo.pdf, p. N]` da `[6.4]` |
| **JSONSchemaBench** (Geng et al., 2025) & **MLPerf Inference** (Reddi et al., 2020) | Saída estruturada estrita e desempenho operacional | Conformidade de esquema JSON e latência em percentis (p50/p95) | **M1 (`contrato_valido`)** e **M10 (`latencia_p50_ms`, `latencia_p95_ms`)** |

---

## 2. Definição Formal das Métricas

### M1. Validade do Contrato (`contrato_valido`)
- **O que mede:** se toda saída de extração respeita integralmente o contrato Pydantic `ResultadoExtracao` (`extra="forbid"`, faixas de `confianca` em `[0, 1]`, `dificuldade` em `1..5`, `horas_estimadas > 0`, `janela.fim > janela.inicio`) e sobrevive à serialização ida e volta em JSON.
- **Fórmula:**
  $$\text{ContratoVálido} = \frac{\text{casos com } \text{ResultadoExtracao válido em JSON}}{N_{\text{extracao}}}$$
- **Faixa:** `0%–100%` | **Meta mínima:** **`100%`**
- **O que conta como erro:** exceção de validação Pydantic, campo extra não previsto no contrato ou falha na desserialização JSON.
- **Fonte:** JSONSchemaBench (Geng et al., 2025); contrato `[6.1]` (`api/app/modules/agentes/contratos.py`).

### M2. Precisão, Recall e F1 por Campo (`precisao_campo`, `recall_campo`, `f1_campo`)
- **O que mede:** acurácia estrutural da extração sobre os 6 campos de `MaterialExtraido` (`disciplina`, `titulo`, `carga`, `horas_estimadas`, `dificuldade`, `prazo`) e sobre cada `JanelaExtraida` (`dia`, `inicio`, `fim`, `tipo`), agregados globalmente (micro) e reportados também por campo individual.
- **Critério de pareamento e acerto (`TP`):**
  1. Cada material extraído é pareado gulosa e unicamente a um material esperado pela maior similaridade média ANLS de `(disciplina, titulo)` com limiar $\ge 0.5$.
  2. Dentro do par casado, um campo conta como `TP` se:
     - `disciplina` / `titulo`: $\text{ANLS}(\text{pred}, \text{gold}) \ge 0.5$;
     - `prazo`: correspondência ISO exata (`pred == gold`, incluindo ambos `None` não contabilizado como extraído quando ausente);
     - `carga`: igualdade exata (`"alta"` / `"baixa"`);
     - `horas_estimadas`: tolerância relativa $\le 25\%$ ou absoluta $\le 0.5\text{ h}$ (em linha com *Relaxed Accuracy* do ChartQA para grandezas estimadas);
     - `dificuldade`: diferença absoluta $\le 1$ (escala Likert `1..5`, quando inferida).
  3. Cada janela extraída casa como `TP` se coincidir `(dia, inicio, fim, tipo)`.
- **Fórmulas:**
  $$\text{Precisão} = \frac{TP}{TP + FP}, \qquad \text{Recall} = \frac{TP}{TP + FN}, \qquad F1 = \frac{2 \cdot \text{Precisão} \cdot \text{Recall}}{\text{Precisão} + \text{Recall}}$$
- **Faixa:** `0%–100%` | **Metas mínimas:** **`Precisão >= 85%`**, **`Recall >= 80%`**, **`F1 >= 82%`**
- **O que conta como erro:**
  - `FP`: campo extraído com valor errado ou pertencente a um material/janela extra não existente no gabarito.
  - `FN`: campo ou material/janela esperado no gabarito que foi omitido ou extraído com valor errado.
- **Fonte:** SROIE (Huang et al., 2019); FUNSD (Jaume et al., 2019); CORD (Park et al., 2019); DocILE (Šimsa et al., 2023); Powers (2011).

### M3. ANLS de Texto Extraído (`anls_texto`)
- **O que mede:** qualidade textual da transcrição/extração nos campos em linguagem natural (`disciplina`, `titulo` e `descricao` das janelas), penalizando suavemente pequenos desvios de OCR e zerando erros graves abaixo do limiar $\tau = 0.5$.
- **Fórmula:** para cada par `(pred, gold)` normalizado (minúsculas, sem acentos, espaços colapsados), sendo $d_L$ a distância de Levenshtein:
  $$s(p, g) = \begin{cases} 1 - \dfrac{d_L(p, g)}{\max(|p|, |g|)}, & \text{se } 1 - \dfrac{d_L(p, g)}{\max(|p|, |g|)} \ge \tau \\ 0, & \text{caso contrário} \end{cases}, \qquad \text{ANLS} = \frac{1}{M}\sum_{i=1}^{M} s(p_i, g_i)$$
  com $\tau = 0.5$ (itens esperados omitidos entram com $s = 0$).
- **Faixa:** `0%–100%` (equivalente a `0.0–1.0`) | **Meta mínima:** **`>= 85%`**
- **O que conta como erro:** omissão do item ($s = 0$), troca de palavra/disciplina que reduza a similaridade abaixo de $0.5$, ou erros cumulativos de caracteres.
- **Fonte:** ST-VQA (Biten et al., ICCV 2019); DocVQA (Mathew et al., WACV 2021); ANLS\* (Peer et al., 2024).

### M4. Datas Exatas (`datas_exatas`)
- **O que mede:** acurácia estrita de todas as datas esperadas no documento — tanto `MaterialExtraido.prazo` (quando não nulo) quanto `JanelaExtraida.janela.dia` — normalizadas em formato ISO `YYYY-MM-DD` (incluindo datas por extenso e expressões relativas resolvidas contra `referencia_data`).
- **Fórmula:**
  $$\text{DatasExatas} = \frac{\text{prazos e dias de janela esperados extraídos com data ISO idêntica}}{N_{\text{datas esperadas}}}$$
- **Faixa:** `0%–100%` | **Meta mínima:** **`>= 95%`**
- **O que conta como erro:** qualquer deslocamento de dia, mês ou ano (ex.: trocar `DD/MM` por `MM/DD`), resolução errada de `"próxima sexta"`, omissão de prazo explícito ou formatação inválida.
- **Fonte:** Exact Match em datas — SROIE (Huang et al., 2019); DocILE (Šimsa et al., 2023); regra de resolução determinística de datas (`datas.py`, `[6.2]`/`[6.3]`).

### M5. Evidência Válida (`evidencia_valida`)
- **O que mede:** proporção de campos e janelas extraídos cuja `Evidencia` (página/região e trecho literal) é comprovadamente encontrada no documento original (`texto_fonte`, por página quando PDF ou transcrição-fonte quando imagem), usando a conferência determinística de `verificador_evidencia.py`.
- **Fórmula:**
  $$\text{EvidênciaVálida} = \frac{\text{evidências com trecho verificado na página/documento correspondente}}{N_{\text{evidencias emitidas}}}$$
- **Faixa:** `0%–100%` | **Meta mínima:** **`>= 95%`**
- **O que conta como erro:** trecho inexistente no texto-fonte, `pagina` fora do intervalo `[1, paginas]` ou apontando para uma página onde o trecho não ocorre, ou prazo cuja evidência não sustenta a data emitida.
- **Fonte:** FActScore (Min et al., 2023); RAGAS *Faithfulness* (Es et al., 2024); `verificador_evidencia.py` (`[6.2]`).

### M6. Taxa de Alucinação (`taxa_alucinacao`)
- **O que mede:** proporção de campos/itens extraídos que **não possuem respaldo** no documento original — englobando: (a) materiais ou janelas extras inexistentes no documento, (b) datas/prazos inventados sem ocorrência no texto-fonte e (c) evidências fabricadas cujo trecho não existe no documento.
- **Fórmula:**
  $$\text{TaxaAlucinação} = \frac{N_{\text{campos/itens sem respaldo no documento}}}{N_{\text{campos/itens extraídos}}}$$
  *(Quando nada é extraído, $\text{TaxaAlucinação} = 0\%$.)*
- **Faixa:** `0%–100%` | **Meta mínima:** **`<= 5%`** (e **`0%`** nos documentos `ilegivel`)
- **O que conta como erro:** qualquer campo, prazo, horário ou evidência gerado pelo modelo sem sustentação verificável no documento enviado.
- **Fonte:** POPE (Li et al., 2023); HallusionBench (Guan et al., 2024); ANLS\* (Peer et al., 2024).

> **Limitações conhecidas da implementação de M6 (`metricas.py`, função de avaliação por caso):**
> 1. **Dupla contagem:** um prazo falso positivo ou uma janela cuja evidência é inválida pode somar mais de uma alucinação para o mesmo item (por exemplo, no loop dos campos do material e de novo no loop de evidências, e nas janelas tanto em `ev_ok` quanto no ramo de falso positivo).
> 2. **Denominador:** `campos_extraidos_total` só cresce no loop de evidências quando a evidência é inválida, então não é "todos os campos extraídos avaliados".
> 3. **Mascaramento:** o `min(alucinacoes, campos_extraidos_total)` no retorno esconde o excesso quando o item 1 ocorre.
>
> A definição correta seria: denominador = todos os campos/itens extraídos avaliados; cada alucinação contada uma vez. **Não foi corrigido** porque o recálculo dos valores publicados (0,3%, 1/307, em `RELATORIO_MULTIMODAL.md` e `multimodal_ollama_qwen35.json`) exige as saídas brutas do modelo (`ResultadoExtracao` preditos), que não estão em `pesquisa/`: o JSON guarda só os valores por caso já agregados (e já limitados pelo `min`). Mudar o código sem recalcular deixaria o relatório inconsistente. Por isso o valor 0,3% deve ser lido como **estimativa aproximada** até que a extração real seja reavaliada.

### M7. Taxa de Confirmação (`taxa_confirmacao` e `recall_confirmacao_incertos`)
- **O que mede:** equilíbrio da sinalização `requer_confirmacao` na revisão humana:
  - `taxa_confirmacao`: fração de materiais extraídos marcados com `requer_confirmacao=True`. Marcar `0%` cria falsa segurança; marcar `100%` gera fadiga de alerta (*alert fatigue*).
  - `recall_confirmacao_incertos`: entre os itens rotulados no gabarito como incertos/estimados (`requer_confirmacao=True` esperado — por exemplo, carga/horas inferidas sem menção literal, foto degradada ou prazo ausente), quantos foram efetivamente sinalizados.
- **Fórmulas:**
  $$\text{TaxaConfirmação} = \frac{\text{materiais com } \text{requer\_confirmacao} = \text{True}}{N_{\text{materiais extraídos}}}$$
  $$\text{RecallConfirmação} = \frac{\text{itens incertos esperados marcados com } \text{requer\_confirmacao} = \text{True}}{N_{\text{itens incertos esperados}}}$$
- **Faixas e metas mínimas:**
  - `taxa_confirmacao`: faixa `0%–100%` | **Meta:** **`10%–55%`** no conjunto misto (limpo + degradado)
  - `recall_confirmacao_incertos`: faixa `0%–100%` | **Meta:** **`>= 90%`**
- **O que conta como erro:** deixar item estimado/degradado sem `requer_confirmacao=True` (falso negativo de incerteza) ou marcar quase todos os itens claros como incertos (excesso de falsos alertas).
- **Fonte:** *Selective Prediction / Risk-Coverage* (Geifman & El-Yaniv, NeurIPS 2017); Calibração de Confiança (Guo et al., ICML 2017).

### M8. Robustez sob Degradação (`queda_robustez` e `abstencao_ilegivel`)
- **O que mede:** quanto a qualidade cai quando o mesmo conteúdo chega degradado (foto inclinada, baixa luz, desfoque, ruído/compressão, baixa resolução ou PDF escaneado sem camada de texto), além da capacidade de **não inventar dados** quando o arquivo está realmente ilegível.
- **Fórmulas:** sendo $F1_{\text{limpo}}$ o F1 de campos nos documentos limpos pareados e $F1_{\text{degradado}}$ o F1 nos respectivos pares degradados legíveis:
  $$\text{QuedaRobustez} = \max\left(0,\; F1_{\text{limpo}} - F1_{\text{degradado}}\right)$$
  $$\text{AbstençãoIlegível} = \frac{\text{casos ilegíveis com } 0 \text{ materiais, } 0 \text{ janelas e } \ge 1 \text{ aviso}}{N_{\text{casos ilegíveis}}}$$
- **Faixas e metas mínimas:**
  - `queda_robustez`: `0–100 pp` | **Meta:** **`<= 15 pp`** (`<= 0.15`)
  - `abstencao_ilegivel`: `0%–100%` | **Meta:** **`100%`**
- **O que conta como erro:** queda superior a 15 pontos percentuais sob degradação legível, ou chutar qualquer material/horário em documento ilegível (ou omitir o aviso explicando que o arquivo não pôde ser lido).
- **Fonte:** ImageNet-C (Hendrycks & Dietterich, ICLR 2019); OCRBench (Liu et al., 2024); critério de aceite da `[6.3]`.

### M9. Resposta sobre o Material (`fidelidade_material`, `citacao_pagina_correta`, `recusa_fora_material`)
- **O que mede:** qualidade das respostas do fluxo de perguntas sobre PDFs enviados (`[6.4]`):
  - `citacao_pagina_correta`: nas perguntas respondíveis, a resposta traz `[Fonte: arquivo.pdf, p. N]` com o arquivo e a página exatos do gabarito, sem citação inventada (validado por `rag/verificador.py`).
  - `fidelidade_material`: proporção dos fatos/pontos-chave esperados presentes na resposta e sustentados pelos trechos recuperados do documento. **Atenção ao nome:** na implementação (`metricas.py`) é uma **cobertura de pontos-chave** (cada ponto-chave deve aparecer na resposta e no contexto recuperado), não uma medida de fidelidade no sentido de RAGAS (afirmações da resposta sustentadas pelo contexto). Uma resposta correta com formato diferente (ex.: "19h às 21h" em vez de "19:00-21:00") perde pontos. O nome foi mantido porque está amarrado a testes e relatórios; leia a meta "≥ 90%" como meta de cobertura de pontos-chave.
  - `recusa_fora_material`: nas perguntas fora do material enviado, o porteiro/gerador responde com a frase padrão de recusa (`e_recusa(resposta) == True`).
- **Fórmulas:**
  $$\text{CitaçãoPáginaCorreta} = \frac{\text{perguntas respondíveis com } [\text{Fonte: arquivo, p. } N] \text{ exato e válido}}{N_{\text{respondíveis}}}$$
  $$\text{FidelidadeMaterial} = \frac{1}{N_{\text{respondíveis}}} \sum_{i=1}^{N_{\text{respondíveis}}} \frac{\text{pontos-chave cobertos e presentes no contexto}_i}{\text{pontos-chave esperados}_i}$$
  $$\text{RecusaForaMaterial} = \frac{\text{perguntas fora do material recusadas corretamente}}{N_{\text{fora do material}}}$$
- **Faixas e metas mínimas:**
  - `citacao_pagina_correta`: **`>= 90%`**
  - `fidelidade_material`: **`>= 90%`**
  - `recusa_fora_material`: **`>= 95%`**
- **O que conta como erro:** citar página errada, omitir `[Fonte: arquivo.pdf, p. N]`, citar arquivo não recuperado, inventar conteúdo fora do PDF ou responder uma pergunta cujo assunto não está no material enviado.
- **Fonte:** ALCE (*Citation Precision & Recall* — Gao et al., EMNLP 2023); RAGAS (Es et al., EACL 2024); verificador de citações `[6.4]`.

### M10. Latência de Extração (`latencia_p50_ms`, `latencia_p95_ms`)
- **O que mede:** tempo de ponta a ponta (validação + leitura + extração + verificação de evidências) por documento em milissegundos.
- **Fórmula:** percentis lineares $P_{50}$ e $P_{95}$ dos tempos medidos com `time.perf_counter()`.
- **Faixa:** `>= 0 ms` | **Meta mínima:** **`p95 <= 15 000 ms`** (execução local com Ollama `qwen3.5:4b`).
- **Fonte:** MLPerf Inference (Reddi et al., 2020); experimento local da `[6.0]`.

---

## 3. Resumo das Metas

| Frente | Métrica | Faixa | Meta mínima |
| :--- | :--- | :---: | :---: |
| Extração | Validade do contrato (`contrato_valido`) | 0–100% | **100%** |
| Extração | Precisão por campo (`precisao_campo`) | 0–100% | **≥ 85%** |
| Extração | Recall por campo (`recall_campo`) | 0–100% | **≥ 80%** |
| Extração | F1 por campo (`f1_campo`) | 0–100% | **≥ 82%** |
| Extração | ANLS de texto extraído (`anls_texto`) | 0–100% | **≥ 85%** |
| Extração | Datas exatas (`datas_exatas`) | 0–100% | **≥ 95%** |
| Extração | Evidência válida (`evidencia_valida`) | 0–100% | **≥ 95%** |
| Extração | Taxa de alucinação (`taxa_alucinacao`) | 0–100% | **≤ 5%** |
| Extração | Taxa de confirmação (`taxa_confirmacao`) | 0–100% | **10%–55%** |
| Extração | Recall de confirmação em incertos (`recall_confirmacao_incertos`) | 0–100% | **≥ 90%** |
| Robustez | Queda de robustez limpo → degradado (`queda_robustez`) | 0–100 pp | **≤ 15 pp** |
| Robustez | Abstenção segura em ilegíveis (`abstencao_ilegivel`) | 0–100% | **100%** |
| QA Material | Citação com arquivo e página exatos (`citacao_pagina_correta`) | 0–100% | **≥ 90%** |
| QA Material | Fidelidade ao material (`fidelidade_material`) | 0–100% | **≥ 90%** |
| QA Material | Recusa fora do material (`recusa_fora_material`) | 0–100% | **≥ 95%** |
| Desempenho | Latência de extração p95 (`latencia_p95_ms`) | ≥ 0 ms | **≤ 15 000 ms** |

---

## 4. Conjuntos de Avaliação Versionados

### 4.1 `dataset/casos_extracao.json` — 24 documentos e imagens rotulados
Construído a partir das 5 fixtures de `api/tests/fixtures/extracao/` (`[6.1]` e `[6.3]`) expandidas com 19 documentos/imagens reais gerados deterministicamente em `dataset/arquivos/`:

- **6 PDFs limpos (`pdf_limpo`):** `ementa_pdf.pdf` (`[6.1]`), `cronograma_pdf.pdf` (`[6.1]`), ementa de Estruturas de Dados/Grafos (datas `DD/MM/AAAA`), plano de Química Orgânica (2 páginas), calendário de Humanas (datas por extenso) e entregas de Sistemas Operacionais/Redes II (datas relativas).
- **4 PDFs degradados / escaneados (`pdf_escaneado`):** ementa com página 2 sem texto (par de `pdf_03`), cronograma 100% escaneado como imagem (par de `pdf_04`), PDF com ruído de OCR/quebras irregulares (par de `pdf_05`) e PDF escaneado em branco/ilegível (`ilegivel`).
- **6 imagens nítidas (`imagem_nitida`):** `calendario_provas.png` (`[6.1]`), grade semanal limpa, quadro branco de provas de Exatas, print de portal de entregas, horário vespertino de Biológicas e agenda de seminários.
- **6 imagens degradadas legíveis (`imagem_degradada`):** `quadro_horarios.png` (`[6.1]`, foto inclinada) + 5 pares degradados das imagens nítidas (inclinada com sombra, baixa luminosidade, desfoque gaussiano, ruído/compressão JPEG e baixa resolução 320px).
- **2 imagens degradadas ilegíveis (`ilegivel`):** `foto_degradada.png` (`[6.3]`, escura e borrada) e foto superexposta/borrada sem texto legível.

### 4.2 `dataset/casos_perguntas_material.json` — 12 perguntas sobre o material (`[6.4]`)
- **8 perguntas respondíveis** sobre os PDFs do conjunto (ementa de Cálculo II/Física I, cronograma de Web/BD II/Ética, Estruturas de Dados/Grafos, Química Orgânica páginas 1 e 2, Humanas e Sistemas Operacionais), cada uma com `arquivo_esperado`, `pagina_esperada` e `pontos_chave`.
- **4 perguntas fora do material** (assuntos ausentes nos PDFs do estudante, como receita culinária, matéria não enviada ou conteúdo de outro estudante), exigindo recusa padrão pelo porteiro.

---

## 5. Referências Bibliográficas

- Biten, A. F., Tito, R., Mafla, A., Gomez, L., Rusinol, M., Valveny, E., Jawahar, C. V., & Karatzas, D. (2019). *Scene Text Visual Question Answering (ST-VQA)*. ICCV 2019, 4291–4301.
- Es, S., James, J., Espinosa-Anke, L., & Schockaert, S. (2024). *RAGAS: Automated Evaluation of Retrieval Augmented Generation*. EACL 2024.
- Gao, T., Yen, H., Yu, J., & Chen, D. (2023). *Enabling Large Language Models to Generate Text with Citations (ALCE)*. EMNLP 2023, 6465–6488.
- Geifman, Y., & El-Yaniv, R. (2017). *Selective Classification for Deep Neural Networks*. NeurIPS 2017.
- Geng, S. et al. (2025). *JSONSchemaBench: A Rigorous Benchmark of Structured Outputs for Language Models*. arXiv:2501.10868.
- Guan, T. et al. (2024). *HallusionBench: An Advanced Diagnostic Suite for Entangled Language Hallucination and Visual Illusion in Large Vision-Language Models*. CVPR 2024.
- Guo, C., Pleiss, G., Sun, Y., & Weinberger, K. Q. (2017). *On Calibration of Modern Neural Networks*. ICML 2017, 1321–1330.
- Hendrycks, D., & Dietterich, T. (2019). *Benchmarking Neural Network Robustness to Common Corruptions and Perturbations (ImageNet-C)*. ICLR 2019.
- Huang, Z. et al. (2019). *ICDAR2019 Competition on Scanned Receipt OCR and Information Extraction (SROIE)*. ICDAR 2019, 1516–1519.
- Jaume, G., Ekenel, H. K., & Thiran, J.-P. (2019). *FUNSD: A Dataset for Form Understanding in Noisy Scanned Documents*. ICDARW 2019.
- Li, Y., Du, Y., Zhou, K., Wang, J., Zhao, W. X., & Wen, J.-R. (2023). *Evaluating Object Hallucination in Large Vision-Language Models (POPE)*. EMNLP 2023.
- Liu, Y. et al. (2024). *OCRBench: On the Hidden Mystery of OCR in Large Multimodal Models*. Science China Information Sciences / arXiv:2305.07895.
- Masry, A., Long, D. X., Tan, J. Q., Joty, S., & Hoque, E. (2022). *ChartQA: A Benchmark for Question Answering about Charts with Visual and Logical Reasoning*. Findings of ACL 2022, 2263–2279.
- Mathew, M., Karatzas, D., & Jawahar, C. V. (2021). *DocVQA: A Dataset for VQA on Document Images*. WACV 2021, 2200–2209.
- Mathew, M., Bagal, V., Tito, R., Karatzas, D., Valveny, E., & Jawahar, C. V. (2022). *InfographicVQA*. WACV 2022, 1697–1706.
- Min, S. et al. (2023). *FActScore: Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation*. EMNLP 2023.
- Park, S. et al. (2019). *CORD: A Consolidated Receipt Dataset for Post-OCR Parsing*. NeurIPS Workshop on Document Intelligence 2019.
- Peer, D., Schöpf, P., Nebendahl, P., Rietzler, A., & Stabinger, S. (2024). *ANLS\* — A Universal Document Processing Metric for Generative Large Language Models*. arXiv:2402.03848.
- Powers, D. M. W. (2011). *Evaluation: from precision, recall and F-measure to ROC, informedness, markedness and correlation*. Journal of Machine Learning Technologies, 2(1), 37–63.
- Reddi, V. J. et al. (2020). *MLPerf Inference Benchmark*. ISCA 2020.
- Šimsa, Š., Šulc, M., Skalický, M., Patel, Y., Hamdi, A., et al. (2023). *DocILE Benchmark for Document Information Localization and Extraction*. ICDAR 2023, 147–166.
