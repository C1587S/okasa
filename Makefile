# Thin wrappers over uv commands. Run `make help` for the list.
.PHONY: help setup lint format typecheck test gallery docs build smoke docker sif clean

IMAGE ?= okasa:1.0.0

help:
	@grep -E '^[a-z]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*## /\t/'

setup: ## Install the project with all extras and dev tools
	uv sync --all-extras

lint: ## Check style and common errors
	uv run ruff check .
	uv run ruff format --check .

format: ## Fix style
	uv run ruff check --fix .
	uv run ruff format .

typecheck: ## Run the type checker
	uv run mypy

test: ## Run the tests with coverage
	uv run pytest --cov=okasa --cov-report=term-missing:skip-covered

gallery: ## Build the curated gallery of the docs into docs/gallery
	uv run okasa gallery

docs: ## Build the documentation site into site/
	uv run mkdocs build --strict

build: ## Build the wheel and the source distribution into dist/
	uv build

smoke: ## Install the wheel in a fresh environment and render one figure
	uv run python scripts/smoke.py

docker: ## Build the Docker image
	docker build -t $(IMAGE) .

sif: ## Build the Apptainer image (needs apptainer)
	apptainer build okasa.sif apptainer/okasa.def

clean: ## Remove build and cache files
	rm -rf dist build site .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov

.PHONY: frontend frontend-test
frontend: ## Rebuild the interactive viewer into src/okasa/_static/viewer/ (needs Node)
	cd frontend && npm ci && npm run build

frontend-test: ## Run the viewer unit tests (needs Node)
	cd frontend && npm ci && npm test
