# syntax=docker/dockerfile:1.7
FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Install uv (single static binary)
RUN apt-get update && apt-get install -y curl ca-certificates \
    && curl -LsSf https://astral.sh/uv/install.sh | sh \
    && rm -rf /var/lib/apt/lists/*
ENV PATH="/root/.local/bin:${PATH}"

WORKDIR /app
COPY pyproject.toml README.md ./
# Use uv to resolve & create a lock, then sync (faster, deterministic)
RUN uv lock && uv sync --frozen --no-dev

COPY src ./src
COPY .env.example ./.env.example

# Default command (edit to taste)
CMD ["uv", "run", "app", "--help"]
