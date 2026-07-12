# CLAUDE.md

Project guidance for Claude Code. The full conventions live in @AGENTS.md — read that.

## Quick reference

- **What:** Crypto analysis lab — Kraken data → polars signals → vectorized backtests,
  dataset tools (backtest/validation/downtrend), grid+Optuna optimization, plotly HTML reports.
- **Stack:** Typer CLI + uv + pydantic-settings + httpx/tenacity + polars + optuna + plotly + rich. Python 3.14.
- **Tooling:** Ruff for lint **and** format (black/isort were removed — do not reintroduce them).
  **polars only** — do not introduce pandas.
- **Run:** `uv run app --help`
- **Test:** `uv run pytest -q` (hermetic — real network calls fail by fixture)
- **Lint/format/types:** `uv run ruff check --fix . && uv run ruff format . && uv run pyright`
- **All-in-one (matches CI):** `make ci`

Commands live in `src/app/cli.py` and delegate to modules under `src/app/`. Read config from
`settings` (`config.py`) in the CLI layer only — library modules take explicit args. Log via
`log.py` (JSON, no secrets) and add a test for every change. Strategies register in
`strategies.py` (signals + param space); the backtest engine (`backtest.py`) must never
look ahead: close-time signals fill at the next bar's open.
