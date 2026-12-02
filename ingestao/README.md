# Ingestão de PDFs (arquitetura medalhão)

Baixa PDFs científicos de acesso aberto para o Postgres, em camadas: **bronze** (PDF bruto + SHA-256), silver (texto + chunks) e gold (vetores). Por enquanto só a bronze existe.

O comando `baixar` lê um JSONL de candidatos, valida cada PDF e grava na bronze. Rodar de novo não duplica nada.

## Como rodar

```bash
cp .env.example .env
make db && make migrate
.venv/bin/python -m ingestao baixar ingestao/candidatos.exemplo.jsonl --limite 30
.venv/bin/python -m ingestao relatorio
make ingestao-test
```
