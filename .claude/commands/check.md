---
description: Run the full local quality gate (ruff, pyright, pytest) and summarize.
---

Run the project's quality checks and report results concisely.

1. `uv run ruff check .` — lint
2. `uv run ruff format --check .` — format check
3. `uv run pyright` — type check
4. `uv run pytest -q` — tests

If any step fails, show the relevant output and propose fixes. If everything passes,
say so in one line. Do not change code unless asked.
