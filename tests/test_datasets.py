"""Dataset splitting, downtrend scanning, and registry persistence."""

import itertools
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from app import data, datasets


def _store(tmp_path: Path, ohlc_frame: pl.DataFrame) -> None:
    data.save_ohlc(tmp_path, "XBTUSD", 60, ohlc_frame)


def test_chronological_split_covers_series_without_overlap(ohlc_frame: pl.DataFrame) -> None:
    backtest_set, validation_set = datasets.chronological_split(ohlc_frame, "XBTUSD", 60, backtest_frac=0.7)

    assert backtest_set.kind == "backtest"
    assert validation_set.kind == "validation"
    assert backtest_set.start == ohlc_frame["time"][0].isoformat()
    assert validation_set.end == ohlc_frame["time"][-1].isoformat()
    # Validation starts strictly after the backtest set ends.
    assert datetime.fromisoformat(validation_set.start) > datetime.fromisoformat(backtest_set.end)


def test_split_loads_expected_row_counts(tmp_path: Path, ohlc_frame: pl.DataFrame) -> None:
    _store(tmp_path, ohlc_frame)
    backtest_set, validation_set = datasets.chronological_split(ohlc_frame, "XBTUSD", 60, backtest_frac=0.7)

    n_backtest = backtest_set.load(tmp_path).height
    n_validation = validation_set.load(tmp_path).height
    assert n_backtest + n_validation == ohlc_frame.height
    assert n_backtest == int(ohlc_frame.height * 0.7)


def test_split_rejects_extreme_fractions(ohlc_frame: pl.DataFrame) -> None:
    with pytest.raises(ValueError, match="backtest_frac"):
        datasets.chronological_split(ohlc_frame, "XBTUSD", 60, backtest_frac=0.99)


def test_find_downtrends_targets_the_falling_regime(ohlc_frame: pl.DataFrame) -> None:
    # The fixture falls between bars 100 and 199 (hours 100-199).
    windows = datasets.find_downtrends(ohlc_frame, window_days=3, top_n=3)

    assert not windows.is_empty()
    worst = windows.row(0, named=True)
    assert worst["return_pct"] < 0
    fall_start = datetime(2024, 1, 1, tzinfo=UTC).timestamp() + 90 * 3600
    fall_end = fall_start + 120 * 3600
    assert fall_start <= worst["start"].timestamp() <= fall_end

    # Windows must not overlap.
    rows = windows.sort("start").to_dicts()
    for a, b in itertools.pairwise(rows):
        assert a["end"] < b["start"]


def test_find_downtrends_rejects_short_series(ohlc_frame: pl.DataFrame) -> None:
    with pytest.raises(ValueError, match="shorter than one"):
        datasets.find_downtrends(ohlc_frame.head(10), window_days=3)


def test_registry_roundtrip_and_overwrite_guard(tmp_path: Path, ohlc_frame: pl.DataFrame) -> None:
    _store(tmp_path, ohlc_frame)
    backtest_set, _ = datasets.chronological_split(ohlc_frame, "XBTUSD", 60)

    datasets.save(tmp_path, backtest_set)
    loaded = datasets.get(tmp_path, backtest_set.name)
    assert loaded == backtest_set

    with pytest.raises(FileExistsError):
        datasets.save(tmp_path, backtest_set)
    datasets.save(tmp_path, backtest_set, overwrite=True)  # no error

    datasets.delete(tmp_path, backtest_set.name)
    with pytest.raises(KeyError, match="Unknown dataset"):
        datasets.get(tmp_path, backtest_set.name)


def test_get_unknown_dataset_lists_available(tmp_path: Path) -> None:
    with pytest.raises(KeyError, match="none defined"):
        datasets.get(tmp_path, "nope")


def test_dataset_from_window_names_and_bounds() -> None:
    start = datetime(2024, 3, 1, tzinfo=UTC)
    end = datetime(2024, 5, 1, tzinfo=UTC)
    ds = datasets.dataset_from_window("XBTUSD", 60, start, end)
    assert ds.kind == "downtrend"
    assert ds.name == "xbtusd-60m-downtrend-2024-03-01"
    assert ds.start == start.isoformat()
