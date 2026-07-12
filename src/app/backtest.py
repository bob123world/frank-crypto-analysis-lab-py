"""Vectorized long-only spot backtest engine built on polars.

Execution model
---------------
Signals are evaluated on each bar's close; the resulting position change is
executed at the *next* bar's open (no lookahead). Fees and slippage are applied
on every fill: buys at ``open * (1 + cost)``, sells at ``open * (1 - cost)``
where ``cost = fee_rate + slippage_bps / 10_000``. A position still open at the
end of the data is liquidated at the final close (with cost) so metrics never
carry unrealised, cost-free profit.

Everything is computed as polars expressions over the full frame — no Python
loop per bar — which is what makes large parameter sweeps cheap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import polars as pl

from .strategies import Strategy

MINUTES_PER_YEAR = 365 * 24 * 60


@dataclass
class BacktestResult:
    """Outcome of a single backtest run."""

    strategy: str
    params: dict[str, int | float]
    metrics: dict[str, float] = field(default_factory=dict)
    frame: pl.DataFrame = field(default_factory=pl.DataFrame)  # time, close, position, equity, drawdown
    trades: pl.DataFrame = field(default_factory=pl.DataFrame)  # entry/exit time+price, return_pct


def run(
    df: pl.DataFrame,
    strategy: Strategy,
    params: dict[str, int | float] | None = None,
    *,
    initial_cash: float = 10_000.0,
    fee_rate: float = 0.0025,
    slippage_bps: float = 5.0,
) -> BacktestResult:
    """Backtest ``strategy`` on OHLC candles ``df``.

    Args:
        df: Candles with at least time/open/high/low/close, ascending by time.
        strategy: Registered strategy providing entry/exit signals.
        params: Strategy parameters (merged over the strategy defaults).
        initial_cash: Starting cash for the equity curve.
        fee_rate: Proportional fee per fill (0.0025 = 0.25 %).
        slippage_bps: Additional cost per fill in basis points.

    Returns:
        A ``BacktestResult`` with metrics, the per-bar frame, and the trade list.
    """

    params = dict(params or {})
    if len(df) < 3:
        raise ValueError("Backtest needs at least 3 candles")

    cost = fee_rate + slippage_bps / 10_000
    sig = strategy.signals(df, **params)

    # Desired position after each bar's close: 1 from entry until exit (exit wins on ties).
    state = (
        pl.when(pl.col("exit")).then(0).when(pl.col("entry")).then(1).otherwise(None).forward_fill().fill_null(0)
    ).alias("state")
    # Position actually held during each bar (previous bar's decision, filled at this bar's open).
    frame = sig.with_columns(state).with_columns(pl.col("state").shift(1).fill_null(0).alias("position"))

    # Force liquidation on the final bar so the equity curve realises all costs.
    height = frame.height
    frame = frame.with_columns(
        pl.when(pl.arange(0, height) == height - 1).then(0).otherwise(pl.col("state")).alias("state")
    )

    prev_pos = pl.col("position")
    entering = (prev_pos == 1) & (prev_pos.shift(1).fill_null(0) == 0)
    exiting = (prev_pos == 0) & (prev_pos.shift(1).fill_null(0) == 1)
    final_bar = pl.arange(0, height) == height - 1
    # Final-bar liquidation: if still holding, sell at the close instead of next open.
    liquidating = final_bar & (prev_pos == 1) & (pl.col("state") == 0)

    buy_price = pl.col("open") * (1 + cost)
    sell_price = pl.col("open") * (1 - cost)
    close_prev = pl.col("close").shift(1)

    bar_return = (
        pl.when(liquidating & entering)
        .then(pl.col("close") * (1 - cost) / buy_price - 1)
        .when(liquidating)
        .then(pl.col("close") * (1 - cost) / close_prev - 1)
        .when(entering)
        .then(pl.col("close") / buy_price - 1)
        .when(exiting)
        .then(sell_price / close_prev - 1)
        .when(prev_pos == 1)
        .then(pl.col("close") / close_prev - 1)
        .otherwise(0.0)
        .fill_null(0.0)
        .alias("bar_return")
    )

    frame = frame.with_columns(bar_return).with_columns(
        (initial_cash * (1.0 + pl.col("bar_return")).cum_prod()).alias("equity")
    )
    frame = frame.with_columns((pl.col("equity") / pl.col("equity").cum_max() - 1).alias("drawdown"))

    trades = _extract_trades(frame, cost)
    metrics = _metrics(frame, trades, initial_cash)
    keep = [
        c
        for c in ("time", "open", "high", "low", "close", "position", "bar_return", "equity", "drawdown")
        if c in frame.columns
    ]
    return BacktestResult(
        strategy=strategy.name, params=params, metrics=metrics, frame=frame.select(keep), trades=trades
    )


def _extract_trades(frame: pl.DataFrame, cost: float) -> pl.DataFrame:
    """Pair entry and exit fills into a trade list with per-trade returns."""

    prev_pos = pl.col("position")
    entering = (prev_pos == 1) & (prev_pos.shift(1).fill_null(0) == 0)
    exiting = (prev_pos == 0) & (prev_pos.shift(1).fill_null(0) == 1)
    height = frame.height
    liquidating = (pl.arange(0, height) == height - 1) & (prev_pos == 1)

    marked = frame.with_columns(
        entering.alias("_enter"),
        (exiting | liquidating).alias("_exit"),
        # Normal exits fill at the open; end-of-data liquidation fills at the close.
        pl.when(liquidating)
        .then(pl.col("close") * (1 - cost))
        .otherwise(pl.col("open") * (1 - cost))
        .alias("_exit_price"),
    )

    entries = marked.filter(pl.col("_enter")).select(
        pl.col("time").alias("entry_time"),
        (pl.col("open") * (1 + cost)).alias("entry_price"),
    )
    exits = marked.filter(pl.col("_exit")).select(
        pl.col("time").alias("exit_time"),
        pl.col("_exit_price").alias("exit_price"),
    )

    n = min(entries.height, exits.height)
    trades = entries.head(n).hstack(exits.head(n))
    if trades.is_empty():
        return trades.with_columns(pl.lit(0.0).alias("return_pct")).head(0)
    return trades.with_columns(((pl.col("exit_price") / pl.col("entry_price") - 1) * 100).alias("return_pct"))


def _scalar(value: object, default: float = 0.0) -> float:
    """Coerce a polars aggregation result (loosely typed scalar) to float."""

    return float(value) if isinstance(value, int | float) else default


def _bars_per_year(frame: pl.DataFrame) -> float:
    """Infer annualisation factor from the median candle spacing."""

    spacing = frame["time"].diff().median()
    minutes = spacing.total_seconds() / 60 if isinstance(spacing, timedelta) else 60.0
    return MINUTES_PER_YEAR / max(minutes, 1e-9)


def _metrics(frame: pl.DataFrame, trades: pl.DataFrame, initial_cash: float) -> dict[str, float]:
    """Compute summary statistics for a finished run."""

    bars_per_year = _bars_per_year(frame)
    n_bars = frame.height
    equity_end = float(frame["equity"][-1])
    total_return = equity_end / initial_cash - 1

    returns = frame["bar_return"]
    mean_r = _scalar(returns.mean())
    std_r = _scalar(returns.std())
    downside = returns.filter(returns < 0)
    downside_std = _scalar(downside.std()) if downside.len() > 1 else 0.0

    years = n_bars / bars_per_year
    cagr = (1 + total_return) ** (1 / years) - 1 if years > 0 and total_return > -1 else -1.0
    sharpe = mean_r / std_r * math.sqrt(bars_per_year) if std_r > 0 else 0.0
    sortino = mean_r / downside_std * math.sqrt(bars_per_year) if downside_std > 0 else 0.0

    wins = trades.filter(pl.col("return_pct") > 0) if not trades.is_empty() else trades
    losses = trades.filter(pl.col("return_pct") <= 0) if not trades.is_empty() else trades
    gross_win = float(wins["return_pct"].sum()) if not trades.is_empty() else 0.0
    gross_loss = abs(float(losses["return_pct"].sum())) if not trades.is_empty() else 0.0

    first_close = float(frame["close"][0])
    last_close = float(frame["close"][-1])

    return {
        "total_return_pct": total_return * 100,
        "cagr_pct": cagr * 100,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown_pct": _scalar(frame["drawdown"].min()) * 100,
        "exposure_pct": _scalar(frame["position"].mean()) * 100,
        "n_trades": float(trades.height),
        "win_rate_pct": (wins.height / trades.height * 100) if trades.height else 0.0,
        "profit_factor": (gross_win / gross_loss) if gross_loss > 0 else (math.inf if gross_win > 0 else 0.0),
        "buy_hold_return_pct": (last_close / first_close - 1) * 100,
        "final_equity": equity_end,
        "n_bars": float(n_bars),
    }


def metrics_row(result: BacktestResult, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Flatten a result into a single dict row (for tabulation in polars/rich)."""

    row: dict[str, Any] = {"strategy": result.strategy, **result.params, **result.metrics}
    if extra:
        row.update(extra)
    return row
