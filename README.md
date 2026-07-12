[![CI](https://github.com/bob123world/frank-tpl-cli-py/actions/workflows/ci.yml/badge.svg)](https://github.com/bob123world/frank-tpl-cli-py/actions/workflows/ci.yml)

# frank-tpl-cli-py
A template repo for a command line interface using Typer and uv.

## Quickstart
Requires Python 3.14+ (see `.python-version`).

```bash
# Install uv once (if not installed)
# curl -LsSf https://astral.sh/uv/install.sh | sh

uv venv
uv sync  --dev
uv run  app  --help
```
# Examples
```bash
uv run  app  run-backup  --source  ~/Documents  --dest  ~/Backups/Documents  --dry-run
uv run  app  run-cleanup  ~/Downloads  --days  14  --glob  "*.zip"  --dry-run
```
# VS Code Tips:

**Install Pre-commit hooks (format, lint, quick type check)**
```bash
uv run pre-commit install -t pre-commit -t pre-push
```

**Tasks:** Terminal  →  Run  Task  or  Ctrl/Cmd+Shift+B
 - uv: sync (dev)
 - app: help
 - tests
 - lint
 - format
 - sort
 - type-check

**Debug:** Run → Start Debugging or F5
**Run** Run → Run Without Debugging or CTRL+F5

## Documentation
- Diagrams (SVG): [docs/assets/diagrams](docs/assets/diagrams) — rendered from Mermaid sources in [docs/diagrams](docs/diagrams) by CI.

## For AI agents
See [CLAUDE.md](CLAUDE.md) / [AGENTS.md](AGENTS.md) for project conventions and commands.
