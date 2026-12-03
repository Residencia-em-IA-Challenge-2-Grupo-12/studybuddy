# Relevância da ingestão: amostragem e rotulagem

Ferramenta para validar o filtro de relevância da ingestão: `amostrar.py` sorteia a amostra estratificada (precisa de banco PostgreSQL via `psycopg`), `rotulagem.html` é a página de rotulagem manual e `analisar.py` calcula as estimativas (`test_analisar.py` cobre a análise).

## Dependências de `rotulagem.html`

A página **não é autocontida**:

- **Runtime `window.claude`:** o código usa `window.claude.use("db")` e `window.claude.use("user")` para guardar e ler os rótulos. Fora de um ambiente que injete `window.claude` (por exemplo, abrindo o arquivo direto no navegador), esses recursos ficam `null` e os rótulos não são persistidos.
- **Google Fonts:** carrega IBM Plex Sans, IBM Plex Mono e Source Serif 4 de `fonts.googleapis.com`. Sem internet, o navegador usa as fontes de reserva; a página continua legível.
