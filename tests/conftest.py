import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest


def _ensure_src_on_path() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    src_path = repo_root / "src"
    if str(src_path) not in sys.path:
        sys.path.insert(0, str(src_path))


_ensure_src_on_path()

import httpx  # noqa: E402
import polars as pl  # noqa: E402


@pytest.fixture(autouse=True)
def fail_on_network_in_tests(monkeypatch: pytest.MonkeyPatch):
    """Unit tests must stay hermetic: any real HTTP connection attempt fails.

    Tests exercise HTTP code paths through ``httpx.MockTransport`` clients,
    which never reach the transport layer patched here.
    """

    def _blocked(self, *args, **kwargs):
        raise RuntimeError("Network access is disabled in unit tests — use httpx.MockTransport")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _blocked)


@pytest.fixture
def ohlc_frame() -> pl.DataFrame:
    """Deterministic synthetic candles: 300 hourly bars, up-down-up regime.

    Bars 0-99 trend up, 100-199 trend down, 200-299 trend up again — enough
    structure for crossover strategies to trade and for downtrend scans.
    """

    start = datetime(2024, 1, 1, tzinfo=UTC)
    closes: list[float] = []
    price = 100.0
    for i in range(300):
        drift = 0.6 if i < 100 else (-0.5 if i < 200 else 0.4)
        wiggle = 1.5 if i % 2 == 0 else -1.5
        price = max(price + drift + wiggle * (0.3 + (i % 5) / 10), 5.0)
        closes.append(round(price, 4))

    rows = []
    prev_close = 100.0
    for i, close in enumerate(closes):
        high = max(prev_close, close) * 1.005
        low = min(prev_close, close) * 0.995
        rows.append(
            {
                "time": start + timedelta(hours=i),
                "open": prev_close,
                "high": round(high, 4),
                "low": round(low, 4),
                "close": close,
                "vwap": round((high + low + close) / 3, 4),
                "volume": 10.0 + i % 7,
                "trades": 5 + i % 3,
            }
        )
        prev_close = close
    return pl.DataFrame(rows).with_columns(pl.col("time").dt.replace_time_zone("UTC"))
