# Esteira de ingestão de PDFs (arquitetura medalhão). Veja ingestao/README.md.
PY ?= .venv/bin/python
API_PY ?= $(if $(wildcard api/.venv/bin/python),.venv/bin/python,$(if $(wildcard api/.venv/Scripts/python.exe),.venv/Scripts/python.exe,python))
DB_EXEC = docker compose exec -T -e PGOPTIONS=-cclient_min_messages=warning db
PSQL = $(DB_EXEC) psql -U studybuddy -v ON_ERROR_STOP=1 -q
TEST_DB = studybuddy_test

.PHONY: up down db db-down migrate migrate-bronze migrate-rag migrate-app migrate-auditoria ingestao-test indice smoke

# Aplicação completa ([0.5]): api + web + banco; a jornada fica em http://localhost:3000 (Ollama no host)
up:
	@mkdir -p api/chroma_db api/data  # criadas pelo Docker ficariam com dono root
	docker compose up -d --build --wait api web db

down:
	docker compose down

db:
	docker compose up -d --wait db

db-down:
	docker compose stop db

migrate: migrate-bronze migrate-rag migrate-app migrate-auditoria

migrate-bronze:
	@for f in scripts/sql/bronze/*.sql; do echo "aplicando $$f"; $(PSQL) -d $(or $(DB),studybuddy) < $$f || exit 1; done

migrate-rag:
	@for f in scripts/sql/rag/*.sql; do echo "aplicando $$f"; $(PSQL) -d $(or $(DB),studybuddy) < $$f || exit 1; done

migrate-app:
	@for f in scripts/sql/app/*.sql; do echo "aplicando $$f"; $(PSQL) -d $(or $(DB),studybuddy) < $$f || exit 1; done

migrate-auditoria:
	@for f in scripts/sql/auditoria/*.sql; do echo "aplicando $$f"; $(PSQL) -d $(or $(DB),studybuddy) < $$f || exit 1; done

# Unitários sempre; os de integração usam um banco separado (studybuddy_test), recriado a cada rodada
ingestao-test:
	@$(PSQL) -d studybuddy -c "DROP DATABASE IF EXISTS $(TEST_DB)" -c "CREATE DATABASE $(TEST_DB)"
	@$(MAKE) --no-print-directory migrate DB=$(TEST_DB)
	INGESTAO_TEST_DATABASE_URL=postgresql://studybuddy:studybuddy@localhost:5433/$(TEST_DB) $(PY) -m pytest -q ingestao/tests

# Índice vetorial local reproduzível e idempotente (a partir de pesquisa/dados/base_legada/, sem abrir notebook)
indice:
	cd api && $(API_PY) -m app.modules.rag.indice

# Jornada inteira contra a API rodando, com Ollama e agentes reais ([8.12]); fora do CI, para o ensaio da demo
smoke:
	cd api && $(API_PY) smoke.py
