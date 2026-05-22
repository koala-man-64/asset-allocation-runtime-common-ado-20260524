from __future__ import annotations

import httpx
import pytest

import asset_allocation_runtime_common.shared_core.massive_gateway_client as massive_module
from asset_allocation_runtime_common.shared_core.massive_gateway_client import (
    MassiveGatewayAuthError,
    MassiveGatewayClient,
    MassiveGatewayClientConfig,
    MassiveGatewayError,
    MassiveGatewayUnavailableError,
)


def _build_client(*, transport: httpx.BaseTransport, retry_attempts: int = 1) -> MassiveGatewayClient:
    http_client = httpx.Client(transport=transport, timeout=httpx.Timeout(5.0), trust_env=False)
    return MassiveGatewayClient(
        MassiveGatewayClientConfig(
            base_url="http://asset-allocation-api",
            api_scope="api://asset-allocation/.default",
            timeout_seconds=60.0,
            warmup_enabled=False,
            readiness_enabled=False,
            request_retry_attempts=retry_attempts,
            request_retry_base_delay_seconds=1.0,
            request_retry_max_delay_seconds=10.0,
        ),
        http_client=http_client,
        access_token_provider=lambda: "oidc-token",
    )


def test_massive_retries_transient_status_before_success(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"detail": "warming"})
        return httpx.Response(200, json={"results": [{"ticker": "AAPL"}]})

    monkeypatch.setattr(massive_module.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(massive_module.random, "uniform", lambda _start, _end: 0.0)

    client = _build_client(transport=httpx.MockTransport(handler), retry_attempts=2)
    try:
        payload = client.get_tickers()
    finally:
        client.close()

    assert payload == [{"ticker": "AAPL"}]
    assert calls == 2


def test_massive_auth_failure_is_not_retried() -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, json={"detail": "unauthorized"})

    client = _build_client(transport=httpx.MockTransport(handler), retry_attempts=3)
    try:
        with pytest.raises(MassiveGatewayAuthError):
            client.get_tickers()
    finally:
        client.close()

    assert calls == 1


def test_massive_unavailable_detail_and_payload_are_redacted() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "gateway unavailable apiKey=provider-secret"})

    client = _build_client(transport=httpx.MockTransport(handler), retry_attempts=1)
    try:
        with pytest.raises(MassiveGatewayUnavailableError) as exc_info:
            client.get_tickers()
    finally:
        client.close()

    assert "provider-secret" not in str(exc_info.value)
    assert "provider-secret" not in str(exc_info.value.detail)
    assert "provider-secret" not in str(exc_info.value.payload)


def test_get_currency_intraday_bars_calls_gateway_and_validates_response() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["params"] = dict(request.url.params)
        captured["authorization"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "symbol": "BTCUSD",
                "baseCurrency": "BTC",
                "providerSymbol": "X:BTCUSD",
                "quoteCurrency": "USD",
                "interval": "5m",
                "from": "2026-05-20T00:00:00Z",
                "to": "2026-05-20T00:15:00Z",
                "rowCount": 1,
                "rows": [
                    {
                        "timestamp": "2026-05-20T00:00:00Z",
                        "open": 101000.0,
                        "high": 101250.0,
                        "low": 100900.0,
                        "close": 101200.0,
                        "volume": 12.5,
                        "vwap": 101125.25,
                        "transactions": 42,
                        "providerTimestampMs": 1779235200000,
                    }
                ],
            },
        )

    client = _build_client(transport=httpx.MockTransport(handler))
    try:
        response = client.get_currency_intraday_bars(
            symbol="btc",
            interval="5m",
            from_timestamp="2026-05-20T00:00:00Z",
            to_timestamp="2026-05-20T00:15:00Z",
            adjusted=False,
            limit=100,
            pagination=False,
        )
    finally:
        client.close()

    assert captured["path"] == "/api/providers/massive/time-series/currency-bars"
    assert captured["authorization"] == "Bearer oidc-token"
    assert captured["params"] == {
        "symbol": "btc",
        "interval": "5m",
        "from": "2026-05-20T00:00:00Z",
        "to": "2026-05-20T00:15:00Z",
        "adjusted": "false",
        "limit": "100",
        "pagination": "false",
    }
    assert response.symbol == "BTCUSD"
    assert response.baseCurrency == "BTC"
    assert response.providerSymbol == "X:BTCUSD"
    assert response.interval == "5m"
    assert response.rowCount == 1
    assert response.rows[0].vwap == 101125.25
    assert response.rows[0].transactions == 42


def test_get_currency_intraday_bars_rejects_unexpected_gateway_payload() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ticker": "X:BTCUSD", "results": []})

    client = _build_client(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(MassiveGatewayError, match="Unexpected Massive currency intraday bars payload"):
            client.get_currency_intraday_bars(
                symbol="BTC",
                interval="1m",
                from_timestamp="2026-05-20T00:00:00Z",
                to_timestamp="2026-05-20T00:01:00Z",
            )
    finally:
        client.close()


def test_get_currency_intraday_bars_validates_required_query_fields() -> None:
    client = _build_client(transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={})))
    try:
        with pytest.raises(ValueError, match="symbol is required"):
            client.get_currency_intraday_bars(
                symbol=" ",
                interval="1m",
                from_timestamp="2026-05-20T00:00:00Z",
                to_timestamp="2026-05-20T00:01:00Z",
            )
        with pytest.raises(ValueError, match="interval must be one of"):
            client.get_currency_intraday_bars(
                symbol="BTC",
                interval="30m",  # type: ignore[arg-type]
                from_timestamp="2026-05-20T00:00:00Z",
                to_timestamp="2026-05-20T00:01:00Z",
            )
        with pytest.raises(ValueError, match="limit must be between"):
            client.get_currency_intraday_bars(
                symbol="BTC",
                interval="1m",
                from_timestamp="2026-05-20T00:00:00Z",
                to_timestamp="2026-05-20T00:01:00Z",
                limit=50001,
            )
    finally:
        client.close()
