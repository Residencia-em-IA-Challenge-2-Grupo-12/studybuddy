# Ingestão de PDFs (arquitetura medalhão)

Coleta PDFs científicos de acesso aberto (licença Creative Commons) para uma base de mais de 10 mil documentos, em camadas: **bronze** (PDF bruto + SHA-256), silver (texto + chunks) e gold (vetores). Por enquanto só a bronze existe.

Uma rotina roda em segundo plano e, a cada rodada:

1. **busca** candidatos nas APIs do Europe PMC, OpenAlex, DOAJ e Semantic Scholar para os temas de `consultas.yaml`, retomando de onde parou;
2. dá uma **nota de relevância** a cada um, comparando título e resumo com a descrição do tema (`bge-m3` no Ollama);
3. **baixa** os mais relevantes em lotes, com pausa curta entre lotes, pausa longa entre rodadas e teto diário.

Os PDFs ficam em `dados/pdfs/` (fora do git) e o Postgres local guarda hash, caminho, metadados e a fila (`bronze.candidatos`). Ao fim de cada rodada, a bronze nova sobe para o **Databricks** (PDFs no Volume `bronze.pdfs`, metadados na tabela Delta `bronze.documentos_brutos`), onde as 4 máquinas compartilham os dados e onde silver e gold serão processadas. O único scraping é ler a tag `citation_pdf_url` da página do artigo quando o DOAJ não traz o link do PDF, respeitando o `robots.txt`.

## Como rodar

```bash
cp .env.example .env              # e-mail do grupo, chaves das APIs e acesso ao Databricks
docker compose up -d ingestao     # sobe o banco e a rotina (Ollama com bge-m3 aberto no Mac)
docker compose logs -f ingestao   # acompanhar
docker compose exec ingestao python -m ingestao relatorio
```

Fora do Docker: `.venv/bin/python -m ingestao rotina` (ou `buscar` / `baixar` para uma etapa só). Testes: `make ingestao-test`.
