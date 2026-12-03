# Resultados do Communication neste diretório: conjuntos que conflitam

Há mais de um conjunto de resultados da comparação de modelos do Communication, com números diferentes entre si. Nenhum foi apagado ou editado. **Qual deles é o oficial: a confirmar pelo autor.** Esta página só descreve cada conjunto, com base no conteúdo dos arquivos e no histórico do git.

## Conjuntos

| Conjunto | Arquivos | Cenários | Repetições | Modelos (n execuções) | Mediana de latência da LLM / observação |
| :-- | :-- | :-- | :-- | :-- | :-- |
| **A. Raiz** | `communication.md`, `.csv`, `communication_resultados.json`, `communication_cego.md`, `communication_gabarito.json` | 10 (`communication_cenarios.json`) | 1 | `qwen3:8b`, `llama3.1:8b`, `gemma3:12b`, `qwen3:4b` (10 cada, 40 no total) | `qwen3:8b` 7,92 s; `llama3.1:8b` 13,55 s; `gemma3:12b` 24,55 s; `qwen3:4b` 297,83 s. Escolha impressa no arquivo: `qwen3:8b`. |
| **B. `resultados/`** | `resultados/communication.md`, `.csv`, `communication_resultados.json`, `communication_cego.md`, `communication_gabarito.json`, `avaliacao_humana.csv` | 10 | 3 | `llama3.1:8b`, `gemma3:12b`, `qwen3:4b` (30 cada, 90 no total). **Sem `qwen3:8b`.** | `llama3.1:8b` 13,71 s; `gemma3:12b` 21,55 s; `qwen3:4b` 168,12 s. Escolha impressa no arquivo: `llama3.1:8b` (porque o `qwen3:8b` não está no conjunto). |
| **C. `resultados/qwen3_4b/`** | os mesmos 5 arquivos, só do `qwen3:4b` | 10 | 3 | `qwen3:4b` | 168,12 s (mesmos números do `qwen3:4b` no conjunto B). Escolha impressa: `qwen3:4b`. |
| **D. `metricas/relatorios/communication_qwen3_8b.*`** | `.json`, `.csv`, `.md`, `communication_respostas_qwen3_8b.json`, `communication_relatorio_final.md` | **25** (`metricas/agentes/communication/cenarios.json`) | 1 | `qwen3:8b` como gerador, `gemma3:12b` como juiz | Avaliação do agente (não comparação de modelos): p95 7,995 s. Data no relatório: 2026-11-25. |

Os conjuntos A, B e C vêm do `communication_runner.py` desta pasta; o D vem do runner de `metricas/agentes/communication/`.

## Datas

Os arquivos de A, B e C entraram no repositório no mesmo commit (`db5d8ca`, 2026-11-25). O `communication_relatorio.md` (que analisa o conjunto B) traz a data 2026-11-23 no cabeçalho. O conjunto D traz 2026-11-25 no relatório final.

## Conflitos conhecidos

- O `qwen3:8b` só existe no conjunto A (1 repetição). O B, com 3 repetições, o exclui, e `communication_relatorio.md` cita o `qwen3:8b` do A como "pista" com **mediana de 10,59 s, p95 de 18,61 s, 14,9 tok/s e 323 caracteres úteis**, valores que **não batem** com o que o próprio conjunto A traz (7,92 s, 9,98 s, 19,3 tok/s, 383,5 caracteres úteis). Pode ser que o texto cite uma execução anterior não versionada; não há como confirmar pelos arquivos.
- O modelo "escolhido" muda conforme o conjunto (A: `qwen3:8b`; B: `llama3.1:8b`; C: `qwen3:4b`). As escolhas dos conjuntos B e C refletem apenas os modelos presentes em cada um.
- As métricas de tom e de plano são determinísticas e valem 1,0 para todos os modelos em todos os conjuntos, então **não discriminam modelo** (ver a nota de interpretação em `communication.md`).

## Decisão pendente

**Oficial: a confirmar pelo autor.** Até lá, não cite os números de um conjunto como se fossem os da comparação sem dizer qual.
