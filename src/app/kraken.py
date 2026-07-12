"""Minimal client for Kraken's public REST API.

Only public (unauthenticated) endpoints are used: server time, asset pairs,
OHLC candles and the paginated trade history. All responses are converted to
polars DataFrames so downstream code never touches raw JSON.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx  # type: ignore[import-not-found]  # Third-party package lacks type hints.
import polars as pl
from tenacity import (  # type: ignore[import-not-found]  # Third-party package lacks type hints.
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from .config import settings

logger = logging.getLogger(__name__)

#: Candle intervals supported by Kraken's OHLC endpoint, in minutes.
VALID_INTERVALS = (1, 5, 15, 30, 60, 240, 1440, 10080, 21600)

OHLC_SCHEMA = {
    "time": pl.Datetime("us", "UTC"),
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "vwap": pl.Float64,
    "volume": pl.Float64,
    "trades": pl.Int64,
}

TRADES_SCHEMA = {
    "time": pl.Datetime("us", "UTC"),
    "price": pl.Float64,
    "volume": pl.Float64,
    "side": pl.Utf8,
}


class KrakenError(Exception):
    """Raised when the Kraken API returns an error payload or malformed data."""


class _RetryableHTTPStatus(Exception):
    """Internal marker for HTTP statuses worth retrying (429/5xx)."""


@retry(
    reraise=True,
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=1, max=30),
    retry=retry_if_exception_type((httpx.RequestError, _RetryableHTTPStatus)),
)
def _get(path: str, params: dict[str, Any] | None = None, *, client: httpx.Client | None = None) -> dict[str, Any]:
    """Perform a GET against the public API and return the ``result`` object.

    Args:
        path: Endpoint path, e.g. ``/0/public/OHLC``.
        params: Query parameters.
        client: Optional preconfigured client (used by tests via MockTransport).

    Returns:
        The decoded ``result`` field of Kraken's response envelope.

    Raises:
        KrakenError: When the API reports an error or the payload is malformed.
    """

    def _do(c: httpx.Client) -> dict[str, Any]:
        response = c.get(path, params=params)
        if response.status_code == 429 or response.status_code >= 500:
            raise _RetryableHTTPStatus(f"HTTP {response.status_code} for {path}")
        response.raise_for_status()
        payload = response.json()
        if payload.get("error"):
            errors: list[str] = payload["error"]
            if any("EAPI:Rate limit" in e or "EGeneral:Temporary" in e for e in errors):
                raise _RetryableHTTPStatus(", ".join(errors))
            raise KrakenError(", ".join(errors))
        if "result" not in payload:
            raise KrakenError(f"Malformed response for {path}: missing 'result'")
        return payload["result"]

    if client is not None:
        return _do(client)
    headers = {"User-Agent": settings.user_agent}
    with httpx.Client(base_url=settings.kraken_api_url, headers=headers, timeout=settings.request_timeout_s) as c:
        return _do(c)


def get_server_time(*, client: httpx.Client | None = None) -> int:
    """Return Kraken's server time as a unix timestamp (seconds)."""

    result = _get("/0/public/Time", client=client)
    return int(result["unixtime"])


def list_asset_pairs(*, client: httpx.Client | None = None) -> pl.DataFrame:
    """Return tradable asset pairs as a DataFrame of (pair, altname, base, quote)."""

    result = _get("/0/public/AssetPairs", client=client)
    rows = [
        {
            "pair": key,
            "altname": info.get("altname", ""),
            "wsname": info.get("wsname", ""),
            "base": info.get("base", ""),
            "quote": info.get("quote", ""),
        }
        for key, info in result.items()
    ]
    return pl.DataFrame(rows).sort("altname")


def get_ohlc(
    pair: str,
    interval: int,
    since: int | None = None,
    *,
    client: httpx.Client | None = None,
) -> pl.DataFrame:
    """Fetch OHLC candles for ``pair``.

    Kraken returns at most the 720 most recent candles per interval; use the
    trade history (``iter_trades`` + ``data.trades_to_ohlc``) for deep history.

    Args:
        pair: Pair name or altname, e.g. ``XBTUSD``.
        interval: Candle size in minutes (one of ``VALID_INTERVALS``).
        since: Only return candles strictly after this unix timestamp (seconds).
        client: Optional preconfigured client.

    Returns:
        DataFrame with ``OHLC_SCHEMA`` columns, ascending by time.
    """

    if interval not in VALID_INTERVALS:
        raise KrakenError(f"Unsupported interval {interval}; expected one of {VALID_INTERVALS}")
    params: dict[str, Any] = {"pair": pair, "interval": interval}
    if since is not None:
        params["since"] = since
    result = _get("/0/public/OHLC", params, client=client)
    rows = _result_rows(result, pair)
    data = [
        {
            "time": int(r[0]) * 1_000_000,  # seconds -> microseconds
            "open": float(r[1]),
            "high": float(r[2]),
            "low": float(r[3]),
            "close": float(r[4]),
            "vwap": float(r[5]),
            "volume": float(r[6]),
            "trades": int(r[7]),
        }
        for r in rows
    ]
    df = pl.DataFrame(data, schema=OHLC_SCHEMA, orient="row") if data else pl.DataFrame(schema=OHLC_SCHEMA)
    return df.sort("time")


def get_trades(
    pair: str,
    since_ns: int = 0,
    *,
    client: httpx.Client | None = None,
) -> tuple[pl.DataFrame, int]:
    """Fetch one page (max 1000) of public trades for ``pair``.

    Args:
        pair: Pair name or altname.
        since_ns: Cursor in nanoseconds; pass the returned ``last`` to paginate.
        client: Optional preconfigured client.

    Returns:
        Tuple of (trades DataFrame with ``TRADES_SCHEMA``, next ``last`` cursor).
    """

    result = _get("/0/public/Trades", {"pair": pair, "since": since_ns}, client=client)
    last = int(result.get("last", since_ns))
    rows = _result_rows(result, pair)
    data = [
        {
            "time": int(float(r[2]) * 1_000_000),  # seconds (float) -> microseconds
            "price": float(r[0]),
            "volume": float(r[1]),
            "side": str(r[3]),
        }
        for r in rows
    ]
    df = pl.DataFrame(data, schema=TRADES_SCHEMA, orient="row") if data else pl.DataFrame(schema=TRADES_SCHEMA)
    return df, last


def iter_trades(
    pair: str,
    start_ns: int = 0,
    end_ns: int | None = None,
    *,
    client: httpx.Client | None = None,
    sleep_s: float | None = None,
):
    """Yield pages of trades from ``start_ns`` until ``end_ns`` (or now).

    Sleeps between pages to respect the public rate limit. Terminates when a
    page comes back empty or the cursor stops advancing.

    Yields:
        polars DataFrames with ``TRADES_SCHEMA`` columns.
    """

    sleep = settings.api_sleep_s if sleep_s is None else sleep_s
    cursor = start_ns
    while True:
        df, last = get_trades(pair, cursor, client=client)
        if df.is_empty():
            return
        yield df
        if last <= cursor:
            return
        cursor = last
        if end_ns is not None and cursor >= end_ns:
            return
        if sleep > 0:
            time.sleep(sleep)


def _result_rows(result: dict[str, Any], pair: str) -> list[list[Any]]:
    """Extract the row array for ``pair`` from a result dict keyed by pair alias."""

    for key, value in result.items():
        if key != "last" and isinstance(value, list):
            return value
    raise KrakenError(f"No data rows for pair {pair!r} in response")
