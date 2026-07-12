"""HTML report generation (no browser, no network)."""

from pathlib import Path

import polars as pl

from app import backtest, optimize, report
from app.strategies import IntParam, get_strategy

SPACE: optimize.GridSpace = {"fast": IntParam(5, 10, 5), "slow": [20, 30]}


def test_backtest_report_is_selfcontained_html(tmp_path: Path, ohlc_frame: pl.DataFrame) -> None:
    strategy = get_strategy("ema-cross")
    result = backtest.run(ohlc_frame, strategy, {"fast": 5, "slow": 20})

    out = report.backtest_report(
        result,
        title="Test backtest",
        out_path=tmp_path / "bt.html",
        plotlyjs="inline",
        open_browser=False,
    )

    text = out.read_text(encoding="utf-8")
    assert text.startswith("<!doctype html>")
    assert "Test backtest" in text
    assert "Total return %" in text
    assert "plotly" in text
    assert 'src="https://cdn.plot.ly' not in text  # inline mode embeds the library instead of linking it


def test_optimization_report_with_heatmap_and_evaluations(tmp_path: Path, ohlc_frame: pl.DataFrame) -> None:
    strategy = get_strategy("ema-cross")
    results = optimize.grid_search(ohlc_frame, strategy, space=SPACE)
    evaluations = (
        results.head(2)
        .with_row_index("rank", offset=1)
        .with_columns(pl.lit("val-set").alias("dataset"), pl.lit("validation").alias("kind"))
    )

    out = report.optimization_report(
        results,
        strategy,
        metric="sharpe",
        title="Test optimization",
        out_path=tmp_path / "opt.html",
        evaluations=evaluations,
        plotlyjs="cdn",
        open_browser=False,
    )

    text = out.read_text(encoding="utf-8")
    assert "Parameter landscape" in text
    assert "Robustness" in text
    assert 'src="https://cdn.plot.ly' in text  # cdn mode links the library instead of embedding
