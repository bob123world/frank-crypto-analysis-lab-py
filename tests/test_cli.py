"""CLI smoke tests via typer's CliRunner (no network, isolated data dir)."""

from pathlib import Path

import polars as pl
import pytest
from typer.testing import CliRunner

from app import data
from app.cli import _parse_params, _parse_space, app
from app.config import settings
from app.strategies import FloatParam, IntParam

runner = CliRunner()


@pytest.fixture
def workspace(tmp_path: Path, ohlc_frame: pl.DataFrame, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point settings at an isolated data/reports dir seeded with one series."""

    monkeypatch.setenv("COLUMNS", "250")  # keep rich tables from truncating cell text
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "reports_dir", tmp_path / "reports")
    monkeypatch.setattr(settings, "default_pair", "XBTUSD")
    monkeypatch.setattr(settings, "default_interval", 60)
    data.save_ohlc(settings.data_dir, "XBTUSD", 60, ohlc_frame)
    return tmp_path


def test_parse_params() -> None:
    assert _parse_params("fast=10,slow=50") == {"fast": 10, "slow": 50}
    assert _parse_params("num_std=2.5") == {"num_std": 2.5}
    assert _parse_params(None) == {}
    with pytest.raises(Exception, match="key=value"):
        _parse_params("oops")


def test_parse_space() -> None:
    space = _parse_space(
        '{"fast": [5, 10], "slow": {"low": 20, "high": 40, "step": 10}, "k": {"low": 1.0, "high": 2.0, "step": 0.5}}'
    )
    assert space is not None
    assert space["fast"] == [5, 10]
    assert space["slow"] == IntParam(20, 40, 10)
    assert space["k"] == FloatParam(1.0, 2.0, 0.5)


def test_data_summary_empty_and_seeded(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = runner.invoke(app, ["data"])
    assert result.exit_code == 0
    assert "XBTUSD" in result.output

    monkeypatch.setattr(settings, "data_dir", workspace / "elsewhere")
    result = runner.invoke(app, ["data"])
    assert result.exit_code == 0
    assert "No local data" in result.output


def test_strategies_listing() -> None:
    result = runner.invoke(app, ["strategies"])
    assert result.exit_code == 0
    assert "ema-cross" in result.output
    assert "donchian-breakout" in result.output


def test_make_sets_then_list_and_backtest(workspace: Path) -> None:
    result = runner.invoke(app, ["make-sets", "--downtrend-days", "3"])
    assert result.exit_code == 0, result.output
    assert "xbtusd-60m-backtest" in result.output

    result = runner.invoke(app, ["sets"])
    assert result.exit_code == 0
    assert "validation" in result.output
    assert "downtrend" in result.output

    result = runner.invoke(
        app, ["backtest", "ema-cross", "--set", "xbtusd-60m-backtest", "--params", "fast=5,slow=20", "--no-report"]
    )
    assert result.exit_code == 0, result.output
    assert "total_return_pct" in result.output


def test_backtest_on_full_series_with_report(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import webbrowser

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))

    result = runner.invoke(app, ["backtest", "ema-cross", "--report"])
    assert result.exit_code == 0, result.output
    reports = list((workspace / "reports").glob("backtest-*.html"))
    assert len(reports) == 1
    assert opened  # report was opened in the browser
    assert "plotly" in reports[0].read_text(encoding="utf-8")


def test_find_downtrends_and_save(workspace: Path) -> None:
    result = runner.invoke(
        app, ["find-downtrends", "--window-days", "3", "--top", "2", "--save", "1", "--name", "dt-test"]
    )
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["sets"])
    assert "dt-test" in result.output


def test_optimize_grid_with_robustness_check(workspace: Path) -> None:
    result = runner.invoke(app, ["make-sets", "--downtrend-days", "3"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(
        app,
        [
            "optimize",
            "ema-cross",
            "--set",
            "xbtusd-60m-backtest",
            "--space",
            '{"fast": [5, 10], "slow": [20, 30]}',
            "--top",
            "2",
            "--no-report",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Robustness across datasets" in result.output
    assert "xbtusd-60m-validation" in result.output


def test_unknown_strategy_fails_cleanly(workspace: Path) -> None:
    result = runner.invoke(app, ["backtest", "nope", "--no-report"])
    assert result.exit_code != 0
