"""Local OHLC data store backed by parquet files.

One parquet file per (pair, interval) under ``<data_dir>/ohlc/``. Data flows in
from three sources and is merged/deduplicated on the candle timestamp:

* Kraken's bulk OHLCVT CSV archives (deep history, manual download),
* the OHLC endpoint (top-up of the most recent ~720 candles),
* the paginated Trades endpoint aggregated locally (full automated backfill).
"""

from __future__ import annotations

import io
import logging
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from . import kraken
from .kraken import OHLC_SCHEMA

logger = logging.getLogger(__name__)

#: Columns of Kraken's bulk OHLCVT CSV exports (headerless).
_CSV_COLUMNS = ("timestamp", "open", "high", "low", "close", "volume", "trades")


def ohlc_path(data_dir: Path, pair: str, interval: int) -> Path:
    """Return the parquet path for a (pair, interval) series."""

    return data_dir / "ohlc" / f"{pair.upper()}_{interval}.parquet"


def load_ohlc(data_dir: Path, pair: str, interval: int) -> pl.DataFrame:
    """Load the stored candles for ``pair``/``interval``.

    Raises:
        FileNotFoundError: When nothing has been fetched or imported yet.
    """

    path = ohlc_path(data_dir, pair, interval)
    if not path.exists():
        raise FileNotFoundError(f"No local data for {pair} @ {interval}m — run `app fetch` or `app import-csv` first")
    return pl.read_parquet(path).sort("time")


def save_ohlc(data_dir: Path, pair: str, interval: int, df: pl.DataFrame) -> Path:
    """Merge ``df`` into the stored series and write it back.

    New rows win over existing rows with the same timestamp (newer data is
    assumed to be more complete, e.g. a candle that has since closed).

    Returns:
        The parquet path written.
    """

    path = ohlc_path(data_dir, pair, interval)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = pl.read_parquet(path)
        df = pl.concat([existing, df.select(existing.columns)], how="vertical")
    df = df.unique(subset="time", keep="last").sort("time")
    df.write_parquet(path)
    return path


def import_csv(data_dir: Path, source: Path, pair: str, interval: int) -> int:
    """Import a Kraken OHLCVT CSV (or a zip archive containing it).

    Kraken's downloadable archives contain headerless files named like
    ``XBTUSD_60.csv`` with columns timestamp, open, high, low, close, volume,
    trades. See https://support.kraken.com/ ("Downloadable historical OHLCVT data").

    Args:
        data_dir: Root data directory.
        source: Path to a ``.csv`` file or a ``.zip`` archive.
        pair: Pair the data belongs to, e.g. ``XBTUSD``.
        interval: Candle size in minutes.

    Returns:
        Number of candles now stored for the series.
    """

    if source.suffix.lower() == ".zip":
        member = f"{pair.upper()}_{interval}.csv"
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            match = next((n for n in names if Path(n).name == member), None)
            if match is None:
                raise FileNotFoundError(f"{member} not found in {source.name} (contains {len(names)} files)")
            raw = archive.read(match)
        df = _read_ohlcvt_csv(io.BytesIO(raw))
    else:
        df = _read_ohlcvt_csv(source)

    save_ohlc(data_dir, pair, interval, df)
    logger.info("Imported %d candles for %s @ %dm from %s", len(df), pair, interval, source)
    return len(load_ohlc(data_dir, pair, interval))


def _read_ohlcvt_csv(source: Path | io.BytesIO) -> pl.DataFrame:
    """Parse a headerless OHLCVT CSV into the canonical OHLC schema."""

    df = pl.read_csv(
        source,
        has_header=False,
        new_columns=list(_CSV_COLUMNS),
        schema_overrides={
            "timestamp": pl.Int64,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "trades": pl.Int64,
        },
    )
    return df.select(
        (pl.col("timestamp") * 1_000_000).cast(pl.Datetime("us", "UTC")).alias("time"),
        pl.col("open"),
        pl.col("high"),
        pl.col("low"),
        pl.col("close"),
        pl.lit(None, dtype=pl.Float64).alias("vwap"),  # bulk CSVs carry no vwap
        pl.col("volume"),
        pl.col("trades"),
    ).sort("time")


def top_up(data_dir: Path, pair: str, interval: int) -> tuple[int, int]:
    """Fetch the most recent candles from the OHLC endpoint and merge them in.

    The endpoint only serves ~720 recent candles; if the local series ends
    further back than that, a gap remains and a warning is logged (use
    ``backfill_from_trades`` or a bulk CSV import to close it).

    Returns:
        Tuple of (candles fetched, total candles stored).
    """

    since: int | None = None
    try:
        existing = load_ohlc(data_dir, pair, interval)
        since = int(existing["time"].max().timestamp())  # type: ignore[union-attr]
    except FileNotFoundError:
        logger.info("No local data for %s @ %dm yet; fetching what the OHLC endpoint offers", pair, interval)

    fetched = kraken.get_ohlc(pair, interval, since=since)
    if fetched.is_empty():
        total = len(load_ohlc(data_dir, pair, interval))
        return 0, total

    if since is not None:
        oldest_fetched = fetched["time"].min()
        gap_s = oldest_fetched.timestamp() - since  # type: ignore[union-attr]
        if gap_s > interval * 60 * 1.5:
            logger.warning(
                "Gap of %.1f hours between local data and OHLC endpoint window for %s @ %dm; "
                "run `app fetch --full` (trades backfill) or import a bulk CSV to close it",
                gap_s / 3600,
                pair,
                interval,
            )

    save_ohlc(data_dir, pair, interval, fetched)
    return len(fetched), len(load_ohlc(data_dir, pair, interval))


def trades_to_ohlc(trades: pl.DataFrame, interval: int) -> pl.DataFrame:
    """Aggregate raw trades into OHLC candles of ``interval`` minutes."""

    if trades.is_empty():
        return pl.DataFrame(schema=OHLC_SCHEMA)
    return (
        trades.sort("time")
        .group_by_dynamic("time", every=f"{interval}m")
        .agg(
            pl.col("price").first().alias("open"),
            pl.col("price").max().alias("high"),
            pl.col("price").min().alias("low"),
            pl.col("price").last().alias("close"),
            ((pl.col("price") * pl.col("volume")).sum() / pl.col("volume").sum()).alias("vwap"),
            pl.col("volume").sum().alias("volume"),
            pl.len().cast(pl.Int64).alias("trades"),
        )
        .select(list(OHLC_SCHEMA.keys()))
    )


def backfill_from_trades(
    data_dir: Path,
    pair: str,
    interval: int,
    start: datetime | None = None,
    *,
    sleep_s: float | None = None,
) -> int:
    """Backfill deep history by paginating the public Trades endpoint.

    This is slow (rate-limited to ~1 request/second, 1000 trades per page) but
    fully automated. Progress is persisted after every chunk so an interrupted
    run resumes where it left off.

    Args:
        data_dir: Root data directory.
        pair: Pair to backfill.
        interval: Candle size in minutes to aggregate to.
        start: Where to start; defaults to resuming after the newest stored
            candle, or the beginning of the pair's history.
        sleep_s: Override the pause between API pages (mainly for tests).

    Returns:
        Total candles stored after the backfill.
    """

    if start is None:
        try:
            existing = load_ohlc(data_dir, pair, interval)
            start = existing["time"].max()  # type: ignore[assignment]
        except FileNotFoundError:
            start = datetime.fromtimestamp(0, tz=UTC)

    start_ns = int(start.timestamp() * 1_000_000_000)  # type: ignore[union-attr]
    buffer: list[pl.DataFrame] = []
    for pages, page in enumerate(kraken.iter_trades(pair, start_ns, sleep_s=sleep_s), start=1):
        buffer.append(page)
        if pages % 25 == 0:  # persist every ~25k trades so interruptions lose little
            save_ohlc(data_dir, pair, interval, trades_to_ohlc(pl.concat(buffer), interval))
            buffer = []
            logger.info("Backfill %s @ %dm: %d pages fetched", pair, interval, pages)
    if buffer:
        save_ohlc(data_dir, pair, interval, trades_to_ohlc(pl.concat(buffer), interval))
    return len(load_ohlc(data_dir, pair, interval))


def summary(data_dir: Path) -> pl.DataFrame:
    """Summarise all locally stored series (pair, interval, range, candle count)."""

    rows = []
    ohlc_dir = data_dir / "ohlc"
    for path in sorted(ohlc_dir.glob("*.parquet")) if ohlc_dir.exists() else []:
        pair, _, interval = path.stem.rpartition("_")
        frame = pl.scan_parquet(path)
        stats = frame.select(
            pl.col("time").min().alias("start"),
            pl.col("time").max().alias("end"),
            pl.len().alias("candles"),
        ).collect()
        rows.append(
            {
                "pair": pair,
                "interval": int(interval),
                "start": stats["start"][0],
                "end": stats["end"][0],
                "candles": stats["candles"][0],
            }
        )
    schema = {
        "pair": pl.Utf8,
        "interval": pl.Int64,
        "start": pl.Datetime("us", "UTC"),
        "end": pl.Datetime("us", "UTC"),
        "candles": pl.UInt32,
    }
    return pl.DataFrame(rows, schema=schema) if rows else pl.DataFrame(schema=schema)
