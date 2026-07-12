"""Command-line interface for the crypto analysis lab."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import typer  # type: ignore[import-not-found]  # Third-party package lacks type hints.
from rich.console import Console
from rich.table import Table

from . import backtest as bt
from . import data, datasets, kraken, optimize, report
from .config import settings
from .log import setup_logging
from .strategies import STRATEGIES, FloatParam, IntParam, get_strategy

console = Console()


class _FriendlyTyper(typer.Typer):
    """Typer app that renders expected user errors as short messages, not tracebacks."""

    def __call__(self, *args: object, **kwargs: object) -> object:  # pragma: no cover - thin wrapper
        try:
            return super().__call__(*args, **kwargs)
        except (KeyError, FileNotFoundError, FileExistsError, ValueError) as exc:
            message = exc.args[0] if exc.args else str(exc)
            console.print(f"[red]Error:[/red] {message}")
            raise SystemExit(1) from exc


app = _FriendlyTyper(no_args_is_help=True, add_completion=False)


@app.callback()
def main(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable DEBUG logging"),
) -> None:
    """Configure logging before executing subcommands."""

    setup_logging("DEBUG" if verbose else settings.log_level)
    logging.getLogger(__name__).debug("Starting app")


def _print_frame(df: pl.DataFrame, title: str | None = None, *, max_rows: int = 30) -> None:
    """Render a polars frame as a rich table."""

    table = Table(title=title)
    for column in df.columns:
        table.add_column(column, justify="right" if df[column].dtype.is_numeric() else "left")
    for row in df.head(max_rows).iter_rows():
        table.add_row(*[_fmt(v) for v in row])
    if df.height > max_rows:
        table.caption = f"{df.height - max_rows} more rows not shown"
    console.print(table)


def _fmt(value: object) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def _parse_params(raw: str | None) -> dict[str, int | float]:
    """Parse ``"fast=10,slow=50"`` into a typed parameter dict."""

    if not raw:
        return {}
    params: dict[str, int | float] = {}
    for chunk in raw.split(","):
        key, _, value = chunk.partition("=")
        if not _ or not key.strip():
            raise typer.BadParameter(f"Expected key=value, got {chunk!r}")
        text = value.strip()
        params[key.strip()] = float(text) if ("." in text or "e" in text.lower()) else int(text)
    return params


def _parse_space(raw: str | None) -> optimize.GridSpace | None:
    """Parse a JSON space override: values are lists or {low, high, step} dicts."""

    if not raw:
        return None
    decoded = json.loads(raw)
    space: optimize.GridSpace = {}
    for key, spec in decoded.items():
        if isinstance(spec, list):
            space[key] = spec
        elif isinstance(spec, dict):
            is_int = all(isinstance(spec[f], int) for f in ("low", "high") if f in spec) and isinstance(
                spec.get("step", 1), int
            )
            cls = IntParam if is_int else FloatParam
            space[key] = cls(spec["low"], spec["high"], spec.get("step", 1))
        else:
            raise typer.BadParameter(f"Space entry for {key!r} must be a list or a low/high/step object")
    return space


def _load_dataset_or_series(set_name: str | None, pair: str | None, interval: int | None) -> tuple[pl.DataFrame, str]:
    """Resolve candles either from a named dataset or a full stored series."""

    if set_name:
        dataset = datasets.get(settings.data_dir, set_name)
        return dataset.load(settings.data_dir), set_name
    resolved_pair = pair or settings.default_pair
    resolved_interval = interval or settings.default_interval
    return data.load_ohlc(settings.data_dir, resolved_pair, resolved_interval), f"{resolved_pair}-{resolved_interval}m"


def _costs() -> optimize.CostModel:
    return optimize.CostModel(
        initial_cash=settings.initial_cash,
        fee_rate=settings.fee_rate,
        slippage_bps=settings.slippage_bps,
    )


def _report_path(kind: str, label: str) -> Path:
    stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
    safe = label.replace("/", "-").replace(" ", "-").lower()
    return settings.reports_dir / f"{kind}-{safe}-{stamp}.html"


# --------------------------------------------------------------------------- data


@app.command()
def pairs(query: str = typer.Argument("", help="Filter by substring, e.g. EUR or XBT")) -> None:
    """List tradable Kraken pairs (network call)."""

    frame = kraken.list_asset_pairs()
    if query:
        needle = query.upper()
        frame = frame.filter(
            pl.col("altname").str.contains(needle) | pl.col("wsname").str.to_uppercase().str.contains(needle)
        )
    _print_frame(frame, title="Kraken asset pairs", max_rows=60)


@app.command()
def fetch(
    pair: str = typer.Option(None, "--pair", "-p", help="Pair, e.g. XBTUSD (default from settings)"),
    interval: int = typer.Option(None, "--interval", "-i", help="Candle minutes (default from settings)"),
    full: bool = typer.Option(False, "--full", help="Deep backfill via the Trades endpoint (slow, resumable)"),
) -> None:
    """Fetch candles from Kraken and merge them into the local parquet store."""

    pair = pair or settings.default_pair
    interval = interval or settings.default_interval
    if full:
        console.print(f"Backfilling {pair} @ {interval}m from trade history -- this can take a while (rate-limited)...")
        total = data.backfill_from_trades(settings.data_dir, pair, interval)
        console.print(f"[green]Done:[/green] {total:,} candles stored for {pair} @ {interval}m")
    else:
        fetched, total = data.top_up(settings.data_dir, pair, interval)
        console.print(f"[green]Fetched {fetched:,} candles;[/green] {total:,} stored for {pair} @ {interval}m")


@app.command(name="import-csv")
def import_csv(
    source: Path = typer.Argument(..., exists=True, dir_okay=False, help="Kraken OHLCVT .csv or .zip archive"),
    pair: str = typer.Option(None, "--pair", "-p", help="Pair; inferred from PAIR_INTERVAL.csv filename if omitted"),
    interval: int = typer.Option(None, "--interval", "-i", help="Candle minutes; inferred from filename if omitted"),
) -> None:
    """Import Kraken's bulk OHLCVT CSV data (deep history) into the store."""

    if pair is None or interval is None:
        stem_pair, _, stem_interval = source.stem.rpartition("_")
        if not stem_pair or not stem_interval.isdigit():
            raise typer.BadParameter("Cannot infer pair/interval from filename; pass --pair and --interval")
        pair = pair or stem_pair
        interval = interval or int(stem_interval)
    total = data.import_csv(settings.data_dir, source, pair, interval)
    console.print(f"[green]Imported.[/green] {total:,} candles stored for {pair} @ {interval}m")


@app.command(name="data")
def data_summary() -> None:
    """Show what is stored locally (pairs, intervals, ranges, candle counts)."""

    frame = data.summary(settings.data_dir)
    if frame.is_empty():
        console.print("No local data yet — run [bold]app fetch[/bold] or [bold]app import-csv[/bold] first.")
        return
    _print_frame(frame, title=f"Local OHLC store ({settings.data_dir})")


# ----------------------------------------------------------------------- datasets


@app.command(name="make-sets")
def make_sets(
    pair: str = typer.Option(None, "--pair", "-p"),
    interval: int = typer.Option(None, "--interval", "-i"),
    backtest_frac: float = typer.Option(0.7, "--backtest-frac", help="Share of history for the in-sample set"),
    downtrend_days: int = typer.Option(60, "--downtrend-days", help="Window length for the downtrend set"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Replace existing definitions with the same names"),
) -> None:
    """Create the standard trio: backtest, validation, and worst-downtrend set."""

    pair = pair or settings.default_pair
    interval = interval or settings.default_interval
    df = data.load_ohlc(settings.data_dir, pair, interval)

    backtest_set, validation_set = datasets.chronological_split(df, pair, interval, backtest_frac=backtest_frac)
    created = [backtest_set, validation_set]

    try:
        windows = datasets.find_downtrends(df, window_days=downtrend_days, top_n=1)
    except ValueError as exc:
        console.print(f"[yellow]Skipping downtrend set:[/yellow] {exc}")
        windows = pl.DataFrame()
    if not windows.is_empty():
        worst = windows.row(0, named=True)
        created.append(
            datasets.dataset_from_window(
                pair,
                interval,
                worst["start"],
                worst["end"],
                name=f"{pair.lower()}-{interval}m-downtrend",
            )
        )

    for dataset in created:
        datasets.save(settings.data_dir, dataset, overwrite=overwrite)
        console.print(f"[green]Saved[/green] {dataset.kind:<10} {dataset.name}  [{dataset.start} -> {dataset.end}]")


@app.command(name="find-downtrends")
def find_downtrends(
    pair: str = typer.Option(None, "--pair", "-p"),
    interval: int = typer.Option(None, "--interval", "-i"),
    window_days: int = typer.Option(60, "--window-days", help="Window length in days"),
    top: int = typer.Option(5, "--top", help="How many non-overlapping windows to list"),
    save: int = typer.Option(None, "--save", help="Save window #N (1-based) as a downtrend dataset"),
    name: str = typer.Option(None, "--name", help="Dataset name when saving"),
) -> None:
    """Scan a stored series for its worst downtrending windows."""

    pair = pair or settings.default_pair
    interval = interval or settings.default_interval
    df = data.load_ohlc(settings.data_dir, pair, interval)
    windows = datasets.find_downtrends(df, window_days=window_days, top_n=top)
    numbered = windows.with_row_index("n", offset=1)
    _print_frame(numbered, title=f"Worst {window_days}-day windows for {pair} @ {interval}m")

    if save is not None:
        if not 1 <= save <= windows.height:
            raise typer.BadParameter(f"--save must be between 1 and {windows.height}")
        chosen = windows.row(save - 1, named=True)
        dataset = datasets.dataset_from_window(pair, interval, chosen["start"], chosen["end"], name=name)
        datasets.save(settings.data_dir, dataset, overwrite=True)
        console.print(f"[green]Saved[/green] downtrend dataset {dataset.name}")


@app.command(name="sets")
def list_sets() -> None:
    """List all named dataset definitions."""

    sets = datasets.load_all(settings.data_dir)
    if not sets:
        console.print("No datasets defined — run [bold]app make-sets[/bold] first.")
        return
    frame = pl.DataFrame(
        [
            {"name": d.name, "kind": d.kind, "pair": d.pair, "interval": d.interval, "start": d.start, "end": d.end}
            for d in sets.values()
        ]
    )
    _print_frame(frame.sort("pair", "kind"), title="Datasets")


# --------------------------------------------------------------------- simulation


@app.command(name="strategies")
def list_strategies() -> None:
    """List available strategies, their defaults and parameter spaces."""

    table = Table(title="Strategies")
    for column in ("name", "description", "defaults", "space"):
        table.add_column(column)
    for strategy in STRATEGIES.values():
        space = ", ".join(f"{k} in [{s.low}..{s.high}] step {s.step}" for k, s in strategy.space.items())
        defaults = ", ".join(f"{k}={v}" for k, v in strategy.defaults.items())
        table.add_row(strategy.name, strategy.description, defaults, space)
    console.print(table)


@app.command(name="backtest")
def run_backtest(
    strategy_name: str = typer.Argument(..., help="Strategy name (see `app strategies`)"),
    set_name: str = typer.Option(None, "--set", "-s", help="Named dataset to run on (see `app sets`)"),
    pair: str = typer.Option(None, "--pair", "-p", help="Run on a full stored series instead of a named set"),
    interval: int = typer.Option(None, "--interval", "-i"),
    params: str = typer.Option(None, "--params", help='Overrides, e.g. "fast=10,slow=50"'),
    html: bool = typer.Option(True, "--report/--no-report", help="Write and open the HTML report"),
) -> None:
    """Backtest one strategy/parameter set and print its metrics."""

    strategy = get_strategy(strategy_name)
    frame, label = _load_dataset_or_series(set_name, pair, interval)
    costs = _costs()
    result = bt.run(
        frame,
        strategy,
        _parse_params(params),
        initial_cash=costs.initial_cash,
        fee_rate=costs.fee_rate,
        slippage_bps=costs.slippage_bps,
    )

    metrics = pl.DataFrame([{"metric": k, "value": v} for k, v in result.metrics.items()])
    _print_frame(metrics, title=f"{strategy.name} on {label}")

    if html:
        path = report.backtest_report(
            result,
            title=f"Backtest: {strategy.name} on {label}",
            out_path=_report_path("backtest", f"{strategy.name}-{label}"),
            plotlyjs=settings.report_plotlyjs,
            open_browser=settings.report_open_browser,
        )
        console.print(f"Report: [link=file://{path.resolve()}]{path}[/link]")


@app.command(name="optimize")
def run_optimize(
    strategy_name: str = typer.Argument(..., help="Strategy name (see `app strategies`)"),
    set_name: str = typer.Option(None, "--set", "-s", help="In-sample dataset (defaults to full series)"),
    pair: str = typer.Option(None, "--pair", "-p"),
    interval: int = typer.Option(None, "--interval", "-i"),
    method: str = typer.Option("grid", "--method", "-m", help="grid | optuna"),
    metric: str = typer.Option(optimize.DEFAULT_METRIC, "--metric", help="Objective metric column"),
    space: str = typer.Option(None, "--space", help='JSON space override, e.g. {"fast":{"low":5,"high":50,"step":5}}'),
    trials: int = typer.Option(100, "--trials", help="Optuna trials"),
    jobs: int = typer.Option(1, "--jobs", "-j", help="Worker processes for grid search"),
    top: int = typer.Option(5, "--top", help="Top-N parameter sets to cross-evaluate"),
    eval_sets: list[str] = typer.Option(None, "--eval-set", help="Datasets for robustness checks (repeatable)"),
    seed: int = typer.Option(42, "--seed", help="Optuna sampler seed"),
    html: bool = typer.Option(True, "--report/--no-report", help="Write and open the HTML report"),
) -> None:
    """Sweep strategy parameters, then re-check the winners on other datasets."""

    strategy = get_strategy(strategy_name)
    frame, label = _load_dataset_or_series(set_name, pair, interval)
    costs = _costs()

    if method == "grid":
        results = optimize.grid_search(
            frame, strategy, space=_parse_space(space), metric=metric, costs=costs, jobs=jobs
        )
    elif method == "optuna":
        results = optimize.optuna_search(frame, strategy, n_trials=trials, metric=metric, costs=costs, seed=seed)
    else:
        raise typer.BadParameter("--method must be 'grid' or 'optuna'")

    _print_frame(
        results.head(top), title=f"Top {top} of {results.height} runs — {strategy.name} on {label} by {metric}"
    )

    evaluations: pl.DataFrame | None = None
    names = list(eval_sets or [])
    if not names and set_name:
        # Default: sibling validation/downtrend sets for the same pair & interval.
        in_sample = datasets.get(settings.data_dir, set_name)
        names = [
            d.name
            for d in datasets.load_all(settings.data_dir).values()
            if d.pair == in_sample.pair and d.interval == in_sample.interval and d.kind in ("validation", "downtrend")
        ]
    if names:
        best = optimize.top_params(results, strategy, top)
        evaluations = optimize.evaluate_on_sets(settings.data_dir, strategy, best, names, costs=costs)
        cols = [
            "rank",
            "dataset",
            *[k for k in strategy.space if k in evaluations.columns],
            metric,
            "total_return_pct",
            "max_drawdown_pct",
            "n_trades",
        ]
        _print_frame(evaluations.select(list(dict.fromkeys(cols))), title="Robustness across datasets", max_rows=40)

    if html:
        path = report.optimization_report(
            results,
            strategy,
            metric=metric,
            title=f"Optimization: {strategy.name} on {label} ({method})",
            out_path=_report_path("optimize", f"{strategy.name}-{label}-{method}"),
            evaluations=evaluations,
            plotlyjs=settings.report_plotlyjs,
            open_browser=settings.report_open_browser,
        )
        console.print(f"Report: [link=file://{path.resolve()}]{path}[/link]")


if __name__ == "__main__":
    app()
