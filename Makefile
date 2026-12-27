# TriageGraph — developer shortcuts.
# Everything here mirrors what CI runs (see .github/workflows/ci.yml).

.DEFAULT_GOAL := help
.PHONY: help install install-optional dev-backend dev-frontend lint format test test-quick \
        check build docker-up docker-down clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Install backend + frontend dependencies
	cd backend && python -m pip install -r requirements.txt ruff
	cd frontend && npm ci

install-optional: ## Also install the ChromaDB backend
	cd backend && python -m pip install -r requirements-optional.txt

dev-backend: ## Run the API with autoreload on :8000
	cd backend && uvicorn app.main:app --reload --port 8000

dev-frontend: ## Run the Vite dev server on :5173 (proxies /api to :8000)
	cd frontend && npm run dev

lint: ## Lint both halves of the monorepo
	cd backend && ruff check . && ruff format --check .
	cd frontend && npm run lint && npm run typecheck

format: ## Auto-format the backend
	cd backend && ruff format . && ruff check . --fix

test-quick: ## Fast backend suites (no network)
	cd backend && python -m tests.test_log_parser && python -m tests.test_memory

test: ## Full backend suite, including the live HTTP+SSE contract test
	cd backend && python -m tests.test_log_parser && python -m tests.test_memory \
		&& python -m tests.test_graph && python -m tests.test_api_live

check: lint test ## Everything CI runs for the backend + frontend lint

build: ## Production build of the frontend
	cd frontend && npm run build

docker-up: ## Build and run the whole stack on :8080
	docker compose up --build

docker-down: ## Stop the stack and drop its volumes
	docker compose down -v

clean: ## Remove caches and build artefacts
	cd frontend && rm -rf dist node_modules/.vite
	find backend -name '__pycache__' -type d -prune -exec rm -rf {} +
	rm -rf backend/.ruff_cache backend/reports
