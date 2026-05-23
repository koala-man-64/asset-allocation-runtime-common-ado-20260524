from __future__ import annotations

import pytest

from asset_allocation_contracts.market_layout import (
    MARKET_LAYOUT_ALPHA26,
    MARKET_LAYOUT_DATE_PARTITIONED_V1,
    MARKET_LAYOUT_SYMBOL_HASH_SHARD_V1,
)
from asset_allocation_runtime_common.market_data import market_layout as layout


def test_market_layout_runtime_defaults_preserve_active_alpha26_behavior() -> None:
    settings = layout.market_layout_runtime_settings({})

    assert settings.bronze_layout_write == ("alpha26",)
    assert settings.silver_layout_read == "alpha26"
    assert settings.silver_layout_write == ("alpha26",)
    assert settings.gold_compute_partition == "alpha26"
    assert settings.postgres_sync_mode == "active"
    assert settings.shadow_write is False


def test_market_layout_runtime_parses_shadow_date_and_shard_flags() -> None:
    settings = layout.market_layout_runtime_settings(
        {
            "MARKET_BRONZE_LAYOUT_WRITE": "alpha26,date",
            "MARKET_SILVER_LAYOUT_READ": "date",
            "MARKET_SILVER_LAYOUT_WRITE": "alpha26,date,date",
            "MARKET_GOLD_COMPUTE_PARTITION": "symbol-hash-shard",
            "MARKET_POSTGRES_SYNC_MODE": "shadow",
            "MARKET_LAYOUT_SHADOW_WRITE": "true",
        }
    )

    assert settings.bronze_layout_write == ("alpha26", "date")
    assert settings.silver_layout_read == "date"
    assert settings.silver_layout_write == ("alpha26", "date")
    assert settings.gold_compute_partition == "symbol_hash_shard"
    assert settings.postgres_sync_mode == "shadow"
    assert settings.shadow_write is True


def test_market_layout_token_to_version_maps_operator_tokens_to_contract_versions() -> None:
    assert layout.market_layout_token_to_version("alpha26") == MARKET_LAYOUT_ALPHA26
    assert layout.market_layout_token_to_version("date") == MARKET_LAYOUT_DATE_PARTITIONED_V1
    assert layout.market_layout_token_to_version("symbol_hash_shard") == MARKET_LAYOUT_SYMBOL_HASH_SHARD_V1


def test_market_processed_state_key_includes_date_shard_symbol_and_processor() -> None:
    assert layout.market_processed_state_key(
        domain="market",
        observation_date="2026-05-21",
        symbol_hash_shard="symbol_hash_07",
        symbol="aapl",
        processor_version="silver-market-date-v1",
    ) == (
        "market|layout=date_partitioned_v1|date=2026-05-21|"
        "shard=symbol_hash_07|symbol=AAPL|processor=silver-market-date-v1"
    )


def test_invalid_market_layout_flags_fail_fast() -> None:
    with pytest.raises(ValueError, match="MARKET_BRONZE_LAYOUT_WRITE"):
        layout.market_bronze_layout_write_modes({"MARKET_BRONZE_LAYOUT_WRITE": "bucket"})

    with pytest.raises(ValueError, match="MARKET_POSTGRES_SYNC_MODE"):
        layout.market_postgres_sync_mode({"MARKET_POSTGRES_SYNC_MODE": "delete_everything"})
