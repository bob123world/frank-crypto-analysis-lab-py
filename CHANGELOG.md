# Changelog

## Unreleased

### Repurposed template into the crypto analysis lab

- **Kraken data layer**: public API client (`kraken.py` — OHLC, paginated Trades,
  AssetPairs, retry/rate-limit aware) and a parquet OHLC store (`data.py`) fed by bulk
  OHLCVT CSV/zip imports, OHLC top-ups, and a resumable trades backfill.
- **Signals**: polars-native indicators (`indicators.py` — SMA/EMA/RSI/MACD/Bollinger/
  ATR/stochastic/crossovers) plus an optional TA-Lib bridge (`uv sync --extra talib`).
- **Backtesting**: vectorized long-only spot engine (`backtest.py`) with next-bar-open
  execution, fees + slippage per fill, end-of-data liquidation, and full metrics
  (CAGR, Sharpe, Sortino, max drawdown, win rate, profit factor, exposure, vs buy&hold).
- **Strategies**: registry with parameter spaces and constraints — ema-cross,
  rsi-reversion, macd-cross, bollinger-reversion, donchian-breakout.
- **Datasets**: named backtest/validation/downtrend slices (`datasets.py`) with a
  chronological splitter and a worst-window downtrend scanner (`make-sets`,
  `find-downtrends`, `sets` commands).
- **Optimization** (`optimize.py`): exhaustive grid search (optionally multi-process)
  and seeded Optuna TPE studies, plus automatic robustness re-evaluation of top
  parameter sets on validation/downtrend datasets.
- **Reports** (`report.py`): browser-based plotly HTML — price with trade markers,
  equity vs buy&hold, drawdown, parameter landscape heatmap, cross-dataset comparison.
- Removed the template's backup/cleanup/scaffold commands and `net.py`; repointed the
  Bruno collection at the Kraken public API; refreshed diagrams, docs, and `.env.example`.
- New deps: polars, numpy, plotly, optuna, tzdata; optional extra: ta-lib.

### Inherited from the template

- **Ruff** as the single lint + format tool; Python **3.14**; pyright (basic) clean.
- Security scanning (bandit + pip-audit) in CI; Dependabot for uv/actions/docker.
- JSON logging, pydantic-settings config (`APP_` prefix), Mermaid diagram rendering in CI.
