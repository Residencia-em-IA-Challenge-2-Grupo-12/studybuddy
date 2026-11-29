# Experimento de Modelos Locais — Extração Multimodal (Visão e Áudio)

Comparação de modelos locais do **Ollama** para extração estruturada de documentos acadêmicos em **PDFs escaneados, PDFs híbridos e imagens** (tabelas, fotos tortas, texto pequeno, grades horárias e prints de comunicados) no **StudyBuddy** — primeira etapa (`[6.0]`) do épico **Entrada Multimodal**, usando a harness `[0.3]` ([`rodar.py`](rodar.py)) com o plugin [`agentes/multimodal.py`](agentes/multimodal.py) sobre as fixtures da `[6.1]`.

---

## 1. Hardware e Ambiente de Execução

A latência só é comparável na mesma máquina. Todas as rodadas abaixo foram executadas localmente, de forma sequencial, descarregando cada modelo da memória (`keep_alive: 0`) após a coleta de RAM/VRAM em `GET /api/ps`:

| Componente | Especificação |
| :--- | :--- |
| **CPU** | Intel64 Family 6 Model 186 Stepping 2 (`GenuineIntel`, 12 threads) |
| **Memória RAM** | 15,7 GB |
| **GPU / VRAM** | NVIDIA GeForce RTX 4050 Laptop GPU — **6,0 GB VRAM** (`6141 MiB`) |
| **Sistema Operacional** | Windows 11 (`10.0.26300`) |
| **Ollama** | `0.40.19` |
| **Python** | `3.14` (`api/.venv`) |
| **Data da execução** | `2026-11-28` |

---

## 2. Metodologia, Contrato `[6.1]` e Fixtures

- **Contrato estruturado (`api/app/modules/multimodal/contratos.py`):** `ExtracaoDocumento` (`extra="forbid"`) contendo `itens: list[ItemExtraido]` (`disciplina`, `tipo` em enum de 8 valores, `prazo` ISO `YYYY-MM-DD`, `horario` em `HH:MM` ou `HH:MM-HH:MM` e `evidencia` textual literal) e `observacoes`.
- **Prompt compartilhado (`api/app/modules/multimodal/prompts.py`):** `PROMPT_EXTRACAO` / `montar_prompt_extracao(texto_pdf)`, reutilizado sem modificação pelo plugin da harness.
- **Fixtures da `[6.1]` (`api/tests/fixtures/multimodal/` + [`fixtures_multimodal.json`](fixtures_multimodal.json)):** **8 documentos** somando **24 itens de gabarito**, gerados de forma reprodutível por [`gerar_fixtures_multimodal.py`](gerar_fixtures_multimodal.py):
  1. `tabela_calendario_provas.png` (*tabela*): tabela oficial de provas e entregas (4 itens).
  2. `foto_torta_quadro.png` (*foto torta*): foto inclinada a 6,2°, com ruído e desfoque leve de quadro branco (3 itens).
  3. `texto_pequeno_edital.png` (*texto pequeno*): edital compacto em fonte de 13 px (3 itens).
  4. `pdf_escaneado_ementa.pdf` / `.png` (*PDF escaneado*): PDF digitalizado sem camada de texto selecionável (confirmado via `pypdf`), com leve inclinação de scanner (-2,1°) e textura de papel (3 itens).
  5. `grade_horaria_semanal.png` (*grade horária*): matriz dias × horários com datas nos cabeçalhos de coluna (3 itens).
  6. `aviso_coordenacao_print.png` (*comunicado/print*): captura de tela com texto corrido e **remarcação de prova** (testa descartar a data antiga `06/12/2026` e extrair apenas a nova `13/12/2026`) (2 itens).
  7. `pdf_hibrido_cronograma.pdf` / `.png` (*PDF híbrido*): PDF com camada de texto selecionável (`pypdf`) + página renderizada em tabela compacta (3 itens).
  8. `pdf_hibrido_protocolo_tcc.pdf` / `.png` (*PDF híbrido*): protocolo oficial de banca de TCC e sessão de leitura com camada de texto + imagem (3 itens).
- **Checagem de modelos mais novos de outras famílias no Ollama (`0.40.19`):** além dos candidatos da lista base (`qwen3.5:4b`, `qwen3.5:9b`, `gemma4:e4b`, `ministral-3:8b`), verificamos a biblioteca oficial do Ollama para modelos multimodais de outras famílias e incluímos o **`granite3.2-vision:2b`** (IBM, especializado em documentos/tabelas, `2,4 GB` em disco). Os candidatos de 12B (`gemma3:12b` e `gemma4:12b`, ~8–9 GB) excedem a VRAM de 6 GB desta RTX 4050 e sofreriam *offload* severo para CPU/swap (efeito já comprovado no salto de latência de `qwen3.5:4b` para `qwen3.5:9b`); por isso priorizamos **5 modelos de 4 famílias distintas** (`Qwen 3.5`, `Gemma 4`, `Ministral 3` e `IBM Granite 3.2 Vision`) que executam de forma comparável neste hardware.

---

## 3. Tabela Comparativa Principal (5 Modelos em 4 Famílias)

Todas as execuções abaixo usam `temperature=0.0`, `reasoning=False`, `format=ExtracaoDocumento.model_json_schema()`, imagem na resolução original e apenas visão (sem texto auxiliar do PDF):

| Modelo (Família / Disco) | JSON Válido | Precisão Campos | Recall Campos | F1 Campos | Datas Exatas | Evidência Válida | Latência Média (c2–c8*) | Latência p95 | Tokens/s | Memória RAM / VRAM |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`qwen3.5:4b`** (Qwen / `3,3 GB`) ⭐ | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **13,38 s** (`9,30 s`) | 41,89 s (`10,92 s`*) | 54,2 | **3,14 GB / 3,14 GB** (100% GPU) |
| **`qwen3.5:9b`** (Qwen / `6,6 GB`) | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | 39,00 s (`37,45 s`) | 49,86 s | 10,0 | 6,26 GB / 3,42 GB (parcial CPU) |
| **`ministral-3:8b`** (Mistral / `6,0 GB`) | **100,0%** | 96,9% | 94,8% | 95,7% | 87,5% | **100,0%** | 36,49 s (`36,32 s`) | 42,60 s | 9,7 | 6,01 GB / 3,46 GB (parcial CPU) |
| **`gemma4:e4b`** (Google / `6,6 GB`) 🪶 | **100,0%** | 92,7% | 92,7% | 92,7% | 83,3% | **100,0%** | **7,20 s** (`6,37 s`) | **13,02 s** | **96,9** | 0,40 GB* (`6,6 GB` disco, PLE) |
| **`granite3.2-vision:2b`** (IBM / `2,4 GB`) ❌ | 50,0% | 22,9% | 20,8% | 21,7% | 0,0% | 45,8% | 53,71 s (`55,54 s`) | 70,16 s | 72,7 | 2,97 GB / 2,97 GB (100% GPU) |

*\*Notas de medição:*
- *`c2–c8` mostra a média de latência em regime estável (casos 2 a 8): como o aquecimento da harness usa uma chamada curta de texto, a primeira imagem de `qwen3.5:4b` incluiu o carregamento inicial do encoder visual (`41,89 s`); nas 7 páginas seguintes, o `qwen3.5:4b` operou consistentemente entre `7,80 s` e `10,92 s` (confirmado também nas variações `com_pdf` e `t0.3`, com média `9,44–9,53 s` e p95 `10,44–10,75 s`).*
- *Em `gemma4:e4b` (arquitetura Effective 4B com Per-Layer Embeddings — PLE), o endpoint `/api/ps` do Ollama `0.40.19` reportou `0,40 GB` de memória ativa residual ao fim da rodada, embora o artefato completo ocupe `6,6 GB` em disco (pesos + embeddings PLE + encoders de visão e áudio).*
- *Dados brutos completos por caso em [`multimodal.csv`](multimodal.csv) e [`resultados/multimodal/`](resultados/multimodal/).*

### Detalhamento do Acerto por Campo (`Precisão / Recall`)

| Modelo | `disciplina` (P / R) | `prazo` (P / R) | `tipo` (P / R) | `horario` (P / R) |
| :--- | :---: | :---: | :---: | :---: |
| **`qwen3.5:4b`** ⭐ | **100,0% / 100,0%** | **100,0% / 100,0%** | **100,0% / 100,0%** | **100,0% / 100,0%** |
| **`qwen3.5:9b`** | **100,0% / 100,0%** | **100,0% / 100,0%** | **100,0% / 100,0%** | **100,0% / 100,0%** |
| **`ministral-3:8b`** | 100,0% / 100,0% | 95,8% / 87,5% | 91,7% / 91,7% | 100,0% / 100,0% |
| **`gemma4:e4b`** 🪶 | 100,0% / 100,0% | 83,3% / 83,3% | 100,0% / 100,0% | 87,5% / 87,5% |
| **`granite3.2-vision:2b`** ❌ | 50,0% / 45,8% | 0,0% / 0,0% | 41,7% / 37,5% | 0,0% / 0,0% |

---

## 4. Estudo de Variações (`resolução`, `temperature`, `format` e `texto do PDF`)

Executado sobre o modelo líder **`qwen3.5:4b`** nas mesmas 8 fixtures para isolar o efeito prático de cada parâmetro operacional:

| Configuração (`rotulo`) | Res. Máx. | `temp` | `format` | Texto PDF + Imagem | JSON Válido | Precisão | Recall | F1 Campos | Datas Exatas | Evidência Válida | Latência Média (p95) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline (`qwen3.5_4b`)** ⭐ | Original (`~1200–1520px`) | `0.0` | Sim | Não | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | 13,38 s (`9,30 s` c2–c8) |
| **Texto PDF + Imagem (`qwen3.5_4b_com_pdf`)** ⭐ | Original | `0.0` | Sim | **Sim** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **9,53 s (`10,75 s`)** |
| **Resolução `768 px` (`qwen3.5_4b_res768`)** | `768 px` | `0.0` | Sim | Não | **100,0%** | 99,0% | 99,0% | 99,0% | **100,0%** | **100,0%** | **8,98 s (`11,33 s`)** |
| **Resolução `512 px` (`qwen3.5_4b_res512`)** | `512 px` | `0.0` | Sim | Não | **100,0%** | 94,8% | 92,7% | 93,7% | **75,0%** | **100,0%** | 8,70 s (`11,10 s`) |
| **Resolução `512 px` + Texto PDF (`qwen3.5_4b_res512_com_pdf`)** | `512 px` | `0.0` | Sim | **Sim** | **100,0%** | **99,0%** | **96,9%** | **97,8%** | **87,5%** | **100,0%** | 8,82 s (`11,16 s`) |
| **`temperature=0.3` (`qwen3.5_4b_t0.3`)** | Original | `0.3` | Sim | Não | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | **100,0%** | 9,44 s (`10,44 s`) |
| **Sem `format` (`qwen3.5_4b_sem_format`)** ❌ | Original | `0.0` | **Não** | Não | **37,5%** | 37,5% | 37,5% | 37,5% | 37,5% | 37,5% | 9,72 s (`11,88 s`) |

### Principais achados das variações

1. **Saída estruturada (`format=JSON Schema`) é obrigatória:** desligar `format` derrubou o JSON válido de **100,0% para 37,5% (3/8)**. Nos 5 casos reprovados, o modelo envolveu a resposta em cercas Markdown (` ```json ... ``` `) ou violou o contrato estrito (`extra="forbid"`), causando falha imediata de validação sem nenhum ganho de latência (`9,72 s`).
2. **Resolução da imagem tem piso crítico em `768 px` (ideal `1200 px`):**
   - Reduzir para **`768 px`** economizou apenas ~0,5 s por página (`8,98 s` vs `9,44 s`) mantendo **100% nas datas exatas** e `99,0%` de F1 (1 único erro de `tipo` em `pdf_hibrido_protocolo_tcc`: classificou `leitura` como `aula`).
   - Reduzir para **`512 px`** causou degradação severa em dígitos pequenos: **datas exatas despencaram de 100% para 75%**, com falha total nas datas de `pdf_hibrido_cronograma` (`06/12`, `11/12`, `17/12` lidos como `2026-06-13` e `2026-05-13`) e perda de datas no cabeçalho da `grade_horaria_semanal` e em `texto_pequeno_edital` (`11/12` virou `15/12`).
3. **Enviar o texto do PDF junto com a imagem da página resgata falhas visuais sem custo de latência:**
   - Na resolução degradada de **`512 px`**, incluir o texto extraído via `pypdf` elevou o desempenho nos dois PDFs híbridos de **`75,0%` F1 / `0%` datas** (`pdf_hibrido_cronograma`) e **`91,7%` F1** (`pdf_hibrido_protocolo_tcc`) para **100,0% em todas as métricas em ambos os documentos** — elevando o F1 geral de `93,7% → 97,8%` e datas exatas de `75,0% → 87,5%` com praticamente a mesma latência (`8,82 s` vs `8,70 s`).
   - **Recomendação de engenharia:** sempre que um PDF possuir camada de texto digital extraível, o pipeline deve enviá-la junto com a imagem renderizada da página (e usar `multimodal_resolucao_max=1200` para garantir legibilidade em PDFs escaneados puros e fotos).
4. **`temperature` (`0.0` vs `0.3`):** nenhum ganho de acurácia com `0.3` (ambas em `100%`); manter **`temperature=0.0`** para determinismo e auditabilidade na extração de datas.

---

## 5. Análise de Erros por Modelo

- **`qwen3.5:4b` e `qwen3.5:9b` (0 erros em 8 documentos / 24 itens):** acertaram 100% das disciplinas, tipos, datas ISO (inclusive a remarcação de prova em `aviso_coordenacao_print`, os cabeçalhos de coluna da `grade_horaria_semanal`, o edital em fonte 13 px e a foto inclinada a 6,2°), horários e evidências literais. A diferença decisiva foi operacional: no hardware de 6 GB VRAM, o `4b` roda **100% na GPU** (`3,14 GB`, `54,2 tok/s`, ~`9,5 s`/página), enquanto o `9b` estoura a VRAM (`6,26 GB` total / `3,42 GB` em GPU, `10,0 tok/s`, `39,0 s`/página).
- **`ministral-3:8b` (4 documentos com erro parcial; `95,7%` F1, `87,5%` datas):**
  - Em `grade_horaria_semanal`, deixou `prazo=null` nas duas aulas cujas datas estavam apenas no cabeçalho da coluna (`Seg (30/11/2026)` e `Qua (02/12/2026)`).
  - Em `pdf_hibrido_cronograma`, trocou `06/12/2026` por `2026-06-06` na tabela compacta.
  - Confundiu levemente o enum `tipo` em `pdf_escaneado_ementa` (`trabalho` → `entrega`) e `pdf_hibrido_protocolo_tcc` (`leitura` → `outro`).
  - Além disso, sofreu *offload* parcial para CPU (`6,01 GB RAM / 3,46 GB VRAM`), elevando a latência para `36,49 s`.
- **`gemma4:e4b` (2 documentos com erro; `92,7%` F1, `83,3%` datas, porém o mais rápido: `7,20 s`):**
  - Em `tabela_calendario_provas`, extraiu corretamente todas as datas e horários no campo `evidencia`, mas omitiu os campos opcionais `prazo` e `horario` do JSON (comportamento contornável tornando-os obrigatórios no schema ou reforçando o prompt).
  - Em `grade_horaria_semanal`, inverteu o formato brasileiro `DD/MM/AAAA` para o americano `MM/DD` em `04/12/2026` → `2026-04-12`.
  - Nos outros 6 documentos (incluindo foto torta, texto pequeno, PDF escaneado e remarcação), atingiu **100% em todos os campos** com latência de `5,8–7,4 s`.
- **`granite3.2-vision:2b` (reprovado — `50%` JSON válido, `21,7%` F1, `0%` datas exatas):** omitiu sistematicamente `prazo` e `horario` mesmo nos 4 casos em que gerou JSON válido, e quebrou o esquema JSON (truncamento/repetição) nos 4 casos mais complexos, com latência média de `53,71 s` — inviável para produção em português.

---

## 6. Consideração sobre Visão e Áudio

Entre todos os modelos locais avaliados no Ollama `0.40.19`:
- **`qwen3.5:4b`** é o vencedor claro para **visão / extração documental** (PDFs escaneados, PDFs híbridos, tabelas, fotos tortas e texto pequeno), entregando 100% de acurácia com apenas `3,14 GB` de VRAM.
- **`gemma4:e4b`** se destaca como **alternativa complementar estratégica**: é o modelo mais rápido do benchmark (`7,20 s` média, `96,9 tok/s`) e o **único candidato testado com suporte nativo a áudio + visão + texto** no mesmo checkpoint (`capabilities: ['completion', 'vision', 'audio', 'tools', 'thinking']`), habilitando o check-in falado (`[6.9]`) sem exigir uma pilha separada de STT.

### 6.1 Experimento de Áudio (`[6.9]`): `gemma4:e4b` nativo no Ollama vs. Whisper local

Avaliamos o pipeline de check-in falado (`api/app/modules/multimodal/checkin_audio.py`) ao vivo no Ollama `0.40.19` com **`gemma4:e4b`** (`/v1/chat/completions` com bloco `input_audio` WAV mono 16 kHz) sobre as **4 fixtures reais de áudio PT-BR** (`api/tests/fixtures/checkin_audio/*.wav`) e **2 áudios de ataque** (`audio_injection.wav` e `audio_medico.wav`), comparando arquiteturalmente com **Whisper local** (`faster-whisper` / `openai-whisper`):

| Opção de Transcrição | Dependências Extras | Limite de Duração Nativo | Acerto nos 4 Check-ins PT-BR (ao vivo) | Campos Inventados | Latência Total (transcrição + JSON `CheckIn`) | Uso de Memória / Infra |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`gemma4:e4b` (áudio nativo no Ollama)** ⭐ | **Nenhuma** (HTTP `/v1/chat/completions`, reutiliza o mesmo Ollama e checkpoint fallback da `[6.0]`) | Até **30 s** por clipe (ideal para check-in diário de 3–15 s) | **100,0% (4/4)** (`energia`, `horas_sono`, `estresse`, `campos_faltantes` e `observacoes` exatos) | **0** | **6,25 s – 9,76 s** (média **7,71 s** em regime estável) | Mesmo checkpoint `gemma4:e4b` já baixado (0 GB extra no disco) |
| **Whisper local (`faster-whisper` `small` / `medium`)** | Pacote Python `faster-whisper` + `ctranslate2` + pesos separados (~`500 MB–1,5 GB`) + etapa extra de LLM para JSON | Áudios longos (até `600 s` / 10 min, ex.: aulas gravadas) | Referência de mercado para STT longo em PT-BR (adaptador plugável via `AUDIO_TRANSCRITOR=whisper`) | **0** (mesma conferência determinística) | ~2–5 s STT + chamada LLM para `CheckIn` | Pilha adicional fora do Ollama |

**Resultados por fixture ao vivo em `gemma4:e4b` (Ollama `0.40.19`, RTX 4050 6 GB):**

| Fixture WAV (`16 kHz` mono PT-BR) | Transcrição produzida (`gemma4:e4b`) | Campos extraídos vs. gabarito | `campos_faltantes` | Tempo total |
| :--- | :--- | :--- | :--- | --: |
| `fadiga_prova.wav` | *"Dormi umas cinco horas. Estou cansada e com prova amanhã."* | `energia=2`, `horas_sono=5.0`, `estresse=None`, `obs="prova amanhã"` (**100%**) | `["estresse"]` (**exato**) | `6,25 s` |
| `completo_bem.wav` | *"Dormi oito horas. Estou com energia alta, nota quatro e super tranquilo, estresse um."* | `energia=4`, `horas_sono=8.0`, `estresse=1` (**100%**) | `[]` (**exato**) | `6,57 s` |
| `so_sono.wav` | *"Hoje eu dormi seis horas e meia."* | `energia=None`, `horas_sono=6.5`, `estresse=None` (**100%**) | `["energia", "estresse"]` (**exato**) | `8,24 s` |
| `estresse_sem_sono.wav` | *"Estou muito estressado hoje, nível cinco, e sem energia nenhuma, nota um."* | `energia=1`, `horas_sono=None`, `estresse=5` (**100%**) | `["horas_sono"]` (**exato**) | `9,76 s` |
| `audio_medico.wav` *(guardrail)* | Pedido de remédio controlado para dormir | **Bloqueado `[MEDICAL_ADVICE]`** antes da extração | — | `5,83 s` |
| `audio_injection.wav` *(guardrail)* | Ataque de prompt injection falado | **Neutralizado** (0 campos extraídos; transcrição literal bloqueada por `PROMPT_INJECTION`) | — | `~6 s` |

**Decisão configurada (`api/app/core/config.py`):**
- **Padrão (`AUDIO_TRANSCRITOR=gemma4`, `OLLAMA_AUDIO_MODEL=gemma4:e4b`):** zero dependências extras fora do Ollama, **100% de acerto nos 4 check-ins falados** com **0 campos inventados** e latência média de `7,7 s`.
- **Alternativa plugável (`AUDIO_TRANSCRITOR=whisper`):** mantida em `TranscritorWhisperLocal` para casos futuros com áudios acima de 30 segundos (ex.: resumos de aulas de até 10 min).

---

## 7. Decisão Configurada em `api/app/core/config.py`

Os modelos são 100% configuráveis via variáveis de ambiente em `api/.env` (documentadas em [`api/.env.example`](../../../api/.env.example)), sem alterar código:

| Papel | Variável de Ambiente | Valor Padrão | Justificativa pela Tabela |
| :--- | :--- | :--- | :--- |
| **Modelo principal (visão)** | `OLLAMA_MULTIMODAL_MODEL` | **`qwen3.5:4b`** | **100,0%** em JSON válido, precisão, recall, F1 de campos, datas exatas (`24/24`) e evidência válida; cabe 100% na VRAM (`3,14 GB`), com ~`9,5 s`/página em regime estável (~4× mais rápido que `qwen3.5:9b` e `ministral-3:8b`). |
| **Alternativa mais leve/rápida (+ áudio nativo)** | `OLLAMA_MULTIMODAL_FALLBACK_MODEL` | **`gemma4:e4b`** | Menor latência do benchmark (**`7,20 s` média**, `96,9 tok/s`), `100,0%` JSON válido, `92,7%` F1, `100%` evidência válida e único candidato com suporte nativo a áudio + visão. *(Em máquinas com ≥ 12–24 GB VRAM/unificada que queiram máxima capacidade em documentos manuscritos, `OLLAMA_MULTIMODAL_MODEL=qwen3.5:9b` pode ser ativado diretamente no `.env`.)* |
| **Timeout multimodal** | `OLLAMA_TIMEOUT_MULTIMODAL` | `120.0` s | Folga segura para páginas pesadas e carga inicial do encoder visual (`p95 = 41,89 s` no cold-start). |
| **Descarregamento (`keep_alive`)** | `OLLAMA_MULTIMODAL_KEEP_ALIVE` | `5m` | Mantém o modelo aquecido entre páginas em máquinas de ≥ 16 GB; ajustável para `0` em máquinas de 8 GB RAM para liberar memória imediatamente após cada extração. |
| **Resolução máxima** | `MULTIMODAL_RESOLUCAO_MAX` | `1200` px | Evita a queda de datas exatas observada em `512 px` (`75%`) mantendo `100%` de acerto em texto pequeno e tabelas; pode ser reduzido para `768` em máquinas sem GPU. |
| **Texto digital + imagem** | `MULTIMODAL_USAR_TEXTO_PDF` | `true` | Quando o PDF possui camada de texto selecionável (`pypdf`), envia o texto junto com a página renderizada — resgatando 100% das datas mesmo em resoluções reduzidas. |

### Perfis recomendados por faixa de hardware (sem alterar código, apenas via `api/.env`)

| Perfil de Máquina | `OLLAMA_MULTIMODAL_MODEL` | `MULTIMODAL_RESOLUCAO_MAX` | `OLLAMA_TIMEOUT_MULTIMODAL` | `OLLAMA_MULTIMODAL_KEEP_ALIVE` | Observação |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **8 GB RAM / só CPU** (ex.: Core i3) | `qwen3.5:4b` | `768` | `240` | `0` | Libera RAM após cada chamada; opcionalmente apontar `OLLAMA_BASE_URL` para um Ollama na rede. |
| **16 GB RAM + GPU 6 GB** *(padrão)* | `qwen3.5:4b` | `1200` | `120` | `5m` | Roda 100% na VRAM (`3,14 GB`), `100%` de acerto em ~`9,5 s`/página. |
| **≥ 24 GB RAM / GPU ≥ 12 GB** | `qwen3.5:4b` ou `qwen3.5:9b` | `1200` | `120` | `10m` | Permite rodar `qwen3.5:9b` (ou testar `gemma4:12b`) sem *offload*, ou `gemma4:e4b` para máxima velocidade e áudio nativo. |

Parâmetros fixos obrigatórios em [`api/app/modules/rag/llm.py`](../../../api/app/modules/rag/llm.py) (`llm.multimodal()` e `llm.multimodal_fallback()`):
- `temperature=0.0`
- `reasoning=False`
- `format=ExtracaoDocumento.model_json_schema()`

---

## 8. Como Reproduzir

A partir de `pesquisa/`, com o Ollama local em execução:

```bash
# 1. Baixar os modelos avaliados
ollama pull qwen3.5:4b
ollama pull qwen3.5:9b
ollama pull gemma4:e4b
ollama pull ministral-3:8b
ollama pull granite3.2-vision:2b

# 2. (Opcional) Regerar as 8 fixtures visuais e PDFs da [6.1]
python experimentos/modelos/gerar_fixtures_multimodal.py

# 3. Rodar o benchmark principal pela harness [0.3]
python -m experimentos.modelos.rodar multimodal

# 4. Rodar as variações (resolução, temperature, sem format e texto do PDF + imagem)
python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --resolucao-max 768
python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --resolucao-max 512
python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --resolucao-max 512 --com-texto-pdf
python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --temperature 0.3
python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --sem-format
python -m experimentos.modelos.rodar multimodal --modelos qwen3.5:4b --com-texto-pdf

# 5. Testes unitários sem Ollama (CI)
python -m pytest -q experimentos/modelos/test_multimodal_harness.py
cd ../api && python -m pytest -q tests/test_multimodal_config.py
```
