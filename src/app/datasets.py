"""Named market datasets: backtest / validation / downtrend slices of a series.

Definitions live in ``<data_dir>/datasets.json`` and reference the stored OHLC
parquet by (pair, interval, start, end). Tools here create them:

* ``chronological_split`` — an in-sample backtest set and an out-of-sample
  validation set, split by time (never randomly — candles are autocorrelated).
* ``find_downtrends`` — scans for the worst non-overlapping windows so a
  strategy can be stress-tested against falling markets it was not tuned on.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import polars as pl

from . import data

Kind = Literal["backtest", "validation", "downtrend", "custom"]


@dataclass(frozen=True)
class Dataset:
    """A named, reproducible slice of a stored OHLC series."""

    name: str
    pair: str
    interval: int
    start: str  # ISO 8601, UTC
    end: str  # ISO 8601, UTC
    kind: Kind = "custom"

    def load(self, data_dir: Path) -> pl.DataFrame:
        """Load the candles this dataset refers to."""

        df = data.load_ohlc(data_dir, self.pair, self.interval)
        start = datetime.fromisoformat(self.start)
        end = datetime.fromisoformat(self.end)
        sliced = df.filter(pl.col("time").is_between(start, end))
        if sliced.is_empty():
            raise ValueError(f"Dataset {self.name!r} selects no candles — refetch data or redefine the set")
        return sliced


def _registry_path(data_dir: Path) -> Path:
    return data_dir / "datasets.json"


def load_all(data_dir: Path) -> dict[str, Dataset]:
    """Load every dataset definition, keyed by name."""

    path = _registry_path(data_dir)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {name: Dataset(**entry) for name, entry in raw.items()}


def get(data_dir: Path, name: str) -> Dataset:
    """Look up one dataset definition by name.

    Raises:
        KeyError: With the list of known names when ``name`` is unknown.
    """

    sets = load_all(data_dir)
    if name not in sets:
        known = ", ".join(sorted(sets)) or "(none defined — run `app make-sets`)"
        raise KeyError(f"Unknown dataset {name!r}; available: {known}")
    return sets[name]


def save(data_dir: Path, dataset: Dataset, *, overwrite: bool = False) -> None:
    """Persist a dataset definition to the registry."""

    sets = load_all(data_dir)
    if dataset.name in sets and not overwrite:
        raise FileExistsError(f"Dataset {dataset.name!r} already exists (use overwrite)")
    sets[dataset.name] = dataset
    path = _registry_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({n: asdict(d) for n, d in sets.items()}, indent=2), encoding="utf-8")


def delete(data_dir: Path, name: str) -> None:
    """Remove a dataset definition (the underlying candles are untouched)."""

    sets = load_all(data_dir)
    sets.pop(name, None)
    _registry_path(data_dir).write_text(json.dumps({n: asdict(d) for n, d in sets.items()}, indent=2), encoding="utf-8")


def chronological_split(
    df: pl.DataFrame,
    pair: str,
    interval: int,
    *,
    backtest_frac: float = 0.7,
    prefix: str | None = None,
) -> tuple[Dataset, Dataset]:
    """Split a series into an in-sample backtest set and a later validation set.

    Args:
        df: The full stored series for (pair, interval).
        pair: Pair name, used for naming and the definition.
        interval: Candle size in minutes.
        backtest_frac: Fraction of candles (from the start) for the backtest set.
        prefix: Name prefix; defaults to ``<pair>-<interval>m``.

    Returns:
        Tuple of (backtest Dataset, validation Dataset) — not yet saved.
    """

    if not 0.1 <= backtest_frac <= 0.95:
        raise ValueError("backtest_frac must be between 0.1 and 0.95")
    df = df.sort("time")
    cut = int(df.height * backtest_frac)
    if cut < 2 or df.height - cut < 2:
        raise ValueError(f"Series too short to split ({df.height} candles)")
    prefix = prefix or f"{pair.lower()}-{interval}m"
    times = df["time"]

    def _iso(value: datetime) -> str:
        return value.astimezone(UTC).isoformat()

    backtest = Dataset(
        name=f"{prefix}-backtest",
        pair=pair,
        interval=interval,
        start=_iso(times[0]),
        end=_iso(times[cut - 1]),
        kind="backtest",
    )
    validation = Dataset(
        name=f"{prefix}-validation",
        pair=pair,
        interval=interval,
        start=_iso(times[cut]),
        end=_iso(times[-1]),
        kind="validation",
    )
    return backtest, validation


def find_downtrends(
    df: pl.DataFrame,
    *,
    window_days: int = 60,
    top_n: int = 5,
) -> pl.DataFrame:
    """Find the worst non-overlapping ``window_days`` windows in a series.

    Windows are ranked by close-to-close return; overlapping candidates are
    dropped so the result covers distinct market episodes.

    Returns:
        DataFrame with start, end, return_pct and max_drawdown_pct per window,
        worst first.
    """

    df = df.sort("time")
    spacing = df["time"].diff().median()
    if not isinstance(spacing, timedelta):
        raise ValueError("Series too short to scan")
    bars_per_window = max(int(window_days * 24 * 3600 / spacing.total_seconds()), 2)
    if df.height <= bars_per_window:
        raise ValueError(f"Series shorter than one {window_days}-day window")

    scanned = df.select(
        pl.col("time"),
        pl.col("time").shift(-(bars_per_window - 1)).alias("end_time"),
        (pl.col("close").shift(-(bars_per_window - 1)) / pl.col("close") - 1).alias("window_return"),
        # Worst peak-to-trough inside the window: min over future lows vs this close.
        (
            pl.col("low").rolling_min(window_size=bars_per_window).shift(-(bars_per_window - 1)) / pl.col("close") - 1
        ).alias("window_max_dd"),
    ).drop_nulls()

    picked: list[dict] = []
    candidates = scanned.sort("window_return")
    for row in candidates.iter_rows(named=True):
        if any(row["time"] <= p["end"] and row["end_time"] >= p["start"] for p in picked):
            continue
        picked.append(
            {
                "start": row["time"],
                "end": row["end_time"],
                "return_pct": row["window_return"] * 100,
                "max_drawdown_pct": row["window_max_dd"] * 100,
            }
        )
        if len(picked) >= top_n:
            break

    schema = {
        "start": pl.Datetime("us", "UTC"),
        "end": pl.Datetime("us", "UTC"),
        "return_pct": pl.Float64,
        "max_drawdown_pct": pl.Float64,
    }
    return pl.DataFrame(picked, schema=schema).sort("return_pct")


def dataset_from_window(
    pair: str,
    interval: int,
    start: datetime,
    end: datetime,
    *,
    name: str | None = None,
    kind: Kind = "downtrend",
) -> Dataset:
    """Build a Dataset definition for an arbitrary time window."""

    name = name or f"{pair.lower()}-{interval}m-{kind}-{start.date().isoformat()}"
    return Dataset(
        name=name,
        pair=pair,
        interval=interval,
        start=start.astimezone(UTC).isoformat(),
        end=end.astimezone(UTC).isoformat(),
        kind=kind,
    )
