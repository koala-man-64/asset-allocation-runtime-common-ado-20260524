from __future__ import annotations

import pandas as pd
import pytest

import asset_allocation_runtime_common.shared_core.symbol_availability as symbol_availability
from asset_allocation_runtime_common.shared_core.symbol_availability import EmptyProviderSymbolSetError


def test_sync_domain_availability_rejects_empty_provider_set_before_postgres(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_DSN", "postgresql://user:password@localhost/db")
    monkeypatch.setattr(
        symbol_availability,
        "_fetch_provider_symbols_df",
        lambda _provider: pd.DataFrame(columns=["Symbol"]),
    )

    def fail_connect(_dsn: str):
        raise AssertionError("Postgres should not be opened for an empty provider symbol set.")

    monkeypatch.setattr(symbol_availability, "connect", fail_connect)

    with pytest.raises(EmptyProviderSymbolSetError) as exc_info:
        symbol_availability.sync_domain_availability("market")

    assert exc_info.value.provider == "massive"
    assert exc_info.value.source_column == "source_massive"
    assert exc_info.value.domain == "market"


def test_normalize_massive_records_canonicalizes_vix_aliases_and_counts_resolutions() -> None:
    out = symbol_availability._normalize_massive_records(
        [
            {"ticker": "AAPL", "type": "CS"},
            {"ticker": "I:VIX", "type": "INDEX"},
            {"ticker": "I:VIX3M", "type": "INDEX"},
        ]
    )

    assert out["Symbol"].tolist() == ["AAPL", "^VIX", "^VIX3M"]
    assert out.attrs["alias_resolution_count"] == 2


def test_normalize_massive_records_skips_invalid_provider_symbols_and_counts_reasons() -> None:
    out = symbol_availability._normalize_massive_records(
        [
            {"ticker": "AAPL", "type": "CS"},
            {"ticker": "-", "type": "CS"},
            {"ticker": "N/A", "type": "CS"},
            {"ticker": "VIX", "type": "INDEX"},
            {"ticker": "I:UNKNOWN", "type": "INDEX"},
            {"ticker": "", "type": "CS"},
            {"ticker": "I:VIX", "type": "INDEX"},
        ]
    )

    assert out["Symbol"].tolist() == ["AAPL", "^VIX"]
    assert out.attrs["alias_resolution_count"] == 1
    assert out.attrs["alias_resolution_failure_count"] == 5
    assert out.attrs["provider_symbol_raw_count"] == 7
    assert out.attrs["provider_symbol_accepted_count"] == 2
    assert out.attrs["provider_symbol_reject_count"] == 5
    assert out.attrs["provider_symbol_reject_reasons"] == {
        "invalid": 2,
        "missing_symbol": 1,
        "unsupported": 2,
    }


def test_normalize_massive_records_returns_empty_with_reject_telemetry_when_all_invalid() -> None:
    out = symbol_availability._normalize_massive_records(
        [
            {"ticker": "-"},
            {"ticker": "N/A"},
            {"ticker": "VIX"},
        ]
    )

    assert out.empty
    assert out.attrs["provider_symbol_raw_count"] == 3
    assert out.attrs["provider_symbol_accepted_count"] == 0
    assert out.attrs["provider_symbol_reject_count"] == 3
    assert out.attrs["provider_symbol_reject_reasons"] == {"invalid": 2, "unsupported": 1}


def test_fetch_massive_symbols_df_rejects_all_invalid_provider_records(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMassiveGatewayClient:
        def __enter__(self) -> "FakeMassiveGatewayClient":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def get_tickers(self, **_kwargs: object) -> list[dict[str, object]]:
            return [{"ticker": "-"}, {"ticker": "N/A"}]

    monkeypatch.setattr(
        symbol_availability.MassiveGatewayClient,
        "from_env",
        staticmethod(lambda: FakeMassiveGatewayClient()),
    )

    with pytest.raises(EmptyProviderSymbolSetError) as exc_info:
        symbol_availability._fetch_massive_symbols_df()

    assert exc_info.value.provider == "massive"
    assert exc_info.value.source_column == "source_massive"
