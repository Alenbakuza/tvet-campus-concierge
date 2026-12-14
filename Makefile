DB ?= postgresql+psycopg://postgres@localhost:5432/concierge
export CONCIERGE_DATABASE_URL ?= $(DB)
export CONCIERGE_ENV ?= local

.PHONY: help db setup api desk student test lint web-check

help: ## List the commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

db: ## Start PostgreSQL with pgvector in Docker
	docker compose up -d --wait db

setup: ## Install dependencies, migrate and seed
	cd backend && uv sync && uv run alembic upgrade head && uv run python -m concierge.seed
	cd web/desk && pnpm install
	cd web/student && pnpm install

api: ## Run the API on port 8000
	cd backend && uv run uvicorn --factory concierge.main:app --reload --port 8000

desk: ## Run the service desk on port 5173
	cd web/desk && pnpm dev

student: ## Run the student app on port 5174
	cd web/student && pnpm dev

test: ## Run the backend tests
	cd backend && uv run pytest

lint: ## Lint and format-check the backend
	cd backend && uv run ruff check src tests && uv run ruff format --check src tests

web-check: ## Typecheck and build both web apps
	cd web/desk && pnpm exec tsc --noEmit -p . && pnpm build
	cd web/student && pnpm exec tsc --noEmit -p . && pnpm build
