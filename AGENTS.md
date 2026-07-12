# AGENTS.md

Guidance for AI coding agents (Claude Code, Cursor, Codex, etc.) working in this repo.
This is the source of truth; `CLAUDE.md` imports it.

## What this is

A crypto analysis lab CLI: Kraken market data → polars indicators/signals → vectorized
backtesting and parameter optimization over named datasets (backtest / validation /
downtrend) → browser-based HTML reports. Built on **Typer** (CLI), **uv** (env +
packaging), **pydantic-settings** (config), **httpx** + **tenacity** (robust HTTP),
**polars** (all data processing — no pandas), **optuna** (Bayesian search),
**plotly** (HTML reports), and **rich** (console output).

## Project layout

```
src/app/
  cli.py           # Typer app + subcommands (entry point: `app`)
  config.py        # pydantic-settings Settings (env-driven, APP_ prefix)
  log.py           # JSON logging setup (setup_logging)
  kraken.py        # Kraken public API client (OHLC, Trades pagination, AssetPairs)
  data.py          # parquet OHLC store: CSV import, API top-up, trades backfill
  indicators.py    # polars-native indicators (EMA, RSI, MACD, Bollinger, ATR, ...)
  talib_bridge.py  # optional TA-Lib adapter (uv sync --extra talib)
  strategies.py    # strategy registry: signals fn + defaults + parameter space
  backtest.py      # vectorized long-only spot engine + metrics
  datasets.py      # named dataset registry, chronological split, downtrend scanner
  optimize.py      # grid search (multi-process capable) + Optuna + cross-set evaluation
  report.py        # plotly HTML reports (backtest + optimization)
  __main__.py      # enables `python -m app`
tests/             # pytest; hermetic (autouse fixture blocks real network)
bruno/             # Bruno API collection (.bru) for the Kraken public API
docs/diagrams/     # Mermaid (.mmd) sources -> rendered to SVG by CI
data/              # local parquet store + datasets.json (gitignored)
reports/           # generated HTML reports (gitignored)
```

## Commands

```bash
uv sync --group dev          # install deps incl. dev tools
uv sync --extra talib        # optional TA-Lib bridge
uv run app --help            # run the CLI
uv run pytest -q             # run tests
uv run ruff check .          # lint
uv run ruff format .         # format (replaces black)
uv run ruff check --fix .    # autofix + organize imports (replaces isort)
uv run pyright               # type-check
```

`make ci` runs lint + format-check + tests, matching CI.

## Conventions

- **Python 3.14**, line length **120**.
- **Ruff only** for lint + format. Do NOT reintroduce black or isort.
- **polars only** for data processing. Do NOT introduce pandas; the whole point of the
  engine is staying inside polars' query engine. numpy appears only at the TA-Lib
  boundary (`talib_bridge.py`).
- **Type hints everywhere**; pyright in basic mode must stay clean. Use modern syntax
  (`str | None`, not `Optional[str]`).
- **Google-style docstrings** on public functions.
- **Logging is JSON** via `log.py`; never `print()` for diagnostics (rich console
  output in `cli.py` is the user-facing exception), and never log secrets/PII.
- **Config via `config.py`** (pydantic-settings, `APP_` env prefix) — read from
  `settings` in `cli.py`; library modules take explicit arguments so they stay testable.
- **Tests are hermetic**: an autouse fixture fails any real HTTP call. Exercise HTTP
  code through `httpx.MockTransport`; live-API checks belong in `bruno/`, not pytest.
- **No lookahead**: signals computed on bar close must execute no earlier than the next
  bar open. Preserve this in any engine/strategy change.
- New commands go in `cli.py` as Typer subcommands that delegate to a module function;
  every changed code path needs a test.
- Conventional Commits for messages.

## Adding a new strategy (recipe)

1. Write the signal function in `src/app/strategies.py`: `(df, **params) -> df` adding
   boolean `entry`/`exit` columns. Compose indicators from `indicators.py` as polars
   expressions; add missing indicators there.
2. Register it in `STRATEGIES` with defaults, an `IntParam`/`FloatParam` space (used by
   both grid and Optuna), and a `constraint` if parameters interact (e.g. fast < slow).
3. Add tests: signal correctness on a crafted series + it appears in the e2e sweep
   (`test_backtest.py::test_registered_strategies_run_end_to_end` covers the registry
   automatically).
4. Run `uv run ruff check --fix . && uv run ruff format . && uv run pyright && uv run pytest -q`.

## Adding a new command (recipe)

1. Implement the logic as a function in a new/existing module under `src/app/`.
2. Add a `@app.command()` wrapper in `cli.py` that parses options and calls it.
3. Pull defaults from `settings` (add fields to `config.py` + `.env.example` if needed).
4. Add a test under `tests/` (use the `workspace` fixture in `test_cli.py`).
5. Run the full gate as above.

## Diagrams

Mermaid sources live in `docs/diagrams/*.mmd` and are rendered to `docs/assets/diagrams/`
by the `docs-md.yml` workflow. Keep them updated when architecture changes.

## API testing (Bruno)

The `bruno/` collection exercises the Kraken public endpoints the CLI consumes
(`kraken.py`). It is **separate from pytest** — unit tests stay hermetic
(`fail_on_network_in_tests`), so network checks live in Bruno and run via
`make api-test` or the `bruno.yml` workflow (manual + weekly). Only public endpoints
are used; if signed endpoints are ever added, secrets go in `bruno/.env` (gitignored)
as `{{process.env.*}}` — never hard-coded in `.bru` files. See `bruno/README.md`.
