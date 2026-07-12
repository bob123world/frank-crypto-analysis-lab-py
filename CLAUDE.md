# CLAUDE.md

Project guidance for Claude Code. The full conventions live in @AGENTS.md — read that.

## Quick reference

- **Stack:** Typer CLI + uv + pydantic-settings + httpx/tenacity + rich. Python 3.14.
- **Tooling:** Ruff for lint **and** format (black/isort were removed — do not reintroduce them).
- **Run:** `uv run app --help`
- **Test:** `uv run pytest -q`
- **Lint/format/types:** `uv run ruff check --fix . && uv run ruff format . && uv run pyright`
- **All-in-one (matches CI):** `make ci`

Commands live in `src/app/cli.py` and delegate to modules under `src/app/`. Read config from
`settings` (`config.py`), log via `log.py` (JSON, no secrets), and add a test for every change.
