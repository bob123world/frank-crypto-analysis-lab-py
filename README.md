[![CI](https://github.com/bob123world/frank-crypto-analysis-lab-py/actions/workflows/ci.yml/badge.svg)](https://github.com/bob123world/frank-crypto-analysis-lab-py/actions/workflows/ci.yml)

# frank-crypto-analysis-lab-py

Crypto analysis lab: fetch market data from **Kraken**, compute trading signals with
**polars-native indicators** (optional TA-Lib bridge), and run fast vectorized
**backtests and parameter optimizations** across backtest / validation / downtrend
datasets. Results render as **browser-based HTML reports** (plotly) — no windowed UI.

## Quickstart

Requires Python 3.14+ (see `.python-version`).

```bash
# Install uv once (if not installed)
# curl -LsSf https://astral.sh/uv/install.sh | sh

uv venv
uv sync --group dev
uv run app --help

# Optional: TA-Lib for exotic indicators (candlestick patterns, ADX, ...)
uv sync --extra talib
```

## Workflow

```bash
# 1. Get data (three ways, all merge into data/ohlc/*.parquet)
uv run app fetch --pair XBTUSD --interval 60          # last ~720 candles via OHLC endpoint
uv run app fetch --pair XBTUSD --interval 60 --full   # deep backfill via Trades endpoint (slow, resumable)
uv run app import-csv XBTUSD_60.csv                   # Kraken bulk OHLCVT download (fast deep history)
uv run app data                                       # what's stored locally

# 2. Define market datasets
uv run app make-sets --pair XBTUSD --interval 60      # 70/30 backtest+validation + worst downtrend window
uv run app find-downtrends --window-days 90 --top 5   # scan for more downtrend candidates (--save N)
uv run app sets                                       # list definitions

# 3. Simulate
uv run app strategies                                 # what's available + parameter spaces
uv run app backtest ema-cross --set xbtusd-60m-backtest --params "fast=12,slow=48"

# 4. Optimize (grid or Optuna), with automatic robustness checks
uv run app optimize ema-cross --set xbtusd-60m-backtest --method grid --jobs 4
uv run app optimize ema-cross --set xbtusd-60m-backtest --method optuna --trials 200
```

`backtest` and `optimize` write a self-contained HTML report to `reports/` and open it
in your default browser (`--no-report` to skip). The optimizer re-runs its top-N
parameter sets on the sibling validation and downtrend datasets so in-sample winners
that fall apart out-of-sample are visible immediately.

### Deep history

Kraken's OHLC endpoint only serves the ~720 most recent candles. For serious backtests
either download Kraken's quarterly **OHLCVT CSV archives**
(<https://support.kraken.com/> → "Downloadable historical OHLCVT data") and
`app import-csv` them, or run `app fetch --full` once to rebuild history from raw
trades (rate-limited, resumable; hours for old pairs).

### Simulation model

Long-only spot: signals evaluated on bar close execute at the **next bar open**, with
taker fee (`APP_FEE_RATE`, default 0.25 %) plus slippage (`APP_SLIPPAGE_BPS`) charged
on every fill. Open positions are liquidated at the final close so metrics never carry
cost-free unrealised profit. Everything is polars expressions — a grid of thousands of
parameter combinations runs in seconds.

## Configuration

Copy `.env.example` to `.env` and adjust (`APP_` prefix, see `src/app/config.py`):
default pair/interval, data/report directories, fees, initial cash, and
`APP_REPORT_PLOTLYJS=inline` for fully offline reports.

## Development

```bash
uv run pytest -q                 # hermetic test suite (no network)
uv run ruff check --fix .        # lint + import order
uv run ruff format .             # format
uv run pyright                   # type check
make ci                          # lint + format-check + tests (matches CI)
make api-test                    # Bruno collection against the live Kraken API
```

**Pre-commit hooks:** `uv run pre-commit install -t pre-commit -t pre-push`

**VS Code tasks:** Terminal → Run Task (uv sync, tests, lint, format, type-check).

## Documentation

- Diagrams (SVG): [docs/assets/diagrams](docs/assets/diagrams) — rendered from Mermaid sources in [docs/diagrams](docs/diagrams) by CI.
- API collection: [bruno/](bruno/README.md) — exercises the Kraken endpoints the CLI consumes.

## For AI agents

See [CLAUDE.md](CLAUDE.md) / [AGENTS.md](AGENTS.md) for project conventions and commands.

## Disclaimer

This is a research/simulation tool. Backtest results are hypothetical, ignore market
impact and liquidity, and past performance does not predict future results. Nothing
here is financial advice; it places no orders and holds no API keys.
