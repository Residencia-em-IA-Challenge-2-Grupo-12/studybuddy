# Esteira de ingestão de PDFs (arquitetura medalhão). Veja ingestao/README.md.
PY ?= .venv/bin/python
API_PY ?= $(if $(wildcard api/.venv/bin/python),.venv/bin/python,$(if $(wildcard api/.venv/Scripts/python.exe),.venv/Scripts/python.exe,python))
DB_EXEC = docker compose exec -T -e PGOPTIONS=-cclient_min_messages=warning db
PSQL = $(DB_EXEC) psql -U studybuddy -v ON_ERROR_STOP=1 -q
TEST_DB = studybuddy_test

.PHONY: db db-down migrate migrate-bronze ingestao-test indice

db:
	docker compose up -d --wait db

db-down:
	docker compose stop db

migrate: migrate-bronze

migrate-bronze:
	@for f in scripts/sql/bronze/*.sql; do echo "aplicando $$f"; $(PSQL) -d $(or $(DB),studybuddy) < $$f || exit 1; done

# Unitários sempre; os de integração usam um banco separado (studybuddy_test), recriado a cada rodada
ingestao-test:
	@$(PSQL) -d studybuddy -c "DROP DATABASE IF EXISTS $(TEST_DB)" -c "CREATE DATABASE $(TEST_DB)"
	@$(MAKE) --no-print-directory migrate DB=$(TEST_DB)
	INGESTAO_TEST_DATABASE_URL=postgresql://studybuddy:studybuddy@localhost:5433/$(TEST_DB) $(PY) -m pytest -q ingestao/tests

# Índice vetorial local reproduzível e idempotente (a partir de api/data/, sem abrir notebook)
indice:
	cd api && $(API_PY) -m app.modules.rag.indice
