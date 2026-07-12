"""Kraken client parsing and error handling via httpx.MockTransport."""

import json

import httpx
import pytest

from app import kraken


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.kraken.test")


def test_get_ohlc_parses_candles() -> None:
    payload = {
        "error": [],
        "result": {
            "XXBTZUSD": [
                [1704067200, "42000.0", "42500.0", "41800.0", "42300.0", "42250.1", "12.5", 340],
                [1704070800, "42300.0", "42800.0", "42100.0", "42700.0", "42600.2", "9.1", 290],
            ],
            "last": 1704070800,
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/0/public/OHLC"
        assert request.url.params["pair"] == "XBTUSD"
        assert request.url.params["interval"] == "60"
        return httpx.Response(200, json=payload)

    with _client(handler) as client:
        df = kraken.get_ohlc("XBTUSD", 60, client=client)

    assert df.height == 2
    assert df.columns == list(kraken.OHLC_SCHEMA)
    assert df["close"].to_list() == [42300.0, 42700.0]
    assert df["trades"].to_list() == [340, 290]


def test_get_ohlc_rejects_bad_interval() -> None:
    with pytest.raises(kraken.KrakenError, match="Unsupported interval"):
        kraken.get_ohlc("XBTUSD", 7)


def test_api_error_raises_kraken_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": ["EQuery:Unknown asset pair"]})

    with _client(handler) as client, pytest.raises(kraken.KrakenError, match="Unknown asset pair"):
        kraken.get_ohlc("NOPE", 60, client=client)


def test_get_trades_returns_cursor_and_rows() -> None:
    payload = {
        "error": [],
        "result": {
            "XXBTZUSD": [
                ["42000.1", "0.5", 1704067200.1234, "b", "l", "", 1],
                ["42001.2", "0.25", 1704067201.5678, "s", "m", "", 2],
            ],
            "last": "1704067201567800000",
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    with _client(handler) as client:
        df, last = kraken.get_trades("XBTUSD", 0, client=client)

    assert last == 1704067201567800000
    assert df["price"].to_list() == [42000.1, 42001.2]
    assert df["side"].to_list() == ["b", "s"]


def test_iter_trades_paginates_until_cursor_stalls() -> None:
    pages = [
        {
            "error": [],
            "result": {"XXBTZUSD": [["100.0", "1.0", 1000.0, "b", "l", "", 1]], "last": "2000000000000"},
        },
        {
            "error": [],
            "result": {"XXBTZUSD": [["101.0", "1.0", 2000.0, "s", "l", "", 2]], "last": "2000000000000"},  # stalls
        },
    ]
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        response = httpx.Response(200, json=pages[min(calls["n"], len(pages) - 1)])
        calls["n"] += 1
        return response

    with _client(handler) as client:
        chunks = list(kraken.iter_trades("XBTUSD", 0, client=client, sleep_s=0))

    assert len(chunks) == 2
    assert calls["n"] == 2


def test_retry_on_server_error_then_success() -> None:
    payload = {"error": [], "result": {"unixtime": 1704067200, "rfc1123": "..."}}
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, text="upstream unavailable")
        return httpx.Response(200, json=payload)

    with _client(handler) as client:
        assert kraken.get_server_time(client=client) == 1704067200
    assert calls["n"] == 2


def test_list_asset_pairs() -> None:
    payload = {
        "error": [],
        "result": {
            "XXBTZUSD": {"altname": "XBTUSD", "wsname": "XBT/USD", "base": "XXBT", "quote": "ZUSD"},
            "XETHZEUR": {"altname": "ETHEUR", "wsname": "ETH/EUR", "base": "XETH", "quote": "ZEUR"},
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    with _client(handler) as client:
        df = kraken.list_asset_pairs(client=client)

    assert df.height == 2
    assert df.sort("altname")["altname"].to_list() == ["ETHEUR", "XBTUSD"]


def test_malformed_response_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=json.loads('{"error": []}'))

    with _client(handler) as client, pytest.raises(kraken.KrakenError, match="missing 'result'"):
        kraken.get_server_time(client=client)
