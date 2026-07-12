"""Parameter optimization: exhaustive grid search and Optuna studies.

Both methods run the vectorized backtest engine per parameter combination and
tabulate every metric, sorted by the chosen objective. Grid search can fan out
across processes (``jobs``); each worker receives the candles once as Arrow IPC
bytes and looks the strategy up by name, so nothing unpicklable crosses the
process boundary.

Robustness checking: ``evaluate_on_sets`` re-runs chosen parameters on other
named datasets (validation, downtrend) so in-sample winners can be rejected
when they fall apart out-of-sample.
"""

from __future__ import annotations

import io
import itertools
import logging
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from . import backtest, datasets
from .strategies import FloatParam, IntParam, Strategy, get_strategy

logger = logging.getLogger(__name__)

#: Metrics where higher is better; max_drawdown_pct is negative so "maximize" holds there too.
DEFAULT_METRIC = "sharpe"

GridSpace = dict[str, "IntParam | FloatParam | list[int | float]"]


@dataclass
class CostModel:
    """Execution cost assumptions shared across runs."""

    initial_cash: float = 10_000.0
    fee_rate: float = 0.0025
    slippage_bps: float = 5.0


def expand_grid(strategy: Strategy, space: GridSpace | None = None) -> list[dict[str, int | float]]:
    """Expand a parameter space into all valid combinations.

    Args:
        strategy: The strategy (supplies the default space and the constraint).
        space: Optional override; values may be explicit lists or param ranges.

    Returns:
        List of parameter dicts satisfying the strategy's constraint.
    """

    effective: dict[str, list[int | float]] = {}
    for key, spec in (space or dict(strategy.space)).items():
        effective[key] = list(spec) if isinstance(spec, list) else spec.grid()
    names = list(effective)
    combos = [dict(zip(names, values, strict=True)) for values in itertools.product(*effective.values())]
    valid = [c for c in combos if strategy.constraint({**strategy.defaults, **c})]
    logger.info("Grid for %s: %d combinations (%d valid)", strategy.name, len(combos), len(valid))
    return valid


# --- process-pool plumbing (module level so Windows spawn can pickle it) ---

_WORKER_DF: pl.DataFrame | None = None
_WORKER_COSTS: CostModel | None = None


def _init_worker(ipc_bytes: bytes, costs: CostModel) -> None:
    global _WORKER_DF, _WORKER_COSTS
    _WORKER_DF = pl.read_ipc(io.BytesIO(ipc_bytes))
    _WORKER_COSTS = costs


def _eval_in_worker(job: tuple[str, dict[str, int | float]]) -> dict[str, Any]:
    strategy_name, params = job
    assert _WORKER_DF is not None and _WORKER_COSTS is not None
    return _evaluate(_WORKER_DF, get_strategy(strategy_name), params, _WORKER_COSTS)


def _evaluate(df: pl.DataFrame, strategy: Strategy, params: dict[str, int | float], costs: CostModel) -> dict[str, Any]:
    result = backtest.run(
        df,
        strategy,
        params,
        initial_cash=costs.initial_cash,
        fee_rate=costs.fee_rate,
        slippage_bps=costs.slippage_bps,
    )
    return {**params, **result.metrics}


def grid_search(
    df: pl.DataFrame,
    strategy: Strategy,
    *,
    space: GridSpace | None = None,
    metric: str = DEFAULT_METRIC,
    costs: CostModel | None = None,
    jobs: int = 1,
) -> pl.DataFrame:
    """Exhaustively evaluate a parameter grid.

    Args:
        df: Candles to backtest on (the in-sample/backtest dataset).
        strategy: Registered strategy.
        space: Optional space override (defaults to the strategy's space).
        metric: Metric column to sort by, descending.
        costs: Execution cost assumptions.
        jobs: Number of worker processes; 1 runs in-process (polars still
            parallelises each backtest internally).

    Returns:
        One row per combination: parameters + every metric, best first.
    """

    costs = costs or CostModel()
    combos = expand_grid(strategy, space)
    if not combos:
        raise ValueError("Parameter space is empty after applying constraints")

    if jobs > 1:
        buf = io.BytesIO()
        df.write_ipc(buf)
        payload = buf.getvalue()
        with ProcessPoolExecutor(max_workers=jobs, initializer=_init_worker, initargs=(payload, costs)) as pool:
            rows = list(pool.map(_eval_in_worker, [(strategy.name, c) for c in combos], chunksize=16))
    else:
        rows = [_evaluate(df, strategy, c, costs) for c in combos]

    return pl.DataFrame(rows).sort(metric, descending=True, nulls_last=True)


def optuna_search(
    df: pl.DataFrame,
    strategy: Strategy,
    *,
    n_trials: int = 100,
    metric: str = DEFAULT_METRIC,
    costs: CostModel | None = None,
    seed: int = 42,
) -> pl.DataFrame:
    """Run a seeded Optuna (TPE) study over the strategy's parameter space.

    Better suited than the grid for large or fine-grained spaces. Invalid
    combinations (violating the strategy constraint) are pruned.

    Returns:
        One row per completed trial: parameters + every metric, best first.
    """

    import optuna  # type: ignore[import-not-found]  # imported lazily; heavy dependency

    costs = costs or CostModel()
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    rows: list[dict[str, Any]] = []

    def objective(trial: Any) -> float:
        params: dict[str, int | float] = {}
        for key, spec in strategy.space.items():
            if isinstance(spec, IntParam):
                params[key] = trial.suggest_int(key, spec.low, spec.high, step=spec.step)
            else:
                params[key] = trial.suggest_float(key, spec.low, spec.high, step=spec.step)
        if not strategy.constraint({**strategy.defaults, **params}):
            raise optuna.TrialPruned()
        row = _evaluate(df, strategy, params, costs)
        rows.append(row)
        value = float(row[metric])
        return value if value == value else float("-inf")  # NaN-safe

    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=seed))
    study.optimize(objective, n_trials=n_trials, show_progress_bar=False)
    if not rows:
        raise ValueError("All Optuna trials were pruned — check the parameter space/constraint")
    return (
        pl.DataFrame(rows)
        .unique(subset=list(strategy.space), keep="first")
        .sort(metric, descending=True, nulls_last=True)
    )


def evaluate_on_sets(
    data_dir: Path,
    strategy: Strategy,
    params_list: list[dict[str, int | float]],
    dataset_names: list[str],
    *,
    costs: CostModel | None = None,
) -> pl.DataFrame:
    """Re-run parameter sets across named datasets (validation, downtrend, ...).

    Returns:
        One row per (params, dataset): rank, dataset name/kind, params + metrics.
    """

    costs = costs or CostModel()
    rows: list[dict[str, Any]] = []
    for rank, params in enumerate(params_list, start=1):
        for name in dataset_names:
            dataset = datasets.get(data_dir, name)
            frame = dataset.load(data_dir)
            row = _evaluate(frame, strategy, params, costs)
            rows.append({"rank": rank, "dataset": name, "kind": dataset.kind, **row})
    return pl.DataFrame(rows)


def top_params(results: pl.DataFrame, strategy: Strategy, top: int) -> list[dict[str, int | float]]:
    """Extract the top-N parameter dicts from an optimization results frame."""

    keys = [k for k in strategy.space if k in results.columns]
    return results.head(top).select(keys).to_dicts()
