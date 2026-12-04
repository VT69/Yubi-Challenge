# Thin wrappers only: every target runs a command you can also type directly.
.DEFAULT_GOAL := help
.PHONY: help install lint format typecheck test test-invariants test-all bench train generate run run-local pin-base clean

IMAGE ?= argus
OUT   ?= out

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

install: ## Create .venv exactly from uv.lock
	uv sync --frozen

lint: ## Lint and check formatting
	uv run ruff check .
	uv run ruff format --check .

format: ## Auto-format and apply safe lint fixes
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## mypy --strict
	uv run mypy src

test: ## Fast suite (excludes bench and slow); results feed the report's invariant table
	uv run pytest -m "not bench and not slow" --junitxml=$(OUT)/junit.xml

test-invariants: ## S1-S10 (slow S10 included), with Hypothesis statistics per property
	uv run pytest -m invariant --hypothesis-show-statistics --junitxml=$(OUT)/junit-invariants.xml

test-all: ## Everything except benchmarks, with the ci Hypothesis profile
	HYPOTHESIS_PROFILE=ci uv run pytest -m "not bench"

bench: ## Reproducible benchmarks
	uv run argus bench --out $(OUT)

train: ## Train and calibrate the Tier 2 classifier
	uv run argus train

generate: ## Generate a synthetic dataset
	uv run argus generate

run: ## One command: build the image and run end to end, writing to ./out
	docker build --build-arg ARGUS_COMMIT="$$(git rev-parse HEAD 2>/dev/null || echo unknown)" -t $(IMAGE) .
	mkdir -p $(OUT)
	docker run --rm --user "$$(id -u):$$(id -g)" -v "$$(pwd)/$(OUT):/app/out" $(IMAGE)

run-local: ## Run end to end without Docker
	uv run argus run --out $(OUT)

pin-base: ## Resolve and pin the python:3.12-slim digest in the Dockerfile
	sh scripts/pin_base_image.sh

clean: ## Remove caches and generated output
	rm -rf $(OUT) .pytest_cache .mypy_cache .ruff_cache .hypothesis
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
