"""Data store: CSV import, merge/dedupe, trades aggregation."""

import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from app import data

CSV_ROWS = """1704067200,42000.0,42500.0,41800.0,42300.0,12.5,340
1704070800,42300.0,42800.0,42100.0,42700.0,9.1,290
1704074400,42700.0,43000.0,42500.0,42900.0,7.8,250
"""


def test_import_csv_roundtrip(tmp_path: Path) -> None:
    csv = tmp_path / "XBTUSD_60.csv"
    csv.write_text(CSV_ROWS, encoding="utf-8")

    total = data.import_csv(tmp_path, csv, "XBTUSD", 60)
    assert total == 3

    df = data.load_ohlc(tmp_path, "XBTUSD", 60)
    assert df.columns == ["time", "open", "high", "low", "close", "vwap", "volume", "trades"]
    assert df["time"][0] == datetime(2024, 1, 1, tzinfo=UTC)
    assert df["close"].to_list() == [42300.0, 42700.0, 42900.0]
    assert df["vwap"].is_null().all()  # bulk CSVs carry no vwap


def test_import_zip_selects_right_member(tmp_path: Path) -> None:
    archive = tmp_path / "Kraken_OHLCVT.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("XBTUSD_60.csv", CSV_ROWS)
        z.writestr("ETHUSD_60.csv", CSV_ROWS.replace("42000", "2000"))

    total = data.import_csv(tmp_path, archive, "XBTUSD", 60)
    assert total == 3

    with pytest.raises(FileNotFoundError, match=r"SOLUSD_60\.csv"):
        data.import_csv(tmp_path, archive, "SOLUSD", 60)


def test_save_ohlc_merges_and_newer_rows_win(tmp_path: Path) -> None:
    start = datetime(2024, 1, 1, tzinfo=UTC)

    def frame(offset_hours: int, close: float, n: int = 3) -> pl.DataFrame:
        return pl.DataFrame(
            {
                "time": [start + timedelta(hours=offset_hours + i) for i in range(n)],
                "open": [close] * n,
                "high": [close] * n,
                "low": [close] * n,
                "close": [close] * n,
                "vwap": [close] * n,
                "volume": [1.0] * n,
                "trades": [1] * n,
            }
        )

    data.save_ohlc(tmp_path, "XBTUSD", 60, frame(0, 100.0))
    data.save_ohlc(tmp_path, "XBTUSD", 60, frame(2, 200.0))  # overlaps at hour 2

    df = data.load_ohlc(tmp_path, "XBTUSD", 60)
    assert df.height == 5  # 0,1,2,3,4 — overlap deduplicated
    assert df.filter(pl.col("time") == start + timedelta(hours=2))["close"][0] == 200.0  # newer wins


def test_load_missing_series_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="No local data"):
        data.load_ohlc(tmp_path, "XBTUSD", 60)


def test_trades_to_ohlc_aggregates_candles() -> None:
    base = datetime(2024, 1, 1, tzinfo=UTC)
    trades = pl.DataFrame(
        {
            "time": [
                base + timedelta(minutes=1),
                base + timedelta(minutes=20),
                base + timedelta(minutes=45),
                base + timedelta(minutes=61),  # second candle
            ],
            "price": [100.0, 110.0, 95.0, 105.0],
            "volume": [1.0, 2.0, 1.0, 3.0],
            "side": ["b", "s", "b", "b"],
        }
    )
    candles = data.trades_to_ohlc(trades, 60)
    assert candles.height == 2
    first = candles.row(0, named=True)
    assert first["open"] == 100.0
    assert first["high"] == 110.0
    assert first["low"] == 95.0
    assert first["close"] == 95.0
    assert first["volume"] == 4.0
    assert first["trades"] == 3
    assert first["vwap"] == pytest.approx((100 * 1 + 110 * 2 + 95 * 1) / 4)


def test_summary_lists_series(tmp_path: Path) -> None:
    assert data.summary(tmp_path).is_empty()
    csv = tmp_path / "XBTUSD_60.csv"
    csv.write_text(CSV_ROWS, encoding="utf-8")
    data.import_csv(tmp_path, csv, "XBTUSD", 60)

    frame = data.summary(tmp_path)
    row = frame.row(0, named=True)
    assert row["pair"] == "XBTUSD"
    assert row["interval"] == 60
    assert row["candles"] == 3
