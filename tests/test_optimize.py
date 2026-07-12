"""Grid and Optuna optimization over strategy parameter spaces."""

from pathlib import Path

import polars as pl
import pytest

from app import data, datasets, optimize
from app.strategies import FloatParam, IntParam, Strategy, get_strategy

SMALL_SPACE: optimize.GridSpace = {"fast": IntParam(5, 15, 5), "slow": IntParam(20, 40, 10)}


def test_expand_grid_applies_constraint() -> None:
    strategy = get_strategy("ema-cross")
    combos = optimize.expand_grid(strategy, SMALL_SPACE)
    assert len(combos) == 9  # 3 fast x 3 slow, all satisfy fast < slow
    assert all(c["fast"] < c["slow"] for c in combos)

    tight = optimize.expand_grid(strategy, {"fast": IntParam(30, 50, 10), "slow": [25, 35]})
    # Only combos with fast < slow survive: (30,35).
    assert tight == [{"fast": 30, "slow": 35}]


def test_float_param_grid_is_inclusive() -> None:
    assert FloatParam(1.0, 2.0, 0.5).grid() == [1.0, 1.5, 2.0]
    assert IntParam(5, 15, 5).grid() == [5, 10, 15]


def test_grid_search_returns_all_metrics_sorted(ohlc_frame: pl.DataFrame) -> None:
    strategy = get_strategy("ema-cross")
    results = optimize.grid_search(ohlc_frame, strategy, space=SMALL_SPACE, metric="sharpe")

    assert results.height == 9
    assert {"fast", "slow", "sharpe", "total_return_pct", "max_drawdown_pct"} <= set(results.columns)
    sharpe = results["sharpe"].to_list()
    assert sharpe == sorted(sharpe, reverse=True)


def test_grid_search_parallel_matches_serial(ohlc_frame: pl.DataFrame) -> None:
    strategy = get_strategy("ema-cross")
    serial = optimize.grid_search(ohlc_frame, strategy, space=SMALL_SPACE, jobs=1)
    parallel = optimize.grid_search(ohlc_frame, strategy, space=SMALL_SPACE, jobs=2)
    assert serial.sort("fast", "slow").equals(parallel.sort("fast", "slow"))


def test_empty_space_raises() -> None:
    strategy = get_strategy("ema-cross")
    with pytest.raises(ValueError, match="empty"):
        optimize.grid_search(pl.DataFrame(), strategy, space={"fast": [50], "slow": [20]})


def test_optuna_search_respects_space_and_sorts(ohlc_frame: pl.DataFrame) -> None:
    strategy = get_strategy("ema-cross")
    results = optimize.optuna_search(ohlc_frame, strategy, n_trials=15, metric="sharpe", seed=7)

    assert not results.is_empty()
    assert results["fast"].max() <= strategy.space["fast"].high  # type: ignore[union-attr]
    assert results["slow"].min() >= strategy.space["slow"].low  # type: ignore[union-attr]
    assert (results["fast"] < results["slow"]).all()  # constraint pruned invalid combos
    sharpe = results["sharpe"].to_list()
    assert sharpe == sorted(sharpe, reverse=True)


def test_optuna_is_reproducible_with_seed(ohlc_frame: pl.DataFrame) -> None:
    strategy = get_strategy("ema-cross")
    a = optimize.optuna_search(ohlc_frame, strategy, n_trials=10, seed=11)
    b = optimize.optuna_search(ohlc_frame, strategy, n_trials=10, seed=11)
    assert a.equals(b)


def test_top_params_and_cross_set_evaluation(tmp_path: Path, ohlc_frame: pl.DataFrame) -> None:
    data.save_ohlc(tmp_path, "XBTUSD", 60, ohlc_frame)
    backtest_set, validation_set = datasets.chronological_split(ohlc_frame, "XBTUSD", 60)
    datasets.save(tmp_path, backtest_set)
    datasets.save(tmp_path, validation_set)

    strategy = get_strategy("ema-cross")
    results = optimize.grid_search(backtest_set.load(tmp_path), strategy, space=SMALL_SPACE)
    best = optimize.top_params(results, strategy, top=2)
    assert len(best) == 2
    assert set(best[0]) == {"fast", "slow"}

    evaluations = optimize.evaluate_on_sets(tmp_path, strategy, best, [validation_set.name])
    assert evaluations.height == 2
    assert set(evaluations["dataset"].to_list()) == {validation_set.name}
    assert evaluations["kind"].to_list() == ["validation", "validation"]
    assert "sharpe" in evaluations.columns


def test_grid_search_with_custom_strategy_finds_known_optimum(ohlc_frame: pl.DataFrame) -> None:
    """A rigged strategy whose profit depends monotonically on a parameter."""

    def fn(df: pl.DataFrame, *, hold: int) -> pl.DataFrame:
        n = df.height
        # Enter once early; exit after `hold` bars of the first (rising) regime.
        return df.with_columns(
            pl.Series("entry", [i == 5 for i in range(n)]),
            pl.Series("exit", [i == 5 + int(hold) for i in range(n)]),
        )

    rigged = Strategy(
        name="rigged", description="test", fn=fn, defaults={"hold": 10}, space={"hold": IntParam(10, 90, 40)}
    )
    results = optimize.grid_search(ohlc_frame, rigged, metric="total_return_pct")
    # The fixture rises through bar 100, so holding longer within the rise wins.
    assert results.row(0, named=True)["hold"] == 90
