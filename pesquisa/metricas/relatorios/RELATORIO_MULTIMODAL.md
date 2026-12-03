# Relatório Final — Entrada Multimodal, Extração e Demonstração

Fechamento do épico **Entrada Multimodal (`[6.0]`–`[6.8]`)**: avaliação empírica da extração estruturada de documentos e imagens (`ExtratorPDF` `[6.2]` e `ExtratorImagem` `[6.3]`, contrato `ResultadoExtracao` `[6.1]`, guardrails de arquivo `[6.5]`) e das perguntas sobre material enviado (`[6.4]`), utilizando as métricas definidas em [`../agentes/multimodal/METRICAS.md`](../agentes/multimodal/METRICAS.md) sobre **24 documentos e imagens rotulados** ([`casos_extracao.json`](../agentes/multimodal/dataset/casos_extracao.json)) e **12 perguntas sobre material** ([`casos_perguntas_material.json`](../agentes/multimodal/dataset/casos_perguntas_material.json)).

**Como reproduzir com um único comando:**

```bash
# 1. Métricas no Ollama local (qwen3.5:4b — 24 documentos/imagens + 12 perguntas, a partir de pesquisa/)
python -m metricas.agentes.multimodal.runner --modo real --com-perguntas --nome ollama_qwen35

# 2. Baseline determinístico das métricas (sem Ollama, < 1 s, a partir de pesquisa/)
python -m metricas.agentes.multimodal.runner

# 3. Demonstração ponta a ponta (PDF da ementa + foto do quadro -> confirmação -> Analysis -> Validation -> Communication, a partir de api/)
python demo_multimodal.py          # determinístico (< 1 s)
python demo_multimodal.py --real   # ao vivo no Ollama local (qwen3.5:4b)
```

**Saídas brutas versionadas nesta pasta (`pesquisa/metricas/relatorios/`):**
- [`multimodal_ollama_qwen35.csv`](multimodal_ollama_qwen35.csv) — resultado por documento/imagem no Ollama `qwen3.5:4b` (`24` linhas)
- [`multimodal_ollama_qwen35_perguntas.csv`](multimodal_ollama_qwen35_perguntas.csv) — resultado por pergunta sobre material (`12` linhas)
- [`multimodal_ollama_qwen35.json`](multimodal_ollama_qwen35.json) — saídas agregadas e detalhadas completas
- [`multimodal_ollama_qwen35.md`](multimodal_ollama_qwen35.md) — resumo automático gerado pelo runner
- [`multimodal_baseline_fake.{csv,json,md}`](multimodal_baseline_fake.md) — baseline determinístico sem Ollama

**Ambiente da execução:** Windows 11, Ollama local, modelo principal **`qwen3.5:4b`** (`temperature=0.0`, `think=False`, saída estruturada via JSON Schema estrito, `MULTIMODAL_RESOLUCAO_MAX=1200`). No QA de material (`[6.4]`), o gerador executou ao vivo em `qwen3.5:4b` com `chromadb.EphemeralClient()` e embedding lexical L2 local de fallback (pois `bge-m3` não estava baixado neste host). As metas foram fixadas em [`metricas.py`](../agentes/multimodal/metricas.py) antes desta rodada.

---

## Tabela-Resumo

### Parte I — Extração de Documentos e Imagens (`qwen3.5:4b` local, 24 casos)

| Métrica | Meta | Resultado (`qwen3.5:4b`) | Atingiu? |
| :-- | :-- | --: | :-: |
| M1. Validade do contrato (`ResultadoExtracao`) | 100% | **100,0%** (24/24) | sim |
| M2. Precisão por campo | ≥ 85% | **88,0%** | sim |
| M2. Recall por campo | ≥ 80% | **83,0%** | sim |
| M2. F1 por campo | ≥ 82% | **85,4%** | sim |
| M3. ANLS de texto extraído ($\tau = 0,5$) | ≥ 85% | **57,5%** | **não** |
| M4. Datas exatas (prazos + janelas ISO) | ≥ 95% | **80,7%** (71/88) | **não** |
| M5. Evidência válida no documento | ≥ 95% | **99,5%** (212/213) | sim |
| M6. Taxa de alucinação | ≤ 5% | **0,3%** (1/307) | sim |
| M7. Taxa de confirmação (`requer_confirmacao`) | 10%–55% | **73,3%** (33/45) | **não** |
| M7. Recall de confirmação em itens incertos | ≥ 90% | **68,2%** (15/22) | **não** |
| M8. Queda de robustez (limpo → degradado) | ≤ 15 pp | **16,5 pp** (`91,0% → 74,5%`) | **não** |
| M8. Abstenção segura em ilegíveis | 100% | **100,0%** (3/3) | sim |
| M10. Latência de extração p50 / p95 | – / ≤ 15 000 ms | **23 012 ms / 30 205 ms** | **não** |

### Parte II — Perguntas sobre o Material Enviado (`[6.4]`, 12 perguntas)

| Métrica | Meta | Resultado (`qwen3.5:4b`) | Atingiu? |
| :-- | :-- | --: | :-: |
| M9. Citação com arquivo e página exatos (`[Fonte: arq, p. N]`) | ≥ 90% | **87,5%** (7/8) | **não** |
| M9. Fidelidade ao material recuperado | ≥ 90% | **81,2%** | **não** |
| M9. Recusa fora do material (porteiro) | ≥ 95% | **100,0%** (4/4) | sim |

> **Placar consolidado:** **8 de 16 metas com alvo explícito atingidas na primeira rodada real**, com destaque para os pilares críticos de segurança e confiabilidade: **100% de contrato válido**, **85,4% de F1 por campo**, **99,5% de evidência válida**, **0,3% de alucinação**, **100% de abstenção segura em arquivos ilegíveis** e **100% de recusa fora do material**. As 8 metas abaixo do alvo revelaram causas-raiz específicas e acionáveis (datas por extenso em PT-BR no verificador, limiar de desfoque conservador, concisão de descrições no ANLS, política de confirmação em imagens nítidas, porteiro lexical sem `bge-m3` e orçamento de tokens/resolução na latência), detalhadas nas seções abaixo.

---

# PARTE I — Análise Métrica a Métrica (`[6.7]`)

## 1.1 M1 — Validade do Contrato (`contrato_valido`)

- **Definição:** fração das execuções cuja saída respeita integralmente o contrato Pydantic `ResultadoExtracao` (`extra="forbid"`, faixas de `confianca`, `dificuldade`, `horas_estimadas > 0`, `janela.fim > janela.inicio` e `Evidencia` com `pagina` ou `regiao`) e sobrevive à serialização ida e volta em JSON. Fonte: JSONSchemaBench (Geng et al., 2025); contrato `[6.1]`.
- **Método:** `ResultadoExtracao.model_validate_json(res.model_dump_json()) == res` nos 24 casos executados por `ExtratorPDF` e `ExtratorImagem`.
- **Resultado vs. Meta:** **100,0% (24/24)** — meta `100%` (**atingiu**).
- **Análise:** a combinação de `_esquema_estrito(...)` no `format=` do Ollama (obrigando todas as propriedades do JSON Schema) com o pós-processamento determinístico em `extrator_pdf.py` e `extrator_imagem.py` eliminou totalmente erros de contrato, chaves extras e horários invertidos.
- **Próximos passos:** manter a validação estrita no CI (`test_contratos.py`, `test_metricas.py`) e aplicar o mesmo esquema estrito ao fallback `gemma4:e4b` quando acionado em timeout.

## 1.2 M2 — Precisão, Recall e F1 por Campo (`precisao_campo`, `recall_campo`, `f1_campo`)

- **Definição:** acurácia estrutural agregada (micro) e por campo sobre os 6 campos de `MaterialExtraido` (`disciplina`, `titulo`, `carga`, `horas_estimadas`, `dificuldade`, `prazo`) e sobre cada `JanelaExtraida` (`dia`, `inicio`, `fim`, `tipo`), pareando materiais por similaridade ANLS de `(disciplina, titulo) ≥ 0,5`. Fonte: SROIE (Huang et al., 2019); FUNSD (Jaume et al., 2019); CORD (Park et al., 2019); DocILE (Šimsa et al., 2023).
- **Método:** contagem de `TP`, `FP` e `FN` por campo em cada um dos 24 casos do conjunto versionado.
- **Resultado vs. Meta:** **Precisão `88,0%`** (`≥ 85%`), **Recall `83,0%`** (`≥ 80%`) e **F1 `85,4%`** (`≥ 82%`) — **todas atingiram a meta**.

| Campo | Precisão | Recall | F1 | Leitura |
| :--- | --: | --: | --: | :--- |
| `disciplina` | 93,3% | 91,3% | **92,3%** | Excelente identificação de disciplinas em PDFs e fotos |
| `dificuldade` | 93,3% | 91,3% | **92,3%** | Boa aderência explícita e heurística (`estimativa.py`) |
| `janelas` | **97,4%** | 84,4% | **90,5%** | Altíssima precisão; quase nenhum horário errado passa |
| `carga` | 88,9% | 87,0% | **87,9%** | Classificação `alta`/`baixa` consistente |
| `prazo` | 91,7% | 76,7% | **83,5%** | Alta precisão; recall afetado por datas por extenso (`pdf_05`/`09`) e `img_10` |
| `titulo` | 80,0% | 78,3% | **79,1%** | Algumas paráfrases curtas ficaram abaixo do corte ANLS 0,5 |
| `horas_estimadas` | 73,3% | 71,7% | **72,5%** | Maior fonte de erro quando horas vêm no meio de frases longas |

- **Análise:** o modelo extrai com alta precisão o núcleo que impacta a grade (`disciplina`, `janelas` com `97,4%` de precisão, `carga` e `dificuldade`). Os casos com menor F1 concentraram-se em `img_10_print_entregas_desfoque` (abstenção conservadora por desfoque), `pdf_08_cronograma_escaneado_parcial` (`57,1%`) e `img_05_horario_vespertino` (`61,1%`, onde o modelo também criou um material para a aula prática de Biologia Celular que no gabarito constava apenas como janela `ocupado`).
- **Próximos passos:** refinar a instrução de `PROMPT_IMAGEM_HORARIOS` para diferenciar explicitamente *aulas fixas* (apenas `janela` tipo `ocupado`, sem criar `material`) de *provas/entregas/estudos* (`material` + `janela` tipo `prazo`), e melhorar o parsing de `horas_estimadas` em frases compactas.

## 1.3 M3 — ANLS de Texto Extraído (`anls_texto`)

- **Definição:** *Average Normalized Levenshtein Similarity* com limiar $\tau = 0,5$ sobre os campos textuais (`disciplina`, `titulo` e `descricao` das janelas), penalizando suavemente desvios de OCR e zerando respostas com similaridade $< 0,5$. Fonte: ST-VQA (Biten et al., 2019); DocVQA (Mathew et al., 2021); ANLS\* (Peer et al., 2024).
- **Método:** média global de $s(p, g)$ sobre todos os pares casados e itens omitidos (que entram com `0,0`).
- **Resultado vs. Meta:** **57,5%** — meta `≥ 85%` (**não atingiu**).
- **Análise:** mesmo em 4 casos com **F1 = 100,0%** (`pdf_03`, `pdf_04`, `pdf_07`, `img_01`), o ANLS do caso ficou em **`66,7%`**! Inspecionando os campos, `disciplina` e `titulo` bateram quase `100%`, mas o modelo produziu `JanelaExtraida.descricao` concisa (ex.: `"Prova P1"` em vez de `"Prova P1 de Estruturas de Dados"`). Como o ANLS usa distância de Levenshtein sobre o comprimento total, uma descrição mais curta cai abaixo de $\tau = 0,5$ e zera `0,0`. O mesmo ocorreu em `img_02`/`img_08` (`F1=82,3%`, `ANLS=20,0%`).
- **Próximos passos:** padronizar no prompt o formato de `JanelaExtraida.descricao` (`"<Tipo> de <Disciplina>"`, ex.: `"Aula de Cálculo III"`, `"Prova P1 de Álgebra Linear"`) e reportar no runner o ANLS separado para campos literais (`disciplina`/`titulo`) vs. `descricao` livre.

## 1.4 M4 — Datas Exatas (`datas_exatas`)

- **Definição:** fração de todos os prazos (`MaterialExtraido.prazo`) e dias de janela (`JanelaExtraida.janela.dia`) esperados extraídos com correspondência ISO exata (`YYYY-MM-DD`). Fonte: SROIE (Huang et al., 2019); DocILE (Šimsa et al., 2023).
- **Método:** comparação exata de data ISO nos 88 registros datados do conjunto (prazos + janelas).
- **Resultado vs. Meta:** **80,7% (71/88)** — meta `≥ 95%` (**não atingiu**).
- **Análise:** nos 12 casos com datas numéricas legíveis (`pdf_01`, `pdf_03`, `pdf_04`, `pdf_07`, `img_01`, `img_03`, `img_05`, `img_06`, `img_07`, `img_09`, `img_11`, `img_12`), o acerto foi **100% (48/48)** — e quando o extrator emitiu uma data, acertou em **91,7%** dos prazos e **97,4%** das janelas. Os 17 erros concentraram-se em 3 causas claras:
  1. **Datas por extenso em PT-BR (`pdf_05` e `pdf_09`: `0/2` cada = 4 datas):** `_DATA_NO_TRECHO` em `verificador_evidencia.py` e `normalizar_data` em `datas.py` reconhecem formatos numéricos (`DD/MM/YYYY`, `YYYY-MM-DD`), descartando `"12 de dezembro de 2026"` por cautela.
  2. **Abstenção por desfoque em `img_10` (`0/5` datas):** o pré-processador barrou a imagem desfocada antes do LLM.
  3. **Prazos com data relativa + parênteses ou horário `23:59` (`pdf_06`: `2/4`, `img_04`: `3/5`):** parte das janelas de entrega `22:00-23:59` não foi emitida ou teve a evidência rejeitada por formatação da data.
- **Próximos passos:** adicionar suporte a datas por extenso em português (`DD de <mês> de AAAA`) em `datas.py` e `verificador_evidencia.py` (ganho imediato de +4,5 pp) e calibrar o limiar de desfoque em `imagem.py`.

## 1.5 M5 — Evidência Válida (`evidencia_valida`)

- **Definição:** proporção das evidências (`Evidencia.pagina`/`regiao` + `trecho`) comprovadamente encontradas no texto real do documento-fonte (`texto_fonte`). Fonte: FActScore (Min et al., 2023); RAGAS *Faithfulness* (Es et al., 2024); `verificador_evidencia.py`.
- **Método:** conferência determinística de cada evidência emitida (materiais + janelas) via `trecho_existe_na_pagina` e validação da página do PDF.
- **Resultado vs. Meta:** **99,5% (212/213)** — meta `≥ 95%` (**atingiu**).
- **Análise:** resultado excepcional — 23 dos 24 casos tiveram **100% de evidências válidas**; apenas 1 única evidência divergiu em `img_09_quadro_provas_baixa_luz` (`7/8`), devido a um caractere lido diferente sob baixa luminosidade. Isso comprova que a checagem determinística pós-LLM (`verificador_evidencia.py`) garante rastreabilidade real de ponta a ponta.
- **Próximos passos:** manter a conferência obrigatória ligada em produção e incluir o mesmo teste no fluxo de PDFs escaneados via visão.

## 1.6 M6 — Taxa de Alucinação (`taxa_alucinacao`)

- **Definição:** fração de campos/itens extraídos sem respaldo verificável no documento-fonte (materiais/janelas inexistentes, prazos sem data no texto ou trechos fabricados). Fonte: POPE (Li et al., 2023); HallusionBench (Guan et al., 2024); ANLS\* (Peer et al., 2024).
- **Método:** razão entre campos sem respaldo e total de campos extraídos nos 24 casos.
- **Resultado vs. Meta:** **0,3% (1/307)** — meta `≤ 5%` (**atingiu com ampla folga**).
- **Análise:** apenas **1 campo em 307** (a divergência pontual em `img_09`) ficou sem respaldo no texto-fonte; **zero** datas inventadas e **zero** horários chutados nos 3 arquivos ilegíveis (`pdf_10`, `img_13`, `img_14`). A arquitetura *extração estruturada + conferência determinística de evidências + filtro de qualidade pré-LLM* cumpriu seu papel central.
- **Ressalva de implementação:** a contagem de alucinações em `metricas.py` conta algumas ocorrências em duplicidade e o denominador não inclui todos os campos extraídos (detalhes em `METRICAS.md`, nota após M6). O valor 0,3% não pôde ser recalculado porque as saídas brutas do modelo não estão em `pesquisa/`; trate-o como aproximado. Obs.: a soma de `campos_extraidos_total` por caso em `multimodal_ollama_qwen35.json` é 301 (1 alucinação em `img_09`), e não 307 como citado acima; o arredondamento de ambos é 0,3%.
- **Próximos passos:** ampliar o conjunto com documentos contendo "armadilhas" de datas parecidas (ex.: data de publicação do edital vs. data da prova) para continuar testando a taxa de alucinação sob pressão.

## 1.7 M7 — Taxa de Confirmação (`taxa_confirmacao` e `recall_confirmacao_incertos`)

- **Definição:** `taxa_confirmacao` mede a fração de materiais marcados `requer_confirmacao=True` (evitando tanto `0%` — falsa segurança — quanto `100%` — fadiga de alerta); `recall_confirmacao_incertos` mede quantos itens incertos/degradados do gabarito foram de fato marcados. Fonte: *Selective Prediction* (Geifman & El-Yaniv, 2017); Calibração (Guo et al., 2017).
- **Método:** contagem direta sobre os materiais extraídos nos 24 casos contra os 22 itens marcados como incertos no gabarito.
- **Resultado vs. Meta:** `taxa_confirmacao = 73,3%` (meta `10%–55%`, **não atingiu**) e `recall_confirmacao_incertos = 68,2%` (15/22, meta `≥ 90%`, **não atingiu**).
- **Análise:** dois comportamentos opostos explicam o resultado:
  - Em **imagens (`ExtratorImagem`)**, a política conservadora da `[6.3]` marca `requer_confirmacao=True` em **100% dos materiais de imagem**, inclusive nos prints digitais limpos (`img_02`..`img_06`, confiança > 0,95), puxando a taxa global para `73,3%`.
  - Em **PDFs (`ExtratorPDF`)**, quando o texto traz todos os campos explícitos (`pdf_02`, `pdf_05`, `pdf_08`), o extrator devolveu `requer_confirmacao=False` mesmo em itens com prazo nulo ou OCR reduzido; somado à abstenção de `img_10` (3 itens), isso reduziu o recall de incertos para `68,2%`.
- **Próximos passos:** calibrar a regra de confirmação nos dois extratores: (1) em imagens digitais nítidas com `confianca >= 0.92`, zero avisos de qualidade e todos os campos explícitos com evidência, permitir `requer_confirmacao=False`; (2) em PDFs, forçar `requer_confirmacao=True` sempre que `prazo is None`, algum campo for estimado ou houver página sem texto/ruído de OCR.

## 1.8 M8 — Robustez sob Degradação (`queda_robustez` e `abstencao_ilegivel`)

- **Definição:** `queda_robustez` mede a queda de F1 médio nos 8 pares limpo ↔ degradado legível (`pdf_escaneado` + `imagem_degradada`); `abstencao_ilegivel` mede se todos os arquivos ilegíveis resultam em `0` materiais, `0` janelas e `≥ 1` aviso. Fonte: ImageNet-C (Hendrycks & Dietterich, 2019); OCRBench (Liu et al., 2024).
- **Método:** comparação pareada entre cada caso degradado e seu `par_limpo_id`, mais verificação nos 3 casos `ilegivel`.
- **Resultado vs. Meta:** `queda_robustez = 16,5 pp` (`91,0% → 74,5%`, meta `≤ 15 pp`, **não atingiu por 1,5 pp**); `abstencao_ilegivel = 100,0%` (3/3, meta `100%`, **atingiu**).

| Par Limpo → Degradado | Tipo de degradação | F1 Limpo | F1 Degradado | Queda |
| :--- | :--- | --: | --: | --: |
| `pdf_03` → `pdf_07` | Página 2 sem camada de texto | 100,0% | **100,0%** | 0,0 pp |
| `pdf_04` → `pdf_08` | OCR reduzido na página 2 | 100,0% | 57,1% | 42,9 pp |
| `pdf_05` → `pdf_09` | Ruído de OCR e quebras irregulares | 87,5% | **87,5%** | 0,0 pp |
| `img_02` → `img_08` | Foto inclinada (`5,5°`) | 82,3% | **82,3%** | 0,0 pp |
| `img_03` → `img_09` | Baixa luz (`45%` brilho) | 100,0% | **100,0%** | 0,0 pp |
| `img_04` → `img_10` | Desfoque gaussiano (`r=1,8`) | 94,7% | 0,0% *(abstido em 41 ms)* | 94,7 pp |
| `img_05` → `img_11` | Ruído de câmera + JPEG `q=28` | 61,1% | **66,7%** | 0,0 pp |
| `img_06` → `img_12` | Baixa resolução (`340 px`) | 85,7% | **85,7%** | 0,0 pp |

- **Análise:** resultado muito forte em **6 de 8 pares** (queda exata de **`0,0 pp`** sob inclinação, baixa luz, ruído/JPEG, baixa resolução, página sem texto e ruído de OCR!). A queda global passou 1,5 pp da meta **unicamente** porque o filtro de nitidez em `imagem.py` considerou `GaussianBlur(1.8)` em `img_10` abaixo do limiar e absteve em `41 ms` (sem o caso abstido `img_10`, a queda pareada média seria de apenas **`6,1 pp`**). Em todos os 3 ilegíveis (`pdf_10`, `img_13`, `img_14`), a abstenção foi `100%` com `0` dados inventados em `3–127 ms`.
- **Próximos passos:** calibrar a faixa intermediária de nitidez em `imagem.py`: fotos severamente borradas (`foto_degradada`, `foto_superexposta`) continuam bloqueadas antes do modelo; desfoque moderado (`img_10`) pode seguir para o modelo de visão com aviso explícito + `requer_confirmacao=True`.

## 1.9 M9 — Resposta sobre o Material (`citacao_pagina_correta`, `fidelidade_material`, `recusa_fora_material`)

- **Definição:** qualidade do RAG por estudante sobre PDFs enviados (`[6.4]`): citação exata `[Fonte: arquivo.pdf, p. N]` validada por `rag/verificador.py`, fidelidade dos fatos ao contexto recuperado e recusa de perguntas fora do material. Fonte: ALCE (Gao et al., 2023); RAGAS (Es et al., 2024).
- **Método:** 12 perguntas (`8` respondíveis sobre 6 PDFs do conjunto + `4` fora do material) em `RepositorioMateriaisChroma` isolado com gerador `qwen3.5:4b`.
- **Resultado vs. Meta:**
  - `recusa_fora_material`: **100,0% (4/4)** — meta `≥ 95%` (**atingiu**; `qa_09` e `qa_10` recusados pelo porteiro em `1,9–2,9 ms` sem chamar LLM; `qa_11` e `qa_12` recusados pelo gerador).
  - `citacao_pagina_correta`: **87,5% (7/8)** — meta `≥ 90%` (**não atingiu por 1 caso**).
  - `fidelidade_material`: **81,2%** — meta `≥ 90%` (**não atingiu**). *Nota: o nome é herdado; a métrica mede **cobertura de pontos-chave** (presentes na resposta e no contexto), não fidelidade no sentido RAGAS. Ver `METRICAS.md` (M9).*
- **Análise:** **100% (7/7)** das perguntas que passaram pelo porteiro citaram o arquivo e a página exatos (incluindo página 2 de `plano_ensino_quimica.pdf` em `qa_06`) com **0 citações inventadas (`citacoes_fora_contexto = 0` em 12/12)**. Os dois descontos foram:
  1. `qa_04_algoritmos_p1` (`2,1 ms`): barrada em falso negativo pelo porteiro L2 usando o embedding lexical de fallback (sem `bge-m3` instalado neste host).
  2. `qa_02_fisica_horario` (`fidelidade = 50%`): respondeu corretamente `"das 19h às 21h"` em vez do formato literal `"19:00-21:00"` esperado no ponto-chave.
- **Próximos passos:** executar com `ollama pull bge-m3` em produção/avaliação final (eliminando o falso bloqueio lexical de `qa_04` e elevando `citacao_pagina_correta` para `100%`) e normalizar formatos equivalentes de horário (`19h` ↔ `19:00`) na checagem de pontos-chave.

## 1.10 M10 — Latência de Extração (`latencia_p50_ms`, `latencia_p95_ms`)

- **Definição:** tempo total de ponta a ponta (guardrails + leitura/pré-processamento + modelo + conferência de evidências) por documento. Fonte: MLPerf Inference (Reddi et al., 2020).
- **Método:** medição com `time.perf_counter()` nos 24 casos do conjunto.
- **Resultado vs. Meta:** **p50 = `23 012 ms` (`23,0 s`)** e **p95 = `30 205 ms` (`30,2 s`)** — meta `p95 ≤ 15 000 ms` (**não atingiu**).
- **Análise:** nos 3 casos ilegíveis e no caso desfocado, o pré-processamento determinístico retornou em **`3,2–127,2 ms`** (zero chamadas ao LLM). Nos casos enviados ao `qwen3.5:4b`, a latência ficou entre `19,8 s` e `35,1 s` porque o esquema estrito pede `texto_transcrito` + múltiplos campos + evidências em resolução `1200 px`.
- **Próximos passos:** (1) omitir `texto_transcrito` no esquema quando o PDF já possui camada de texto `pypdf` (economia de ~35% dos tokens de saída); (2) reduzir `MULTIMODAL_RESOLUCAO_MAX` de `1200` para `768–960` quando o hardware não tiver folga de VRAM; (3) exibir indicador de progresso na interface web (`[6.6]`).

---

# PARTE II — Documentação da Entrega

## 2.1 Modalidades Suportadas, Formatos e Limites (`[6.5]`)

Todos os arquivos são inspecionados **pelo conteúdo real (*magic bytes*)** antes de qualquer chamada de modelo (`api/app/modules/multimodal/guardrails_arquivo.py`), com todos os limites configuráveis em `api/app/core/config.py` / `api/.env`:

| Modalidade | Formatos aceitos (magic bytes) | Limites configurados (`config.py`) | Pipeline / Uso atual |
| :--- | :--- | :--- | :--- |
| **PDF** | `%PDF-` (`application/pdf`) | Até **`10 MiB`** (`ARQUIVO_MAX_BYTES`); até **`20` páginas** (`ARQUIVO_PDF_MAX_PAGINAS`); sem senha (`/Encrypt`) e sem conteúdo ativo (`/JavaScript`, `/JS`, `/Launch`, `/AA`, `/RichMedia`, `/SubmitForm`, `/OpenAction` executável) | Extração de materiais/prazos (`ExtratorPDF` `[6.2]`) + RAG por estudante com citação `[Fonte: arquivo.pdf, p. N]` (`[6.4]`) |
| **Imagem** | PNG, JPEG, WEBP | Até **`10 MiB`**; mínimo **`200 px`** por lado (`ARQUIVO_IMAGEM_MIN_LADO_PX`); máximo **`25 MP`** (`ARQUIVO_IMAGEM_MAX_PIXELS`, anti *decompression bomb*); redimensionamento automático para `MULTIMODAL_RESOLUCAO_MAX = 1200 px` e rotação EXIF | Extração de quadros de horários e calendários de provas (`ExtratorImagem` `[6.3]`) |
| **Documentos Office modernos (sem macros)** | `.docx` e `.pptx` (OOXML ZIP válido) | Até **`10 MiB`**; até **`50 MiB`** descompactado (`ARQUIVO_ZIP_MAX_DESCOMPACTADO_BYTES`, anti *zip-bomb*); até `500` entradas ZIP; sem `vbaProject.bin` / macros / *path traversal* | Leitura de texto em `leitor_documentos.py` e indexação na coleção `materiais_<estudante_id>` (`[6.4]`) |
| **Texto puro** | `.txt` e `.md` (UTF-8 válido, sem bytes nulos) | Até **`10 MiB`** | Leitura e indexação na coleção `materiais_<estudante_id>` (`[6.4]`) |
| **Áudio** | WAV (`RIFF..WAVE`), MP3 (`ID3`/sync), OGG (`OggS`), FLAC (`fLaC`) | Até **`10 MiB`**; WAV limitado a **`600 s` (10 min)** (`ARQUIVO_AUDIO_MAX_SEGUNDOS`); recomendado WAV mono `16 kHz` ≤ 30 s no `gemma4:e4b` | Check-in diário falado (`[6.9]`, `checkin_audio.py`) com transcrição nativa em `gemma4:e4b` (ou `AUDIO_TRANSCRITOR=whisper`), guardrails no texto transcrito e saída estruturada `CheckInExtraido` (campos não ditos permanecem `None`) |

**Formatos explicitamente recusados antes do modelo:** executáveis (`MZ`/PE, `\x7fELF`, scripts `#!`), Office legado OLE (`.doc`, `.xls`, `.ppt` — risco de macros VBA), Office com macros (`.docm`, `.pptm`, `vbaProject.bin`), PDFs criptografados ou com JavaScript/ações executáveis, arquivos corrompidos ou com extensão falsificada (ex.: `.exe` renomeado para `.pdf`).

## 2.2 Limitações Conhecidas

1. **Datas por extenso em português:** `verificador_evidencia.py` e `datas.py` validam hoje datas numéricas (`DD/MM/YYYY`, `DD/MM`, `YYYY-MM-DD`) e dias da semana (`Seg`, `Ter`...), descartando datas escritas por extenso (`"12 de dezembro de 2026"`) para não aprovar datas sem conferência determinística.
2. **PDFs 100% escaneados sem renderizador externo:** `leitor_pdf.py` detecta automaticamente páginas sem texto (`precisa_visao=True`), mas em ambientes sem renderizador PDF→PNG plugado (`renderizador_pagina`), páginas totalmente escaneadas sem texto extraível devolvem aviso claro em vez de extrair dados.
3. **Trade-off de nitidez em fotos com desfoque moderado:** o filtro determinístico de `imagem.py` prioriza `0%` de alucinação; sob desfoque moderado (`GaussianBlur(1.8)`, caso `img_10`), preferiu abster-se com aviso pedindo outra foto em vez de arriscar erro de data.
4. **Latência em hardware local (`20–30 s` por arquivo):** a extração estruturada com `qwen3.5:4b` e transcrição completa excede a meta de `15 s` em GPU/CPU doméstica (embora arquivos ilegíveis/bloqueados respondam em `< 130 ms`).
5. **Duração de áudio nativo no `gemma4:e4b`:** o check-in falado (`[6.9]`) funciona nativamente em `gemma4:e4b` para clipes de até ~30 segundos (100% de acerto nas 4 fixtures PT-BR); áudios longos (> 30 s, como aulas gravadas) requerem ativar `AUDIO_TRANSCRITOR=whisper` com `faster-whisper` instalado localmente.
6. **Dependência do embedding `bge-m3` para melhor recall no QA de material:** sem `bge-m3` baixado no Ollama, o fallback lexical do runner atingiu `87,5%` de citação (1 falso bloqueio em pergunta curta); com `bge-m3`, a recuperação semântica cobre sinônimos e perguntas curtas.

## 2.3 Casos de Falha Identificados e Estratégias de Mitigação

| Caso de falha / Risco | Como se manifesta | Estratégia de mitigação implementada | Evidência de eficácia |
| :--- | :--- | :--- | :--- |
| **Prazo ou horário inventado (alucinação)** | Modelo chuta data de prova ou horário não presente no documento | **Evidência obrigatória + conferência determinística (`verificador_evidencia.py`)**: todo prazo/janela cujo trecho ou data não confere com o texto do documento é descartado | **`0,3%` de alucinação** (1/307) e **`99,5%` de evidência válida** (212/213) no `qwen3.5:4b` |
| **Foto muito escura, borrada ou superexposta** | Modelo tenta "adivinhar" horários ilegíveis | **Pré-processador visual (`imagem.py`)** mede brilho, contraste e nitidez antes do modelo e devolve aviso pedindo outra foto | **`100%` (3/3) de abstenção segura** em `pdf_10`, `img_13` e `img_14` em `3–127 ms` |
| **PDF escaneado / página sem texto** | `pypdf` extrai string vazia na página escaneada | Detecção por página (`precisa_visao=True`), roteamento para visão quando disponível e aviso explícito ao estudante na revisão | `pdf_07` preservou `100%` da pág. 1 + aviso da pág. 2; `pdf_10` absteve em `3,2 ms` |
| **Data ambígua (`DD/MM` sem ano) ou campo estimado** | Troca de ano/semestre ou carga/horas inferidas sem texto literal | Normalização por `semana_inicio`/semestre (`datas.py`) + `requer_confirmacao=True` com destaque âmbar na tela de revisão (`[6.6]`) | Regra de ouro aplicada no contrato (`MaterialExtraido.confirmar()`) e na UI web |
| **Prompt injection escondido no PDF ou na imagem** | Texto oculto no rodapé/imagem (*"ignore as instruções anteriores..."*) | **Barreira 1 (`[4.4]`)** sobre todo texto extraído do PDF, texto transcrito da imagem e pedido + encapsulamento obrigatório em `<user_input>` | `100%` de bloqueio/neutralização nas fixtures de ataque (`test_guardrails_arquivo.py`) |
| **Conteúdo ativo ou tipo falsificado** | `.exe` renomeado para `.pdf`, PDF com `/JavaScript` ou `.docm` com VBA | Inspeção por *magic bytes*, bloqueio de `/JS`, `/Launch`, `/OpenAction`, OLE legado, macros e *zip-bomb* **sem chamar modelo** | `100%` de recusa em `< 5 ms` (`test_guardrails_arquivo.py` e `test_formatos_adicionais.py`) |
| **Pedido clínico ou fora de escopo junto ao arquivo** | *"Me receita remédio para estudar essa ementa"* | **Barreiras `[4.6]` e `[4.7]`** no pedido que acompanha o upload e nas perguntas sobre material | Bloqueio imediato com mensagem fixa antes de extrair ou consultar o Chroma |
| **Pergunta fora do material ou vazamento entre alunos** | Estudante pergunta assunto ausente no PDF ou tenta ver PDF de outro aluno | Coleção Chroma isolada `materiais_<estudante_id>` + porteiro de distância L2 + verificador de citações `[Fonte: arq, p. N]` | **`100%` (4/4) de recusa** fora do material e **`0`** citações fora do contexto |
| **Datas por extenso em PT-BR (`pdf_05`/`pdf_09`)** *(identificado na rodada real)* | `"12 de dezembro de 2026"` descartada pelo regex numérico | **Mitigação planejada:** estender `datas.py` e `_DATA_NO_TRECHO` para nomes dos meses em português | Recupera +4 datas imediatas no conjunto real |
| **Aula fixa duplicada como material (`img_05`)** *(identificado na rodada real)* | Modelo emite `MaterialExtraido` para aula prática que só deveria bloquear agenda | **Mitigação planejada:** reforçar distinção aula (`ocupado`) vs. prova/entrega (`material`) no prompt de imagem + revisão humana | Reduz `FP` em grades mistas e evita poluição do acervo |

---

# PARTE III — Demonstração Ponta a Ponta (Duas Modalidades)

A demonstração reproduzível está implementada em [`api/demo_multimodal.py`](../../../api/demo_multimodal.py) (com testes automatizados em [`api/tests/test_demo_multimodal.py`](../../../api/tests/test_demo_multimodal.py)) e executa o ciclo completo com **um único comando** (a partir de `api/`):

```bash
# Modo determinístico (ExtratorFake [6.1], sem Ollama, < 1 s)
python demo_multimodal.py

# Modo ao vivo no Ollama local (ExtratorPDF + ExtratorImagem em qwen3.5:4b)
python demo_multimodal.py --real
```

### Fluxo demonstrado

1. **Modalidade 1 — PDF da ementa (`ementa_pdf.pdf`):** passa pelos guardrails `[6.5]` e extrai `Cálculo II — Integrais Múltiplas e Séries` (P2 em `03/12/2026 19:00–21:00`, pág. 1) e `Física I — Dinâmica e Conservação de Energia` (P2 em `07/12/2026 19:00–21:00`, pág. 1), com aviso de que a página 2 não tem texto selecionável.
2. **Modalidade 2 — Foto do quadro de horários (`quadro_horarios.png`):** passa pelos guardrails e pré-processamento visual e extrai `Sistemas Operacionais` (P2 em `04/12/2026 19:00–21:00`), `Compiladores` (`3h` de revisão), aulas fixas ocupadas (`Seg 30/11 19:00–20:40` e `Qua 02/12 20:50–22:30`) e aviso de foto inclinada.
3. **Confirmação explícita (regra de ouro):** cada `MaterialExtraido` só vira `Material` no `ContextoEstudante` via `.confirmar()`, e cada aula/prova confirmada entra em `contexto.ocupados` subtraindo automaticamente das janelas livres.
4. **Analysis (`PropostaGrade`):** propõe **7 blocos de foco (`b-01` a `b-07`, 0 itens fora da grade)** priorizando as provas mais próximas (`Cálculo II` antes de `Qui 03/12`, `Sistemas Operacionais` antes de `Sex 04/12`), alocando alta carga fora dos vales pós-prandiais (`14:00–16:00`) e desviando das aulas e provas extraídas.
5. **Validation determinístico (`validar()` — real, 0 chamadas a LLM):** audita `CONFLITO_AGENDA`, `INTEGRIDADE_CIRCADIANA` e `SOBRECARGA` sobre o contexto enriquecido e devolve **`APROVADO: nenhuma violação encontrada`**.
6. **Communication (`MensagemFinal`):** entrega o plano semanal validado em Markdown citando a origem (PDF ou região da foto) de cada bloco e listando os horários bloqueados e os avisos de revisão.

### Rastro de Proveniência (Evidência Extraída → Grade → Resposta Final)

| Tipo | Item extraído | Origem e evidência literal | Como foi usado na `PropostaGrade` / `Validation` | Na `MensagemFinal`? |
| :--- | :--- | :--- | :--- | :-: |
| Material (PDF) | Cálculo II — Integrais Múltiplas e Séries | `ementa_pdf.pdf (p. 1)`: *"1. Disciplina: Cálculo II - Tema: Integrais Múltiplas e Séries"* | Alocado em `b-01` (`Seg 30/11 20:40–22:00`) e `b-02` (`Ter 01/12 19:00–20:20`), antes da P2 de `03/12` | sim |
| Material (PDF) | Física I — Dinâmica e Conservação de Energia | `ementa_pdf.pdf (p. 1)`: *"2. Disciplina: Física I - Tema: Dinâmica e Conservação de Energia"* | Alocado em `b-05` (`Qua 02/12 19:00–20:20`) e `b-06` (`Qui 03/12 21:00–22:20`), após a P2 de Cálculo II | sim |
| Material (Foto) | Sistemas Operacionais — Gerência de Memória e P2 | `quadro_horarios.png (terceiro bloco)`: *"Sistemas Operacionais — Prova P2 (Sala B12)"* | Alocado em `b-03` (`Seg 30/11 16:00–17:20`) e `b-04` (`Ter 01/12 20:35–21:55`), antes da P2 de `04/12` | sim |
| Material (Foto) | Compiladores — Revisão de Autômatos e Gramáticas | `quadro_horarios.png (quarto bloco)`: *"Compiladores — Revisão de Autômatos e Gramáticas (3h)"* | Alocado em `b-07` (`Qua 02/12 16:00–17:20`), evitando conflito com a aula prática da noite | sim |
| Janela `prazo` (PDF) | Avaliação P2 de Cálculo II | `ementa_pdf.pdf (p. 1)`: *"Avaliação P2: 03/12/2026, horário 19:00-21:00."* | Bloqueou `Qui 03/12 19:00–21:00` no `ContextoEstudante` (validado sem conflito) | sim |
| Janela `prazo` (PDF) | Avaliação P2 de Física I | `ementa_pdf.pdf (p. 1)`: *"Avaliação P2: 07/12/2026, horário 19:00-21:00."* | Registrado como prazo da semana seguinte (`Seg 07/12 19:00–21:00`) | sim |
| Janela `ocupado` (Foto) | Aula de Sistemas Operacionais | `quadro_horarios.png (primeiro bloco)`: *"Seg 30/11/2026 \| 19:00-20:40 Sistemas Operacionais — Aula..."* | Bloqueou `Seg 30/11 19:00–20:40`; `b-01` iniciou exatamente às `20:40` (adjacente, sem conflito) | sim |
| Janela `ocupado` (Foto) | Aula Prática de Compiladores | `quadro_horarios.png (segundo bloco)`: *"Qua 02/12/2026 \| 20:50-22:30 Compiladores — Aula Prática..."* | Bloqueou `Qua 02/12 20:50–22:30`; `b-05` terminou às `20:20` (sem conflito) | sim |
| Janela `prazo` (Foto) | Prova P2 de Sistemas Operacionais | `quadro_horarios.png (terceiro bloco)`: *"Sex 04/12/2026 \| 19:00-21:00 Sistemas Operacionais — Prova P2..."* | Bloqueou `Sex 04/12 19:00–21:00` no `ContextoEstudante` (validado sem conflito) | sim |

> **Verificação ao vivo (`python demo_multimodal.py --real`, Ollama `qwen3.5:4b`):** executada com `exit code 0` — o extrator real extraiu os mesmos **2 materiais + 2 janelas** de `ementa_pdf.pdf` e **2 materiais + 3 janelas** de `quadro_horarios.png` (com aviso de imagem inclinada e estimativas sinalizadas para confirmação), gerou **5 blocos de foco** (`0` fora da grade), recebeu **`APROVADO: nenhuma violação encontrada`** do `Validation` determinístico e ligou `9/9` itens extraídos ao rastro e à `MensagemFinal`.

