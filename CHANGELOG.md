# Changelog

## Unreleased
- Adopt **Ruff** as the single lint + format tool; remove Black and isort.
- Target **Python 3.14** (was 3.13); add `.python-version`.
- Bump all dependencies and refresh `uv.lock`.
- Trim the docs workflow to Mermaid rendering only (removed pdoc Markdown code docs) and fix the diagram glob to `docs/diagrams/**/*.mmd`.
- Add security scanning (bandit + pip-audit) to CI and Dependabot for uv/actions/docker.
- Add `CLAUDE.md`, `AGENTS.md`, and `.claude/` commands for AI-agent readiness.
- Fix garbled Makefile help, stale README doc links, and `.aicode.yml` Python version.
- Align Python modules with strict typing, docstring, and JSON logging guidelines from `.aicode.yml`.
- Added Mermaid diagrams documenting CLI context and backup flow.
