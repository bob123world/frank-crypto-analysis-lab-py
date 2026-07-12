.PHONY: setup run test lint fmt type ci api-test docker-build docker-run

help:
	@echo "Targets:"
	@echo "  setup        Install venv and deps (incl. dev group)"
	@echo "  run          Run app help"
	@echo "  test         Run pytest"
	@echo "  lint         Ruff lint"
	@echo "  fmt          Ruff fix + format (write changes)"
	@echo "  fmt-check    Check formatting/lint only"
	@echo "  type         Pyright type-check"
	@echo "  ci           Lint + format-check + tests (like CI)"
	@echo "  api-test     Run Bruno API collection (local env)"
	@echo "  docker-build Build docker image"
	@echo "  docker-run   Run docker image"

setup:
	uv venv && uv sync --group dev

run:
	uv run app --help

test:
	uv run pytest -q

lint:
	uv run ruff check .

fmt:
	uv run ruff check --fix .
	uv run ruff format .

fmt-check:
	uv run ruff format --check .
	uv run ruff check .

type:
	uv run pyright

ci: lint fmt-check test

api-test:
	cd bruno && npx --yes @usebruno/cli run --env local

docker-build:
	docker build -t python-automation-template:latest .

docker-run:
	docker run --rm -it -v $(PWD):/app python-automation-template:latest uv run app --help
