"""Backtest engine accounting checks on hand-verifiable scenarios."""

import math
from datetime import UTC, datetime, timedelta

import polars as pl
import pytest

from app import backtest
from app.strategies import Strategy


def _candles(opens: list[float], closes: list[float]) -> pl.DataFrame:
    start = datetime(2024, 1, 1, tzinfo=UTC)
    return pl.DataFrame(
        {
            "time": [start + timedelta(hours=i) for i in range(len(opens))],
            "open": opens,
            "high": [max(o, c) * 1.01 for o, c in zip(opens, closes, strict=True)],
            "low": [min(o, c) * 0.99 for o, c in zip(opens, closes, strict=True)],
            "close": closes,
        }
    )


def _fixed_signal_strategy(entry_bars: set[int], exit_bars: set[int]) -> Strategy:
    """Strategy emitting signals at fixed bar indices — for exact accounting tests."""

    def fn(df: pl.DataFrame) -> pl.DataFrame:
        n = df.height
        return df.with_columns(
            pl.Series("entry", [i in entry_bars for i in range(n)]),
            pl.Series("exit", [i in exit_bars for i in range(n)]),
        )

    return Strategy(name="fixed", description="test", fn=fn, defaults={}, space={})


def test_single_trade_equity_is_exact_without_costs() -> None:
    opens = [100.0, 100, 100, 110, 120, 130, 140, 150, 150, 150]
    closes = [100.0, 100, 105, 115, 125, 135, 145, 150, 150, 150]
    df = _candles(opens, closes)
    # Signal at bar 2 close -> buy at bar 3 open (110); exit signal at bar 5 -> sell at bar 6 open (140).
    strategy = _fixed_signal_strategy({2}, {5})
    result = backtest.run(df, strategy, initial_cash=1000.0, fee_rate=0.0, slippage_bps=0.0)

    assert result.metrics["n_trades"] == 1
    expected_equity = 1000.0 * 140 / 110
    assert math.isclose(result.metrics["final_equity"], expected_equity, rel_tol=1e-9)
    assert math.isclose(result.trades["entry_price"][0], 110.0)
    assert math.isclose(result.trades["exit_price"][0], 140.0)


def test_fees_and_slippage_reduce_equity_on_both_fills() -> None:
    opens = [100.0, 100, 100, 110, 120, 130, 140, 150, 150, 150]
    closes = [100.0, 100, 105, 115, 125, 135, 145, 150, 150, 150]
    df = _candles(opens, closes)
    fee, slip = 0.0025, 5.0
    cost = fee + slip / 10_000
    result = backtest.run(df, _fixed_signal_strategy({2}, {5}), initial_cash=1000.0, fee_rate=fee, slippage_bps=slip)

    expected = 1000.0 * (140 * (1 - cost)) / (110 * (1 + cost))
    assert math.isclose(result.metrics["final_equity"], expected, rel_tol=1e-9)


def test_open_position_is_liquidated_at_final_close() -> None:
    opens = [100.0, 100, 100, 110, 120, 130]
    closes = [100.0, 100, 105, 115, 125, 128]
    df = _candles(opens, closes)
    # Entry signal at bar 2, never exits -> liquidated at last close (128).
    result = backtest.run(df, _fixed_signal_strategy({2}, set()), initial_cash=1000.0, fee_rate=0.0, slippage_bps=0.0)

    assert result.metrics["n_trades"] == 1
    assert math.isclose(result.metrics["final_equity"], 1000.0 * 128 / 110, rel_tol=1e-9)
    assert math.isclose(result.trades["exit_price"][0], 128.0)


def test_no_signals_means_flat_equity_and_zero_trades() -> None:
    opens = [100.0] * 6
    closes = [100.0, 90, 80, 70, 60, 50]
    df = _candles(opens, closes)
    result = backtest.run(df, _fixed_signal_strategy(set(), set()), initial_cash=1000.0)

    assert result.metrics["n_trades"] == 0
    assert math.isclose(result.metrics["final_equity"], 1000.0)
    assert result.metrics["exposure_pct"] == 0.0
    assert math.isclose(result.metrics["buy_hold_return_pct"], -50.0)


def test_exit_wins_when_entry_and_exit_fire_together() -> None:
    opens = [100.0] * 8
    closes = [100.0] * 8
    df = _candles(opens, closes)
    result = backtest.run(df, _fixed_signal_strategy({2, 3}, {3}), initial_cash=1000.0, fee_rate=0.0, slippage_bps=0.0)
    # Entry at 2 -> in position bar 3; exit signal at 3 closes it; simultaneous entry ignored.
    assert result.metrics["n_trades"] == 1


def test_drawdown_and_win_rate() -> None:
    opens = [100.0, 100, 100, 100, 100, 100, 100, 100, 100, 100]
    closes = [100.0, 100, 100, 80, 100, 100, 100, 120, 120, 120]
    df = _candles(opens, closes)
    # Trade 1: buy bar 3 open (100), forced down to close 80 -> recovers; exit bar 5 open (100): flat trade.
    # Trade 2: buy bar 7 open (100) -> liquidated at 120: win.
    result = backtest.run(df, _fixed_signal_strategy({2, 6}, {4}), initial_cash=1000.0, fee_rate=0.0, slippage_bps=0.0)

    assert result.metrics["n_trades"] == 2
    assert result.metrics["win_rate_pct"] == 50.0
    assert math.isclose(result.metrics["max_drawdown_pct"], -20.0, rel_tol=1e-9)
    assert math.isclose(result.metrics["final_equity"], 1200.0, rel_tol=1e-9)


def test_registered_strategies_run_end_to_end(ohlc_frame: pl.DataFrame) -> None:
    from app.strategies import STRATEGIES

    for strategy in STRATEGIES.values():
        result = backtest.run(ohlc_frame, strategy)
        assert set(result.metrics) >= {"total_return_pct", "sharpe", "max_drawdown_pct", "n_trades"}
        assert result.frame.height == ohlc_frame.height


def test_too_short_series_is_rejected() -> None:
    df = _candles([100.0, 100], [100.0, 100])
    with pytest.raises(ValueError, match="at least 3"):
        backtest.run(df, _fixed_signal_strategy(set(), set()))
