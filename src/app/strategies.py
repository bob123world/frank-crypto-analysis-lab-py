"""Trading strategies: OHLC candles in, boolean entry/exit signals out.

A strategy is a function ``(df, **params) -> df`` that appends two boolean
columns, ``entry`` and ``exit``. The backtest engine turns those into a
long-only position (entry opens, exit closes; redundant signals are ignored).

Each strategy registers a parameter space used by the optimizer: ``IntParam``/
``FloatParam`` ranges expand to grid values and map to Optuna suggestions.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import polars as pl

from .indicators import atr, bollinger, cross_above, cross_below, ema, macd, rsi


@dataclass(frozen=True)
class IntParam:
    """Integer parameter range (inclusive bounds) with a grid step."""

    low: int
    high: int
    step: int = 1

    def grid(self) -> list[int | float]:
        """Values used by grid search."""

        return list(range(self.low, self.high + 1, self.step))


@dataclass(frozen=True)
class FloatParam:
    """Float parameter range (inclusive bounds) with a grid step."""

    low: float
    high: float
    step: float

    def grid(self) -> list[int | float]:
        """Values used by grid search."""

        values: list[int | float] = []
        v = self.low
        while v <= self.high + 1e-12:
            values.append(round(v, 10))
            v += self.step
        return values


ParamSpace = dict[str, IntParam | FloatParam]


@dataclass(frozen=True)
class Strategy:
    """A registered strategy: signal function, defaults, and parameter space."""

    name: str
    description: str
    fn: Callable[..., pl.DataFrame]
    defaults: dict[str, int | float]
    space: ParamSpace
    constraint: Callable[[dict[str, int | float]], bool] = field(default=lambda _: True)

    def signals(self, df: pl.DataFrame, **params: int | float) -> pl.DataFrame:
        """Return ``df`` with ``entry``/``exit`` columns for the given params."""

        merged = {**self.defaults, **params}
        if not self.constraint(merged):
            raise ValueError(f"Invalid params for {self.name}: {merged}")
        return self.fn(df, **merged)


def ema_cross(df: pl.DataFrame, *, fast: int, slow: int) -> pl.DataFrame:
    """Trend following: long while the fast EMA is above the slow EMA."""

    f, s = ema("close", int(fast)), ema("close", int(slow))
    return df.with_columns(
        cross_above(f, s).fill_null(False).alias("entry"),
        cross_below(f, s).fill_null(False).alias("exit"),
    )


def rsi_reversion(df: pl.DataFrame, *, period: int, buy_below: float, sell_above: float) -> pl.DataFrame:
    """Mean reversion: buy oversold (RSI < buy_below), sell overbought."""

    r = rsi("close", int(period))
    return df.with_columns(
        (r < buy_below).fill_null(False).alias("entry"),
        (r > sell_above).fill_null(False).alias("exit"),
    )


def macd_cross(df: pl.DataFrame, *, fast: int, slow: int, signal: int) -> pl.DataFrame:
    """Momentum: long while the MACD line is above its signal line."""

    macd_line, signal_line, _ = macd("close", int(fast), int(slow), int(signal))
    return df.with_columns(
        cross_above(macd_line, signal_line).fill_null(False).alias("entry"),
        cross_below(macd_line, signal_line).fill_null(False).alias("exit"),
    )


def bollinger_reversion(df: pl.DataFrame, *, period: int, num_std: float) -> pl.DataFrame:
    """Mean reversion: buy a close below the lower band, exit above the middle."""

    mid, _, lower = bollinger("close", int(period), float(num_std))
    return df.with_columns(
        (pl.col("close") < lower).fill_null(False).alias("entry"),
        (pl.col("close") > mid).fill_null(False).alias("exit"),
    )


def donchian_breakout(df: pl.DataFrame, *, entry_period: int, exit_period: int, atr_stop: float) -> pl.DataFrame:
    """Breakout: buy new N-bar highs, exit on M-bar lows or an ATR stop.

    The ATR stop exits when price falls ``atr_stop`` ATRs below the rolling
    high since the breakout channel (approximated by the entry channel top).
    """

    upper = pl.col("high").rolling_max(window_size=int(entry_period)).shift(1)
    lower = pl.col("low").rolling_min(window_size=int(exit_period)).shift(1)
    stop = upper - atr(14) * float(atr_stop)
    return df.with_columns(
        (pl.col("close") > upper).fill_null(False).alias("entry"),
        ((pl.col("close") < lower) | (pl.col("close") < stop)).fill_null(False).alias("exit"),
    )


STRATEGIES: dict[str, Strategy] = {
    "ema-cross": Strategy(
        name="ema-cross",
        description="Long while fast EMA > slow EMA",
        fn=ema_cross,
        defaults={"fast": 12, "slow": 26},
        space={"fast": IntParam(5, 30, 5), "slow": IntParam(20, 100, 10)},
        constraint=lambda p: p["fast"] < p["slow"],
    ),
    "rsi-reversion": Strategy(
        name="rsi-reversion",
        description="Buy RSI oversold, sell overbought",
        fn=rsi_reversion,
        defaults={"period": 14, "buy_below": 30.0, "sell_above": 70.0},
        space={
            "period": IntParam(7, 28, 7),
            "buy_below": FloatParam(20.0, 40.0, 5.0),
            "sell_above": FloatParam(60.0, 80.0, 5.0),
        },
        constraint=lambda p: p["buy_below"] < p["sell_above"],
    ),
    "macd-cross": Strategy(
        name="macd-cross",
        description="Long while MACD line > signal line",
        fn=macd_cross,
        defaults={"fast": 12, "slow": 26, "signal": 9},
        space={"fast": IntParam(6, 18, 3), "slow": IntParam(20, 40, 5), "signal": IntParam(5, 13, 2)},
        constraint=lambda p: p["fast"] < p["slow"],
    ),
    "bollinger-reversion": Strategy(
        name="bollinger-reversion",
        description="Buy below lower Bollinger band, exit above the middle",
        fn=bollinger_reversion,
        defaults={"period": 20, "num_std": 2.0},
        space={"period": IntParam(10, 40, 5), "num_std": FloatParam(1.5, 3.0, 0.5)},
    ),
    "donchian-breakout": Strategy(
        name="donchian-breakout",
        description="Buy N-bar highs, exit on M-bar lows or ATR stop",
        fn=donchian_breakout,
        defaults={"entry_period": 20, "exit_period": 10, "atr_stop": 3.0},
        space={
            "entry_period": IntParam(10, 60, 10),
            "exit_period": IntParam(5, 30, 5),
            "atr_stop": FloatParam(1.0, 5.0, 1.0),
        },
        constraint=lambda p: p["exit_period"] <= p["entry_period"],
    ),
}


def get_strategy(name: str) -> Strategy:
    """Look up a registered strategy by name.

    Raises:
        KeyError: With the list of known names when ``name`` is unknown.
    """

    if name not in STRATEGIES:
        raise KeyError(f"Unknown strategy {name!r}; available: {', '.join(sorted(STRATEGIES))}")
    return STRATEGIES[name]
