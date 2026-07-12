"""Technical indicators as pure polars expressions.

These run inside polars' query engine (parallel, no numpy round-trips), which
keeps the optimizer's hot loop fast. Each function returns a ``pl.Expr`` (or a
tuple of them) so strategies can compose indicators inside a single
``with_columns`` call. For indicators not covered here, see
``talib_bridge.apply`` (optional TA-Lib dependency).
"""

from __future__ import annotations

import polars as pl


def sma(col: str, period: int) -> pl.Expr:
    """Simple moving average over ``period`` bars."""

    return pl.col(col).rolling_mean(window_size=period)


def ema(col: str, period: int) -> pl.Expr:
    """Exponential moving average with span ``period`` (classic 2/(n+1) alpha)."""

    return pl.col(col).ewm_mean(span=period, adjust=False)


def rsi(col: str, period: int = 14) -> pl.Expr:
    """Relative Strength Index using Wilder's smoothing.

    Matches the conventional definition (and TA-Lib's RSI): average gains and
    losses are smoothed with alpha = 1/period.
    """

    delta = pl.col(col).diff()
    gain = delta.clip(lower_bound=0).ewm_mean(alpha=1 / period, adjust=False)
    loss = (-delta).clip(lower_bound=0).ewm_mean(alpha=1 / period, adjust=False)
    return (100 - 100 / (1 + gain / loss)).alias("rsi")


def macd(col: str, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[pl.Expr, pl.Expr, pl.Expr]:
    """MACD line, signal line and histogram.

    Returns:
        Tuple of expressions aliased ``macd``, ``macd_signal``, ``macd_hist``.
    """

    macd_line = (ema(col, fast) - ema(col, slow)).alias("macd")
    signal_line = macd_line.ewm_mean(span=signal, adjust=False).alias("macd_signal")
    histogram = (macd_line - signal_line).alias("macd_hist")
    return macd_line, signal_line, histogram


def bollinger(col: str, period: int = 20, num_std: float = 2.0) -> tuple[pl.Expr, pl.Expr, pl.Expr]:
    """Bollinger bands.

    Returns:
        Tuple of expressions aliased ``bb_mid``, ``bb_upper``, ``bb_lower``.
    """

    mid = sma(col, period).alias("bb_mid")
    std = pl.col(col).rolling_std(window_size=period)
    upper = (sma(col, period) + num_std * std).alias("bb_upper")
    lower = (sma(col, period) - num_std * std).alias("bb_lower")
    return mid, upper, lower


def true_range(high: str = "high", low: str = "low", close: str = "close") -> pl.Expr:
    """True range: max of (H-L, |H-prev C|, |L-prev C|)."""

    prev_close = pl.col(close).shift(1)
    return pl.max_horizontal(
        pl.col(high) - pl.col(low),
        (pl.col(high) - prev_close).abs(),
        (pl.col(low) - prev_close).abs(),
    )


def atr(period: int = 14, high: str = "high", low: str = "low", close: str = "close") -> pl.Expr:
    """Average True Range with Wilder's smoothing."""

    return true_range(high, low, close).ewm_mean(alpha=1 / period, adjust=False).alias("atr")


def roc(col: str, period: int = 10) -> pl.Expr:
    """Rate of change over ``period`` bars, in percent."""

    return (pl.col(col) / pl.col(col).shift(period) - 1).alias("roc") * 100


def stochastic_k(period: int = 14, high: str = "high", low: str = "low", close: str = "close") -> pl.Expr:
    """Stochastic oscillator %K (fast)."""

    lowest = pl.col(low).rolling_min(window_size=period)
    highest = pl.col(high).rolling_max(window_size=period)
    return (100 * (pl.col(close) - lowest) / (highest - lowest)).alias("stoch_k")


def cross_above(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """True on the bar where ``a`` crosses from <= to > ``b``."""

    return (a > b) & (a.shift(1) <= b.shift(1))


def cross_below(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """True on the bar where ``a`` crosses from >= to < ``b``."""

    return (a < b) & (a.shift(1) >= b.shift(1))
