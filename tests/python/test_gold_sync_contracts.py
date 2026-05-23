from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from asset_allocation_runtime_common.market_data import gold_column_lookup_catalog as lookup_catalog
from asset_allocation_runtime_common.shared_core import gold_sync_contracts as sync


def test_market_sync_config_includes_corporate_action_columns() -> None:
    config = sync.get_sync_config("market")
    prepared = sync._prepare_frame(  # type: ignore[attr-defined]
        pd.DataFrame(
            {
                "date": [pd.Timestamp("2026-02-28")],
                "symbol": ["aapl"],
                "dividend_amount": [0.25],
                "split_coefficient": [2.0],
                "is_dividend_day": [1],
                "is_split_day": [1],
            }
        ),
        config=config,
    )

    row = prepared.iloc[0]
    assert row["date"] == date(2026, 2, 28)
    assert row["symbol"] == "AAPL"
    assert "dividend_amount" in config.columns
    assert "split_coefficient" in config.columns
    assert "is_dividend_day" in config.integer_columns
    assert "is_split_day" in config.integer_columns
    assert float(row["dividend_amount"]) == 0.25
    assert float(row["split_coefficient"]) == 2.0
    assert int(row["is_dividend_day"]) == 1
    assert int(row["is_split_day"]) == 1


def test_market_lookup_catalog_covers_corporate_action_columns() -> None:
    market_columns = lookup_catalog.expected_gold_lookup_columns()["market_data"]

    assert "dividend_amount" in market_columns
    assert "split_coefficient" in market_columns
    assert "is_dividend_day" in market_columns
    assert "is_split_day" in market_columns


def test_market_sync_config_includes_daily_liquidity_columns() -> None:
    config = sync.get_sync_config("market")
    prepared = sync._prepare_frame(  # type: ignore[attr-defined]
        pd.DataFrame(
            {
                "date": [pd.Timestamp("2026-02-28")],
                "symbol": ["aapl"],
                "dist_prev_week_high_atr": [0.75],
                "position_in_20d_range": [0.65],
                "swept_sr_resistance_1": [1],
                "bars_since_bearish_sweep": [2],
                "bearish_confirm_after_sweep": [1],
                "amihud_20d": [0.0000123],
                "dollar_volume_20d": [1_500_000.0],
                "liquidity_stress_score": [1.25],
            }
        ),
        config=config,
    )

    row = prepared.iloc[0]
    assert "dist_prev_week_high_atr" in config.columns
    assert "position_in_20d_range" in config.columns
    assert "swept_sr_resistance_1" in config.integer_columns
    assert "bars_since_bearish_sweep" in config.integer_columns
    assert "bearish_confirm_after_sweep" in config.integer_columns
    assert int(row["swept_sr_resistance_1"]) == 1
    assert int(row["bars_since_bearish_sweep"]) == 2
    assert int(row["bearish_confirm_after_sweep"]) == 1
    assert row["amihud_20d"] == pytest.approx(0.0000123)
    assert row["dollar_volume_20d"] == pytest.approx(1_500_000.0)


def test_market_lookup_catalog_covers_daily_liquidity_columns() -> None:
    market_columns = lookup_catalog.expected_gold_lookup_columns()["market_data"]

    assert "dist_prev_week_high_atr" in market_columns
    assert "position_in_20d_range" in market_columns
    assert "swept_sr_resistance_1" in market_columns
    assert "bars_since_bearish_sweep" in market_columns
    assert "amihud_20d" in market_columns
    assert "liquidity_stress_score" in market_columns


def test_market_sync_config_includes_qmom_research_columns() -> None:
    config = sync.get_sync_config("market")
    prepared = sync._prepare_frame(  # type: ignore[attr-defined]
        pd.DataFrame(
            {
                "date": [pd.Timestamp("2026-02-28")],
                "symbol": ["aapl"],
                "qmom_adr_pct_20d": [0.041],
                "qmom_volume_ratio_1d_50d": [2.5],
                "qmom_range_contraction_5d_20d": [0.42],
                "qmom_breakout_close_above_20d_high": [1],
                "qmom_breakout_distance_20d_pct": [0.035],
                "qmom_trend_filter": [1],
                "qmom_daily_research_score": [82.5],
            }
        ),
        config=config,
    )

    row = prepared.iloc[0]
    assert "qmom_adr_pct_20d" in config.columns
    assert "qmom_breakout_close_above_20d_high" in config.integer_columns
    assert "qmom_trend_filter" in config.integer_columns
    assert row["qmom_adr_pct_20d"] == pytest.approx(0.041)
    assert int(row["qmom_breakout_close_above_20d_high"]) == 1
    assert row["qmom_daily_research_score"] == pytest.approx(82.5)


def test_market_lookup_catalog_covers_qmom_research_columns() -> None:
    market_columns = lookup_catalog.expected_gold_lookup_columns()["market_data"]

    for column in (
        "qmom_adr_pct_20d",
        "qmom_volume_ratio_1d_50d",
        "qmom_range_contraction_5d_20d",
        "qmom_breakout_close_above_20d_high",
        "qmom_breakout_distance_20d_pct",
        "qmom_trend_filter",
        "qmom_daily_research_score",
    ):
        assert column in market_columns


def test_market_sync_config_includes_runner_discovery_columns() -> None:
    config = sync.get_sync_config("market")
    prepared = sync._prepare_frame(  # type: ignore[attr-defined]
        pd.DataFrame(
            {
                "date": [pd.Timestamp("2026-02-28")],
                "symbol": ["aapl"],
                "runner_distance_to_20d_high_pct": [-0.012],
                "runner_distance_to_55d_high_pct": [-0.032],
                "runner_base_age_days": [14],
                "runner_volume_dryup_10d_50d": [0.56],
                "runner_close_location_value": [0.91],
                "runner_range_expansion_atr": [3.2],
                "runner_days_since_breakout": [1],
                "runner_breakout_hold_1d": [1],
                "runner_failed_breakout_1d": [0],
            }
        ),
        config=config,
    )

    row = prepared.iloc[0]
    assert "runner_distance_to_20d_high_pct" in config.columns
    assert "runner_base_age_days" in config.integer_columns
    assert "runner_days_since_breakout" in config.integer_columns
    assert "runner_breakout_hold_1d" in config.integer_columns
    assert "runner_failed_breakout_1d" in config.integer_columns
    assert row["runner_distance_to_20d_high_pct"] == pytest.approx(-0.012)
    assert int(row["runner_base_age_days"]) == 14
    assert int(row["runner_breakout_hold_1d"]) == 1


def test_market_lookup_catalog_covers_runner_discovery_columns() -> None:
    market_columns = lookup_catalog.expected_gold_lookup_columns()["market_data"]

    for column in (
        "runner_distance_to_20d_high_pct",
        "runner_distance_to_55d_high_pct",
        "runner_base_age_days",
        "runner_volume_dryup_10d_50d",
        "runner_close_location_value",
        "runner_range_expansion_atr",
        "runner_days_since_breakout",
        "runner_breakout_hold_1d",
        "runner_failed_breakout_1d",
    ):
        assert column in market_columns


def test_quiver_wall_street_bets_sync_config_uses_daily_symbol_date_contract() -> None:
    config = sync.get_sync_config("quiver-wall-street-bets")
    prepared = sync._prepare_frame(  # type: ignore[attr-defined]
        pd.DataFrame(
            {
                "as_of_date": [pd.Timestamp("2026-02-28")],
                "symbol": ["tsla"],
                "mentions_1d": [8],
                "mentions_30d": [42],
                "mentions_90d": [105],
                "active_symbol_count_1d": [1],
                "active_days_30d": [12],
                "active_days_90d": [28],
            }
        ),
        config=config,
    )

    row = prepared.iloc[0]
    assert config.table == "gold.quiver_wall_street_bets_daily"
    assert row["as_of_date"] == date(2026, 2, 28)
    assert row["symbol"] == "TSLA"
    assert int(row["mentions_1d"]) == 8
    assert int(row["mentions_30d"]) == 42
    assert int(row["active_symbol_count_1d"]) == 1
    assert int(row["active_days_90d"]) == 28


def test_quiver_insider_trading_sync_config_preserves_daily_activity_fields() -> None:
    config = sync.get_sync_config("quiver-insider-trading")
    prepared = sync._prepare_frame(  # type: ignore[attr-defined]
        pd.DataFrame(
            {
                "as_of_date": [pd.Timestamp("2026-02-28")],
                "symbol": ["nvda"],
                "buy_count_1d": [2],
                "buy_count_30d": [5],
                "buy_count_90d": [8],
                "sell_count_1d": [1],
                "sell_count_30d": [3],
                "sell_count_90d": [6],
                "notional_proxy_1d": [12500.25],
                "notional_proxy_30d": [28000.5],
                "notional_proxy_90d": [56000.75],
            }
        ),
        config=config,
    )

    row = prepared.iloc[0]
    assert config.table == "gold.quiver_insider_trading_daily"
    assert row["as_of_date"] == date(2026, 2, 28)
    assert row["symbol"] == "NVDA"
    assert int(row["buy_count_1d"]) == 2
    assert int(row["sell_count_1d"]) == 1
    assert float(row["notional_proxy_1d"]) == 12500.25


def test_quiver_lookup_catalog_covers_serving_tables() -> None:
    columns = lookup_catalog.expected_gold_lookup_columns()["quiver_wall_street_bets_daily"]

    assert "mentions_1d" in columns
    assert "mentions_30d" in columns
    assert "mentions_90d" in columns
    assert "active_symbol_count_1d" in columns
    assert "active_days_30d" in columns
    assert "active_days_90d" in columns


def test_quiver_congress_holdings_sync_config_exists_for_future_postgres_cutover() -> None:
    config = sync.get_sync_config("quiver-congress-holdings")

    assert config.table == "gold.quiver_congress_holdings_daily"
    assert config.date_column == "as_of_date"
    assert config.columns == (
        "as_of_date",
        "symbol",
        "holding_count_30d",
        "holding_count_90d",
        "active_days_30d",
        "active_days_90d",
    )


class _FakeCursor:
    def __init__(self, *, fetchall_rows=None) -> None:
        self.fetchall_rows = list(fetchall_rows or [])
        self.executed: list[tuple[str, object]] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute(self, sql: str, params=None) -> None:
        self.executed.append((sql, params))

    def fetchall(self):
        return list(self.fetchall_rows)


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return self._cursor


def test_upsert_sync_shard_state_writes_date_range_and_shard_key(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _FakeCursor()
    monkeypatch.setattr(sync, "connect", lambda _dsn: _FakeConnection(cursor))

    state = sync.upsert_sync_shard_state(
        "postgresql://test",
        domain="market",
        layout_version="symbol_hash_shard_v1",
        date_start="2026-05-01",
        date_end="2026-05-21",
        shard_key="symbol_hash_07",
        source_commit=123.0,
        status="shadow",
        row_count=100,
        symbol_count=12,
        deleted_rows=1,
        upserted_rows=99,
        source_manifest="system/market-layouts/gold/symbol_hash_shard_v1/manifest.json",
        source_hash="abc123",
    )

    assert state is not None
    assert state.date_start == date(2026, 5, 1)
    assert state.date_end == date(2026, 5, 21)
    assert state.shard_key == "symbol_hash_07"
    sql, params = cursor.executed[0]
    assert "INSERT INTO core.gold_sync_shard_state" in sql
    assert "ON CONFLICT (domain, layout_version, date_start, date_end, shard_key)" in sql
    assert params[:5] == (
        "market",
        "symbol_hash_shard_v1",
        date(2026, 5, 1),
        date(2026, 5, 21),
        "symbol_hash_07",
    )


def test_load_incomplete_sync_shard_state_returns_non_success_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _FakeCursor(
        fetchall_rows=[
            (
                "market",
                "symbol_hash_shard_v1",
                date(2026, 5, 1),
                date(2026, 5, 21),
                "symbol_hash_07",
                123.0,
                "retry_pending",
                100,
                12,
                1,
                99,
                "manifest.json",
                "abc123",
                "2026-05-22T00:00:00Z",
                "timeout",
            )
        ]
    )
    monkeypatch.setattr(sync, "connect", lambda _dsn: _FakeConnection(cursor))

    rows = sync.load_incomplete_sync_shard_state(
        "postgresql://test",
        domain="market",
        layout_version="symbol_hash_shard_v1",
    )

    assert rows[0]["status"] == "retry_pending"
    assert rows[0]["shard_key"] == "symbol_hash_07"
    sql, params = cursor.executed[0]
    assert "FROM core.gold_sync_shard_state" in sql
    assert "status <> 'success'" in sql
    assert params == ("market", "symbol_hash_shard_v1")


def test_validate_guarded_delete_scope_requires_date_and_symbol_or_shard() -> None:
    assert sync.validate_guarded_delete_scope(
        date_start="2026-05-01",
        date_end="2026-05-21",
        scope_symbols=["aapl"],
    ) == (date(2026, 5, 1), date(2026, 5, 21))
    assert sync.validate_guarded_delete_scope(
        date_start="2026-05-01",
        date_end="2026-05-21",
        shard_key="symbol_hash_07",
    ) == (date(2026, 5, 1), date(2026, 5, 21))

    with pytest.raises(ValueError, match="date_start and date_end"):
        sync.validate_guarded_delete_scope(date_start=None, date_end="2026-05-21", scope_symbols=["AAPL"])

    with pytest.raises(ValueError, match="scope_symbols or shard_key"):
        sync.validate_guarded_delete_scope(date_start="2026-05-01", date_end="2026-05-21")
