"""Indicator correctness against hand-computed reference values."""

import math

import polars as pl

from app import indicators


def _series(values: list[float]) -> pl.DataFrame:
    return pl.DataFrame({"close": values})


def test_sma_matches_manual_mean() -> None:
    df = _series([1, 2, 3, 4, 5]).with_columns(indicators.sma("close", 3).alias("sma"))
    assert df["sma"].to_list()[:2] == [None, None]
    assert df["sma"].to_list()[2:] == [2.0, 3.0, 4.0]


def test_ema_matches_recursive_definition() -> None:
    values = [10.0, 11.0, 12.0, 11.5, 13.0]
    period = 3
    alpha = 2 / (period + 1)
    expected = [values[0]]
    for v in values[1:]:
        expected.append(alpha * v + (1 - alpha) * expected[-1])

    df = _series(values).with_columns(indicators.ema("close", period).alias("ema"))
    for got, want in zip(df["ema"].to_list(), expected, strict=True):
        assert math.isclose(got, want, rel_tol=1e-12)


def test_rsi_is_100_when_only_gains_and_low_when_falling() -> None:
    rising = _series([float(i) for i in range(1, 30)]).with_columns(indicators.rsi("close", 14))
    assert math.isclose(rising["rsi"][-1], 100.0)

    falling = _series([float(30 - i) for i in range(29)]).with_columns(indicators.rsi("close", 14))
    assert falling["rsi"][-1] < 1.0


def test_rsi_wilder_reference_value() -> None:
    # Alternating +2/-1 moves: average gain converges to 2*share of up moves.
    values = [100.0]
    for i in range(50):
        values.append(values[-1] + (2.0 if i % 2 == 0 else -1.0))
    df = _series(values).with_columns(indicators.rsi("close", 14))
    # Manual Wilder smoothing.
    gains = [max(values[i + 1] - values[i], 0.0) for i in range(len(values) - 1)]
    losses = [max(values[i] - values[i + 1], 0.0) for i in range(len(values) - 1)]
    alpha = 1 / 14
    avg_g, avg_l = gains[0], losses[0]
    for g, loss in zip(gains[1:], losses[1:], strict=True):
        avg_g = alpha * g + (1 - alpha) * avg_g
        avg_l = alpha * loss + (1 - alpha) * avg_l
    expected = 100 - 100 / (1 + avg_g / avg_l)
    assert math.isclose(df["rsi"][-1], expected, rel_tol=1e-9)


def test_macd_histogram_is_line_minus_signal() -> None:
    values = [100 + 10 * math.sin(i / 5) for i in range(120)]
    line, signal, hist = indicators.macd("close", 12, 26, 9)
    df = _series(values).with_columns(line, signal, hist)
    for row in df.tail(50).iter_rows(named=True):
        assert math.isclose(row["macd_hist"], row["macd"] - row["macd_signal"], rel_tol=1e-12)


def test_bollinger_band_width_is_2k_std() -> None:
    values = [float(v) for v in (1, 3, 2, 5, 4, 6, 5, 8, 7, 9, 8, 11)]
    mid, upper, lower = indicators.bollinger("close", 5, 2.0)
    df = _series(values).with_columns(mid, upper, lower, pl.col("close").rolling_std(5).alias("std"))
    last = df.row(-1, named=True)
    assert math.isclose(last["bb_upper"] - last["bb_lower"], 4 * last["std"], rel_tol=1e-12)
    assert math.isclose(last["bb_mid"], (last["bb_upper"] + last["bb_lower"]) / 2, rel_tol=1e-12)


def test_true_range_uses_previous_close_gaps() -> None:
    df = pl.DataFrame(
        {
            "high": [10.0, 12.0, 11.0],
            "low": [9.0, 11.0, 8.0],
            "close": [9.5, 11.5, 9.0],
        }
    ).with_columns(indicators.true_range().alias("tr"))
    # Bar 1: max(12-11, |12-9.5|, |11-9.5|) = 2.5 (gap up from prev close).
    assert df["tr"][1] == 2.5
    # Bar 2: max(11-8, |11-11.5|, |8-11.5|) = 3.5.
    assert df["tr"][2] == 3.5


def test_cross_above_and_below_fire_on_single_bar() -> None:
    df = pl.DataFrame({"a": [1.0, 2.0, 3.0, 2.0, 1.0], "b": [2.0, 2.0, 2.0, 2.0, 2.0]})
    df = df.with_columns(
        indicators.cross_above(pl.col("a"), pl.col("b")).alias("up"),
        indicators.cross_below(pl.col("a"), pl.col("b")).alias("down"),
    )
    # Row 0 has no previous bar: null unless the comparison already fails (Kleene AND).
    assert df["up"].to_list() == [False, False, True, False, False]
    assert df["down"].to_list() == [None, False, False, False, True]


def test_stochastic_k_bounds() -> None:
    df = pl.DataFrame(
        {
            "high": [10.0, 11, 12, 13, 14, 15],
            "low": [9.0, 10, 11, 12, 13, 14],
            "close": [10.0, 11, 12, 13, 14, 15],
        }
    ).with_columns(indicators.stochastic_k(3))
    valid = df["stoch_k"].drop_nulls()
    assert ((valid >= 0) & (valid <= 100)).all()
