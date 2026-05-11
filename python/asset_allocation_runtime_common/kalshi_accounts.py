from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from asset_allocation_contracts.kalshi_accounts import (
    KalshiAccountFreshness,
    KalshiAccountLimits,
    KalshiAccountSnapshot,
    KalshiBalance,
    KalshiBookSide,
    KalshiFill,
    KalshiFillsPage,
    KalshiHistoricalCutoff,
    KalshiLineage,
    KalshiOrdersPage,
    KalshiPage,
    KalshiPaginationTier,
    KalshiPositionsPage,
    KalshiProviderEnvironment,
    KalshiStreamFreshness,
    KalshiStreamState,
    KalshiWarning,
)
from asset_allocation_contracts.trade_desk import TradeBlotterRow, TradeOrder, TradePosition

READ_ENDPOINTS = {
    "/portfolio/balance",
    "/portfolio/positions",
    "/portfolio/orders",
    "/portfolio/fills",
    "/account/limits",
    "/historical/cutoff",
    "/historical/orders",
    "/historical/fills",
}

def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def source_payload_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def _payload_mapping(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    return dict(payload or {})


def _endpoint(endpoint: str) -> str:
    normalized = str(endpoint or "").strip()
    if normalized not in READ_ENDPOINTS:
        raise ValueError(f"Unsupported Kalshi read endpoint: {endpoint!r}.")
    return normalized


def _decimal(value: str | None, *, default: str = "0") -> Decimal:
    try:
        return Decimal(value if value is not None else default)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid fixed-point Kalshi value: {value!r}.") from exc


def _decimal_float(value: str | None, *, default: str = "0") -> float:
    return float(_decimal(value, default=default))


def _dollars_to_cents(value: str | None) -> float:
    return float(_decimal(value) * Decimal("100"))


def _action_to_trade_side(action: str | None, book_side: KalshiBookSide | None) -> str:
    normalized = str(action or "").strip().lower()
    if normalized in {"buy", "sell"}:
        return normalized
    return "buy" if book_side == "bid" else "sell"


def _order_type(order_type: str | None) -> str:
    normalized = str(order_type or "").strip().lower()
    return normalized if normalized in {"market", "limit", "stop", "stop_limit"} else "limit"


def _order_status(raw_status: str | None) -> str:
    normalized = str(raw_status or "").strip().lower()
    if normalized == "resting":
        return "accepted"
    if normalized in {"executed", "filled"}:
        return "filled"
    if normalized in {"canceled", "cancelled"}:
        return "cancelled"
    if normalized == "rejected":
        return "rejected"
    return "unknown_reconcile_required"


def _trade_environment(environment: KalshiProviderEnvironment) -> str:
    return "sandbox" if environment == "demo" else environment


def build_kalshi_lineage(
    *,
    sync_run_id: str,
    endpoint: str,
    source_payload: Any,
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
    cursor_in: str | None = None,
    cursor_out: str | None = None,
    page_number: int | None = None,
    tier: KalshiPaginationTier = "live",
    cutoff_field: str | None = None,
    cutoff_value: datetime | None = None,
) -> KalshiLineage:
    observed_at = source_observed_at or utc_now()
    return KalshiLineage(
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at or observed_at,
        source_payload_hash=source_payload_hash(source_payload),
        endpoint=_endpoint(endpoint),
        request_id=request_id,
        cursor_in=cursor_in,
        cursor_out=cursor_out,
        page_number=page_number,
        tier=tier,
        cutoff_field=cutoff_field,
        cutoff_value=cutoff_value,
    )


def normalize_kalshi_balance(
    payload: Mapping[str, Any],
    *,
    sync_run_id: str,
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
    subaccount: int = 0,
) -> KalshiBalance:
    raw = _payload_mapping(payload)
    return KalshiBalance.model_validate(
        {
            **raw,
            "subaccount": subaccount,
            "lineage": build_kalshi_lineage(
                sync_run_id=sync_run_id,
                endpoint="/portfolio/balance",
                source_payload=raw,
                source_observed_at=source_observed_at,
                ingested_at=ingested_at,
                request_id=request_id,
            ),
        }
    )


def normalize_kalshi_positions_page(
    payload: Mapping[str, Any] | None,
    *,
    sync_run_id: str,
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
    cursor_in: str | None = None,
    page_number: int = 0,
    limit: int | None = None,
    tier: KalshiPaginationTier = "live",
) -> KalshiPositionsPage:
    raw = _payload_mapping(payload)
    cursor_out = raw.get("cursor")
    lineage = build_kalshi_lineage(
        sync_run_id=sync_run_id,
        endpoint="/portfolio/positions",
        source_payload=raw,
        source_observed_at=source_observed_at,
        ingested_at=ingested_at,
        request_id=request_id,
        cursor_in=cursor_in,
        cursor_out=cursor_out,
        page_number=page_number,
        tier=tier,
    )
    return KalshiPositionsPage.model_validate(
        {
            "market_positions": [
                {**dict(position), "lineage": lineage} for position in raw.get("market_positions", []) or []
            ],
            "event_positions": [
                {**dict(position), "lineage": lineage} for position in raw.get("event_positions", []) or []
            ],
            "cursor": cursor_out,
            "page": KalshiPage(
                cursor=cursor_out,
                limit=limit,
                page_number=page_number,
                tier=tier,
                exhausted=not bool(cursor_out),
            ),
            "lineage": lineage,
        }
    )


def normalize_kalshi_orders_page(
    payload: Mapping[str, Any] | None,
    *,
    sync_run_id: str,
    endpoint: str = "/portfolio/orders",
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
    cursor_in: str | None = None,
    page_number: int = 0,
    limit: int | None = None,
    tier: KalshiPaginationTier = "live",
) -> KalshiOrdersPage:
    raw = _payload_mapping(payload)
    endpoint = _endpoint(endpoint)
    cursor_out = raw.get("cursor")
    lineage = build_kalshi_lineage(
        sync_run_id=sync_run_id,
        endpoint=endpoint,
        source_payload=raw,
        source_observed_at=source_observed_at,
        ingested_at=ingested_at,
        request_id=request_id,
        cursor_in=cursor_in,
        cursor_out=cursor_out,
        page_number=page_number,
        tier=tier,
    )
    return KalshiOrdersPage.model_validate(
        {
            "orders": [{**dict(order), "tier": tier, "lineage": lineage} for order in raw.get("orders", []) or []],
            "cursor": cursor_out,
            "page": KalshiPage(
                cursor=cursor_out,
                limit=limit,
                page_number=page_number,
                tier=tier,
                exhausted=not bool(cursor_out),
            ),
            "lineage": lineage,
        }
    )


def normalize_kalshi_fills_page(
    payload: Mapping[str, Any] | None,
    *,
    sync_run_id: str,
    endpoint: str = "/portfolio/fills",
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
    cursor_in: str | None = None,
    page_number: int = 0,
    limit: int | None = None,
    tier: KalshiPaginationTier = "live",
) -> KalshiFillsPage:
    raw = _payload_mapping(payload)
    endpoint = _endpoint(endpoint)
    cursor_out = raw.get("cursor")
    lineage = build_kalshi_lineage(
        sync_run_id=sync_run_id,
        endpoint=endpoint,
        source_payload=raw,
        source_observed_at=source_observed_at,
        ingested_at=ingested_at,
        request_id=request_id,
        cursor_in=cursor_in,
        cursor_out=cursor_out,
        page_number=page_number,
        tier=tier,
    )
    return KalshiFillsPage.model_validate(
        {
            "fills": [{**dict(fill), "tier": tier, "lineage": lineage} for fill in raw.get("fills", []) or []],
            "cursor": cursor_out,
            "page": KalshiPage(
                cursor=cursor_out,
                limit=limit,
                page_number=page_number,
                tier=tier,
                exhausted=not bool(cursor_out),
            ),
            "lineage": lineage,
        }
    )


def normalize_kalshi_account_limits(
    payload: Mapping[str, Any] | None,
    *,
    sync_run_id: str,
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
) -> KalshiAccountLimits | None:
    if payload is None:
        return None
    raw = _payload_mapping(payload)
    return KalshiAccountLimits.model_validate(
        {
            **raw,
            "lineage": build_kalshi_lineage(
                sync_run_id=sync_run_id,
                endpoint="/account/limits",
                source_payload=raw,
                source_observed_at=source_observed_at,
                ingested_at=ingested_at,
                request_id=request_id,
            ),
        }
    )


def normalize_kalshi_historical_cutoff(
    payload: Mapping[str, Any] | None,
    *,
    sync_run_id: str,
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    request_id: str | None = None,
) -> KalshiHistoricalCutoff | None:
    if payload is None:
        return None
    raw = _payload_mapping(payload)
    observed_at = source_observed_at or utc_now()
    return KalshiHistoricalCutoff.model_validate(
        {
            **raw,
            "observed_at": observed_at,
            "lineage": build_kalshi_lineage(
                sync_run_id=sync_run_id,
                endpoint="/historical/cutoff",
                source_payload=raw,
                source_observed_at=source_observed_at,
                ingested_at=ingested_at,
                request_id=request_id,
            ),
        }
    )


def freshness(
    state: KalshiStreamState,
    *,
    row_count: int = 0,
    as_of: datetime | None = None,
    cursor_exhausted: bool = False,
    stale_reason: str | None = None,
    warning_count: int = 0,
) -> KalshiStreamFreshness:
    return KalshiStreamFreshness(
        state=state,
        as_of=as_of or utc_now(),
        row_count=row_count,
        cursor_exhausted=cursor_exhausted,
        stale_reason=stale_reason,
        warning_count=warning_count,
    )


def normalize_kalshi_account_snapshot(
    *,
    account_id: str,
    environment: KalshiProviderEnvironment,
    sync_run_id: str,
    balance_payload: Mapping[str, Any],
    positions_payload: Mapping[str, Any] | None = None,
    orders_payload: Mapping[str, Any] | None = None,
    fills_payload: Mapping[str, Any] | None = None,
    account_limits_payload: Mapping[str, Any] | None = None,
    historical_cutoff_payload: Mapping[str, Any] | None = None,
    source_observed_at: datetime | None = None,
    ingested_at: datetime | None = None,
    subaccount: int = 0,
    warnings: list[KalshiWarning | Mapping[str, Any]] | None = None,
) -> KalshiAccountSnapshot:
    observed_at = source_observed_at or utc_now()
    balance = normalize_kalshi_balance(
        balance_payload,
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at,
        subaccount=subaccount,
    )
    positions = normalize_kalshi_positions_page(
        positions_payload,
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at,
    )
    orders = normalize_kalshi_orders_page(
        orders_payload,
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at,
    )
    fills = normalize_kalshi_fills_page(
        fills_payload,
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at,
    )
    account_limits = normalize_kalshi_account_limits(
        account_limits_payload,
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at,
    )
    historical_cutoff = normalize_kalshi_historical_cutoff(
        historical_cutoff_payload,
        sync_run_id=sync_run_id,
        source_observed_at=observed_at,
        ingested_at=ingested_at,
    )

    return KalshiAccountSnapshot(
        account_id=account_id,
        environment=environment,
        subaccount=subaccount,
        generated_at=ingested_at or observed_at,
        balance=balance,
        positions=positions,
        orders=orders,
        fills=fills,
        account_limits=account_limits,
        historical_cutoff=historical_cutoff,
        freshness=KalshiAccountFreshness(
            balance=freshness("fresh", row_count=1, as_of=observed_at, cursor_exhausted=True),
            positions=freshness(
                "fresh" if positions.page and positions.page.exhausted else "partial",
                row_count=len(positions.market_positions) + len(positions.event_positions),
                as_of=observed_at,
                cursor_exhausted=bool(positions.page and positions.page.exhausted),
            ),
            orders=freshness(
                "fresh" if orders.page and orders.page.exhausted else "partial",
                row_count=len(orders.orders),
                as_of=observed_at,
                cursor_exhausted=bool(orders.page and orders.page.exhausted),
            ),
            fills=freshness(
                "fresh" if fills.page and fills.page.exhausted else "partial",
                row_count=len(fills.fills),
                as_of=observed_at,
                cursor_exhausted=bool(fills.page and fills.page.exhausted),
            ),
            account_limits=freshness(
                "fresh" if account_limits is not None else "unknown",
                row_count=1 if account_limits is not None else 0,
                as_of=observed_at,
                cursor_exhausted=True,
            ),
            historical_cutoff=freshness(
                "fresh" if historical_cutoff is not None else "unknown",
                row_count=1 if historical_cutoff is not None else 0,
                as_of=observed_at,
                cursor_exhausted=True,
            ),
        ),
        warnings=[KalshiWarning.model_validate(warning) for warning in warnings or []],
    )


def project_kalshi_positions(snapshot: KalshiAccountSnapshot) -> list[TradePosition]:
    positions: list[TradePosition] = []
    for position in snapshot.positions.market_positions:
        positions.append(
            TradePosition(
                accountId=snapshot.account_id,
                symbol=position.ticker,
                assetClass="prediction_market",
                providerPositionId=f"{snapshot.account_id}:{position.ticker}",
                providerInstrumentId=position.ticker,
                outcomeSide="unknown",
                quantity=_decimal_float(position.position_fp),
                marketValue=_decimal_float(position.market_exposure_dollars),
                asOf=position.last_updated_ts or snapshot.generated_at,
                sourceObservedAt=position.lineage.source_observed_at if position.lineage else None,
                ingestedAt=position.lineage.ingested_at if position.lineage else None,
                syncRunId=position.lineage.sync_run_id if position.lineage else None,
                sourcePayloadHash=position.lineage.source_payload_hash if position.lineage else None,
            )
        )
    return positions


def project_kalshi_orders(snapshot: KalshiAccountSnapshot) -> list[TradeOrder]:
    orders: list[TradeOrder] = []
    for order in snapshot.orders.orders:
        orders.append(
            TradeOrder(
                orderId=order.client_order_id or order.order_id,
                accountId=snapshot.account_id,
                provider="kalshi",
                environment=_trade_environment(snapshot.environment),
                status=_order_status(order.status),
                symbol=order.ticker,
                side=_action_to_trade_side(order.action, order.book_side),
                orderType=_order_type(order.type),
                assetClass="prediction_market",
                clientRequestId=order.client_order_id,
                providerOrderId=order.order_id,
                providerInstrumentId=order.ticker,
                outcomeSide=order.outcome_side,
                rawProviderStatus=order.status,
                quantity=_decimal_float(order.initial_count_fp),
                limitPrice=_dollars_to_cents(order.yes_price_dollars or order.no_price_dollars),
                filledQuantity=_decimal_float(order.fill_count_fp),
                createdAt=order.created_time,
                updatedAt=order.last_update_time,
                sourceObservedAt=order.lineage.source_observed_at if order.lineage else None,
                ingestedAt=order.lineage.ingested_at if order.lineage else None,
                syncRunId=order.lineage.sync_run_id if order.lineage else None,
                sourcePayloadHash=order.lineage.source_payload_hash if order.lineage else None,
                reconciliationRequired=_order_status(order.status) == "unknown_reconcile_required",
            )
        )
    return orders


def project_kalshi_fills(snapshot: KalshiAccountSnapshot) -> list[TradeBlotterRow]:
    return [project_kalshi_fill(snapshot, fill) for fill in snapshot.fills.fills]


def project_kalshi_fill(snapshot: KalshiAccountSnapshot, fill: KalshiFill) -> TradeBlotterRow:
    return TradeBlotterRow(
        rowId=fill.fill_id,
        accountId=snapshot.account_id,
        provider="kalshi",
        environment=_trade_environment(snapshot.environment),
        eventType="fill",
        occurredAt=fill.created_time or snapshot.generated_at,
        orderId=fill.order_id,
        providerOrderId=fill.order_id,
        providerActivityId=fill.fill_id,
        providerActivityType="fill",
        providerInstrumentId=fill.market_ticker or fill.ticker,
        symbol=fill.market_ticker or fill.ticker,
        assetClass="prediction_market",
        side=_action_to_trade_side(fill.action, fill.book_side),
        outcomeSide=fill.outcome_side,
        status="filled",
        rawProviderStatus="fill",
        quantity=_decimal_float(fill.count_fp),
        price=_dollars_to_cents(fill.yes_price_dollars or fill.no_price_dollars),
        fees=_decimal_float(fill.fee_cost),
        sourceObservedAt=fill.lineage.source_observed_at if fill.lineage else None,
        ingestedAt=fill.lineage.ingested_at if fill.lineage else None,
        syncRunId=fill.lineage.sync_run_id if fill.lineage else None,
        sourcePayloadHash=fill.lineage.source_payload_hash if fill.lineage else None,
    )
