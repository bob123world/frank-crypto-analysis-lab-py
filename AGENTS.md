# AGENTS.md

Guidance for AI coding agents (Claude Code, Cursor, Codex, etc.) working in this repo.
This is the source of truth; `CLAUDE.md` imports it.

## What this is

A template for building small/medium Python CLIs (local/server automations, scraping,
orchestration). Built on **Typer** (CLI), **uv** (env + packaging), **pydantic-settings**
(config), **httpx** + **tenacity** (robust HTTP), and **rich** (output).

## Project layout

```
src/app/
  cli.py        # Typer app + subcommands (entry point: `app`)
  config.py     # pydantic-settings Settings (env-driven, APP_ prefix)
  log.py        # JSON logging setup (setup_logging)
  backup.py     # `run-backup` implementation
  cleanup.py    # `run-cleanup` implementation
  scaffold.py   # `init-folder` implementation
  fs.py, net.py # filesystem / network helpers
  __main__.py   # enables `python -m app`
tests/          # pytest; conftest.py + test_*.py
bruno/          # Bruno API collection (.bru) for upstream APIs — see bruno/README.md
docs/diagrams/  # Mermaid (.mmd) sources -> rendered to SVG by CI
```

## Commands

```bash
uv sync --group dev          # install deps incl. dev tools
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
- **Type hints everywhere**; pyright in basic mode must stay clean. Use modern syntax
  (`str | None`, not `Optional[str]`).
- **Google-style docstrings** on public functions.
- **Logging is JSON** via `log.py`; never `print()` for diagnostics, and never log secrets/PII.
- **Config via `config.py`** (pydantic-settings, `APP_` env prefix) — read from `settings`,
  don't hardcode paths/values. See `.env.example`.
- New commands go in `cli.py` as Typer subcommands that delegate to a module function;
  every changed code path needs a test.
- Conventional Commits for messages.

## Adding a new command (recipe)

1. Implement the logic as a function in a new/existing module under `src/app/`.
2. Add a `@app.command()` wrapper in `cli.py` that parses options and calls it.
3. Pull defaults from `settings` (add fields to `config.py` + `.env.example` if needed).
4. Add a test under `tests/`.
5. Run `uv run ruff check --fix . && uv run ruff format . && uv run pyright && uv run pytest -q`.

## Diagrams

Mermaid sources live in `docs/diagrams/*.mmd` and are rendered to `docs/assets/diagrams/`
by the `docs-md.yml` workflow. Keep them updated when architecture changes.

## API testing (Bruno)

The `bruno/` collection exercises the upstream APIs the CLI consumes (`net.py`). It is
**separate from pytest** — unit tests stay hermetic (`fail_on_network_in_tests`), so
network checks live in Bruno and run via `make api-test` or the `bruno.yml` workflow
(manual + weekly, staging only). Secrets go in `bruno/.env` (gitignored) and are read as
`{{process.env.*}}`; never hard-code them in `.bru` files. See `bruno/README.md`.
