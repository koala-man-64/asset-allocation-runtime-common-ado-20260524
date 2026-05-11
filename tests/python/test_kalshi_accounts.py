from __future__ import annotations

from datetime import datetime, timezone

from asset_allocation_runtime_common.kalshi_accounts import (
    build_kalshi_lineage,
    normalize_kalshi_account_snapshot,
    normalize_kalshi_fills_page,
    normalize_kalshi_orders_page,
    project_kalshi_fills,
    project_kalshi_orders,
    project_kalshi_positions,
    source_payload_hash,
)


def _now() -> datetime:
    return datetime(2026, 5, 10, 18, 30, tzinfo=timezone.utc)


def _balance_payload() -> dict[str, object]:
    return {
        "balance": 12_345,
        "portfolio_value": 23_456,
        "updated_ts": 1_772_999_100,
        "balance_breakdown": [{"exchange_index": 0, "balance": "123.4500"}],
    }


def _positions_payload() -> dict[str, object]:
    return {
        "market_positions": [
            {
                "ticker": "kxnyc-26may10-t75",
                "total_traded_dollars": "12.3400",
                "position_fp": "10.50",
                "market_exposure_dollars": "6.1700",
                "realized_pnl_dollars": "-1.2500",
                "resting_orders_count": 2,
                "fees_paid_dollars": "0.0500",
                "last_updated_ts": "2026-05-10T18:00:00Z",
            }
        ],
        "event_positions": [
            {
                "event_ticker": "KXNYC-26MAY10",
                "total_cost_dollars": "12.3400",
                "total_cost_shares_fp": "10.50",
                "event_exposure_dollars": "6.1700",
                "realized_pnl_dollars": "0.0000",
                "fees_paid_dollars": "0.0500",
            }
        ],
        "cursor": "",
    }


def _orders_payload() -> dict[str, object]:
    return {
        "orders": [
            {
                "order_id": "order-001",
                "client_order_id": "client-001",
                "ticker": "KXNYC-26MAY10-T75",
                "side": "yes",
                "action": "buy",
                "outcome_side": "yes",
                "book_side": "bid",
                "type": "limit",
                "status": "resting",
                "yes_price_dollars": "0.5600",
                "no_price_dollars": "0.4400",
                "fill_count_fp": "1.00",
                "remaining_count_fp": "9.00",
                "initial_count_fp": "10.00",
                "created_time": "2026-05-10T18:00:00Z",
                "last_update_time": "2026-05-10T18:05:00Z",
            }
        ],
        "cursor": "",
    }


def _fills_payload() -> dict[str, object]:
    return {
        "fills": [
            {
                "fill_id": "fill-001",
                "trade_id": "trade-001",
                "order_id": "order-001",
                "ticker": "KXNYC-26MAY10-T75",
                "market_ticker": "KXNYC-26MAY10-T75",
                "side": "yes",
                "action": "buy",
                "outcome_side": "yes",
                "book_side": "bid",
                "count_fp": "1.00",
                "yes_price_dollars": "0.5600",
                "no_price_dollars": "0.4400",
                "is_taker": True,
                "fee_cost": "0.0100",
                "created_time": "2026-05-10T18:02:00Z",
                "subaccount_number": 0,
                "ts": 1_772_999_120,
            }
        ],
        "cursor": "",
    }


def test_source_payload_hash_is_stable_and_lineage_records_endpoint_cursor_and_tier() -> None:
    left = {"b": 2, "a": 1}
    right = {"a": 1, "b": 2}

    lineage = build_kalshi_lineage(
        sync_run_id="sync-001",
        endpoint="/historical/orders",
        source_payload=left,
        source_observed_at=_now(),
        ingested_at=_now(),
        request_id="req-001",
        cursor_in="cursor-in",
        cursor_out=None,
        page_number=3,
        tier="historical",
    )

    assert source_payload_hash(left) == source_payload_hash(right)
    assert lineage.endpoint == "/historical/orders"
    assert lineage.tier == "historical"
    assert lineage.cursor_in == "cursor-in"
    assert lineage.page_number == 3


def test_normalize_kalshi_account_snapshot_preserves_exact_provider_shapes() -> None:
    snapshot = normalize_kalshi_account_snapshot(
        account_id="kalshi-demo-subaccount-0",
        environment="demo",
        sync_run_id="sync-001",
        balance_payload=_balance_payload(),
        positions_payload=_positions_payload(),
        orders_payload=_orders_payload(),
        fills_payload=_fills_payload(),
        account_limits_payload={
            "usage_tier": "basic",
            "read": {"refill_rate": 100, "bucket_capacity": 500},
            "write": {"refill_rate": 10, "bucket_capacity": 100},
        },
        historical_cutoff_payload={
            "market_settled_ts": "2026-04-01T00:00:00Z",
            "trades_created_ts": "2026-04-02T00:00:00Z",
            "orders_updated_ts": "2026-04-03T00:00:00Z",
        },
        source_observed_at=_now(),
        ingested_at=_now(),
    )

    assert snapshot.balance.balance == 12_345
    assert snapshot.balance.portfolio_value == 23_456
    assert snapshot.positions.market_positions[0].position_fp == "10.50"
    assert snapshot.orders.orders[0].yes_price_dollars == "0.5600"
    assert snapshot.fills.fills[0].count_fp == "1.00"
    assert snapshot.freshness.positions.state == "fresh"
    assert snapshot.account_limits is not None
    assert snapshot.historical_cutoff is not None
    assert snapshot.positions.lineage is not None
    assert snapshot.positions.lineage.source_payload_hash.startswith("sha256:")


def test_project_kalshi_snapshot_to_trade_desk_secondary_views() -> None:
    snapshot = normalize_kalshi_account_snapshot(
        account_id="kalshi-demo-subaccount-0",
        environment="demo",
        sync_run_id="sync-001",
        balance_payload=_balance_payload(),
        positions_payload=_positions_payload(),
        orders_payload=_orders_payload(),
        fills_payload=_fills_payload(),
        source_observed_at=_now(),
        ingested_at=_now(),
    )

    positions = project_kalshi_positions(snapshot)
    orders = project_kalshi_orders(snapshot)
    fills = project_kalshi_fills(snapshot)

    assert positions[0].assetClass == "prediction_market"
    assert positions[0].symbol == "KXNYC-26MAY10-T75"
    assert positions[0].quantity == 10.5
    assert orders[0].environment == "sandbox"
    assert orders[0].status == "accepted"
    assert orders[0].limitPrice == 56.0
    assert orders[0].providerOrderId == "order-001"
    assert fills[0].environment == "sandbox"
    assert fills[0].eventType == "fill"
    assert fills[0].price == 56.0


def test_historical_normalizers_preserve_tier_and_cursor_exhaustion() -> None:
    orders = normalize_kalshi_orders_page(
        _orders_payload(),
        sync_run_id="sync-001",
        endpoint="/historical/orders",
        source_observed_at=_now(),
        ingested_at=_now(),
        page_number=1,
        tier="historical",
    )
    fills = normalize_kalshi_fills_page(
        _fills_payload(),
        sync_run_id="sync-001",
        endpoint="/historical/fills",
        source_observed_at=_now(),
        ingested_at=_now(),
        page_number=1,
        tier="historical",
    )

    assert orders.orders[0].tier == "historical"
    assert orders.page is not None and orders.page.exhausted is True
    assert fills.fills[0].tier == "historical"
    assert fills.page is not None and fills.page.exhausted is True
