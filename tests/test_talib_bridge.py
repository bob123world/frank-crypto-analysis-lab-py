"""Optional TA-Lib bridge — skipped when the extra is not installed."""

import polars as pl
import pytest

from app import talib_bridge

pytestmark = pytest.mark.skipif(not talib_bridge.available(), reason="ta-lib extra not installed")


def test_apply_single_output_matches_native_sma(ohlc_frame: pl.DataFrame) -> None:
    from app.indicators import sma

    out = talib_bridge.apply(ohlc_frame, "SMA", "close", timeperiod=10)
    native = ohlc_frame.with_columns(sma("close", 10).alias("native"))

    got = out["sma"].fill_nan(None).drop_nulls().to_list()  # TA-Lib pads warmup with NaN, polars with null
    want = native["native"].drop_nulls().to_list()
    assert len(got) == len(want)
    for g, w in zip(got, want, strict=True):
        assert g == pytest.approx(w)


def test_apply_multi_output_gets_prefixed_columns(ohlc_frame: pl.DataFrame) -> None:
    out = talib_bridge.apply(ohlc_frame, "MACD", "close", fastperiod=12, slowperiod=26, signalperiod=9)
    assert {"macd_macd", "macd_macdsignal", "macd_macdhist"} <= set(out.columns)


def test_apply_uses_declared_ohlc_inputs(ohlc_frame: pl.DataFrame) -> None:
    out = talib_bridge.apply(ohlc_frame, "ATR", timeperiod=14)
    assert "atr" in out.columns
    assert out["atr"].drop_nulls().len() > 0


def test_functions_listing() -> None:
    names = talib_bridge.functions()
    assert "RSI" in names
    assert "ADX" in names
