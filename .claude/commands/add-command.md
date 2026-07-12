---
description: Scaffold a new Typer subcommand (module + CLI wrapper + test).
argument-hint: <command-name> [short description]
---

Add a new CLI subcommand named `$1` to this Typer app. Description: $2

Follow the project's "Adding a new command" recipe in @AGENTS.md:

1. Create (or extend) a module under `src/app/` with a typed, Google-docstringed function
   that does the work. Read any defaults from `settings` (`src/app/config.py`); if new
   config is needed, add fields there and to `.env.example`.
2. Add a `@app.command()` wrapper in `src/app/cli.py` that parses options/arguments with
   `typer.Option` / `typer.Argument` and delegates to that function. Match the style of the
   existing commands (`run_backup`, `run_cleanup`, `init_folder`).
3. Add a pytest test under `tests/` covering the happy path and at least one edge case.
4. Run `uv run ruff check --fix . && uv run ruff format . && uv run pyright && uv run pytest -q`
   and fix anything that fails.

Keep the change small and focused; use modern type hints (`str | None`) and JSON logging
via `src/app/log.py` (never `print`).
