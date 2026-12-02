# Ingestão de PDFs (arquitetura medalhão)

Baixa PDFs científicos de acesso aberto para o Postgres, em camadas: **bronze** (PDF bruto + SHA-256), silver (texto + chunks) e gold (vetores). Por enquanto só a bronze existe.

1. `buscar`: consulta as APIs do Europe PMC, OpenAlex e Unpaywall com os temas de `consultas.yaml` e grava `candidatos.jsonl` (só PDFs com licença Creative Commons).
2. `baixar`: valida cada PDF e grava na bronze. Rodar de novo não duplica nada.

As requisições respeitam um intervalo mínimo por servidor (3 s no arXiv) e o `Retry-After`.

## Como rodar

```bash
cp .env.example .env     # preencha o e-mail do grupo e a chave do OpenAlex
make db && make migrate
.venv/bin/python -m ingestao tudo --limite 30    # buscar + baixar
.venv/bin/python -m ingestao relatorio
make ingestao-test
```
