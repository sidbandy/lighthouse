VENV := $(CURDIR)/.venv/bin
DB := lighthouse
ALEMBIC := cd backend && $(VENV)/alembic

.PHONY: help install dev web test lint fmt verify migrate revision db-reset

help:
	@echo "Lighthouse targets:"
	@echo "  install    Install the backend in editable mode with dev+resume extras"
	@echo "  dev        Run the API with autoreload on :8077 (the port the frontend calls)"
	@echo "  web        Run the frontend on :5173"
	@echo "  test       Run the pytest suite (against lighthouse_test, never the real DB)"
	@echo "  lint       Run ruff check"
	@echo "  fmt        Run ruff format"
	@echo "  verify     lint + tests + frontend typecheck and build. Run before committing."
	@echo "  migrate    Apply migrations to the configured database"
	@echo "  revision   Autogenerate a migration: make revision m=\"add jobs table\""
	@echo "  db-reset   Drop, recreate, extension-install, and migrate $(DB)"

install:
	$(VENV)/pip install -e "backend[dev,resume]"

# :8077, not :8000. The frontend's API base defaults to 8077, so the old port
# gave "could not reach the API" with the API plainly running.
dev:
	$(VENV)/uvicorn lighthouse.api:app --reload --app-dir backend --port 8077

web:
	cd web && npm run dev

test:
	$(VENV)/pytest backend/tests -q

lint:
	$(VENV)/ruff check backend

fmt:
	$(VENV)/ruff format backend

# Everything that has to be green before a commit, in one command, so it is
# never a matter of remembering which checks to run. Stops at the first failure.
verify:
	$(VENV)/ruff check backend
	$(VENV)/pytest backend/tests -q -p no:warnings
	cd web && npx tsc -b
	cd web && npm run build --silent

# Alembic has to run from backend/: alembic.ini lives there, and from the repo
# root it fails with "No 'script_location' key found".
migrate:
	$(ALEMBIC) upgrade head

revision:
	@test -n "$(m)" || (echo 'usage: make revision m="message"' && exit 1)
	$(ALEMBIC) revision --autogenerate -m "$(m)"

db-reset:
	dropdb --if-exists $(DB)
	createdb $(DB)
	psql $(DB) -c "CREATE EXTENSION IF NOT EXISTS vector;"
	$(ALEMBIC) upgrade head
