from __future__ import annotations

"""Provider-scoped symbol availability used by Bronze scheduling.

Bronze jobs sync provider listings into Postgres, then schedule only the domain
subset returned by ``get_domain_symbols(domain)`` instead of the raw merged
symbol universe.
"""

import json
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

import nasdaqdatalink
import pandas as pd

from asset_allocation_runtime_common.shared_core import core as mdc
from asset_allocation_runtime_common.shared_core.alpha_vantage_gateway_client import AlphaVantageGatewayClient
from asset_allocation_runtime_common.shared_core.massive_gateway_client import MassiveGatewayClient
from asset_allocation_runtime_common.shared_core.postgres import connect
from asset_allocation_runtime_common.shared_core.symbol_identity import (
    SymbolIdentityResolutionError,
    canonicalize_provider_symbol,
)

DomainName = Literal["market", "finance", "earnings", "price-target"]
ProviderName = Literal["massive", "alpha_vantage", "nasdaq"]

DOMAIN_PROVIDER_MAP: dict[DomainName, ProviderName] = {
    "market": "massive",
    "finance": "massive",
    "earnings": "alpha_vantage",
    "price-target": "nasdaq",
}
DOMAIN_SOURCE_COLUMN_MAP: dict[DomainName, str] = {
    "market": "source_massive",
    "finance": "source_massive",
    "earnings": "source_alpha_vantage",
    "price-target": "source_nasdaq",
}
PROVIDER_SOURCE_COLUMN_MAP: dict[ProviderName, str] = {
    "massive": "source_massive",
    "alpha_vantage": "source_alpha_vantage",
    "nasdaq": "source_nasdaq",
}
_MARKET_ALLOWED_ASSET_TYPES = frozenset({"STOCK", "ETF", "FUND", "CS", "ETS", "ETV", "ETN"})
_MARKET_REQUIRED_SYMBOLS = frozenset({"SPY", "^VIX", "^VIX3M"})
_ADVISORY_LOCK_KEYS: dict[str, tuple[int, int]] = {
    "source_massive": (11873, 42021),
    "source_alpha_vantage": (11873, 42022),
    "source_nasdaq": (11873, 42023),
}


@dataclass(frozen=True)
class SyncResult:
    provider: str
    source_column: str
    listed_count: int
    inserted_count: int
    disabled_count: int
    duration_ms: int
    lock_wait_ms: int
    alias_resolution_count: int = 0
    alias_resolution_failure_count: int = 0
    provider_symbol_raw_count: int = 0
    provider_symbol_accepted_count: int = 0
    provider_symbol_reject_count: int = 0
    provider_symbol_reject_reasons: dict[str, int] = field(default_factory=dict)


class SymbolAvailabilityError(RuntimeError):
    """Base error for provider-scoped symbol availability sync failures."""


class EmptyProviderSymbolSetError(SymbolAvailabilityError):
    """Raised when a provider returns no usable symbols for an availability sync."""

    def __init__(
        self,
        *,
        provider: ProviderName | str,
        source_column: str | None = None,
        domain: DomainName | str | None = None,
    ) -> None:
        parts = [f"provider={provider!r}"]
        if domain:
            parts.append(f"domain={domain!r}")
        if source_column:
            parts.append(f"source_column={source_column!r}")
        super().__init__("Provider symbol availability sync returned no symbols; refusing Postgres sync (" + ", ".join(parts) + ").")
        self.provider = str(provider)
        self.source_column = source_column
        self.domain = str(domain) if domain is not None else None


def _normalize_symbol(value: object) -> str:
    return str(value or "").strip().upper()


def _normalize_massive_symbol(value: object) -> str:
    return canonicalize_provider_symbol("massive", "market", value)


def _symbol_identity_reject_reason(exc: SymbolIdentityResolutionError) -> str:
    error = getattr(exc.result, "error", None)
    code = ""
    if isinstance(error, dict):
        code = str(error.get("code") or "").strip()
    else:
        code = str(getattr(error, "code", "") or "").strip()
    return code or exc.__class__.__name__


def _massive_record_attrs(
    *,
    raw_count: int,
    accepted_count: int,
    alias_resolution_count: int,
    reject_reasons: Counter[str],
) -> dict[str, object]:
    reject_reason_dict = {reason: int(count) for reason, count in sorted(reject_reasons.items())}
    reject_count = int(sum(reject_reason_dict.values()))
    return {
        "alias_resolution_count": int(alias_resolution_count),
        "alias_resolution_failure_count": reject_count,
        "provider_symbol_raw_count": int(raw_count),
        "provider_symbol_accepted_count": int(accepted_count),
        "provider_symbol_reject_count": reject_count,
        "provider_symbol_reject_reasons": reject_reason_dict,
    }


def _normalize_asset_type(value: object) -> str:
    return str(value or "").strip().upper()


def _normalize_bool_series(series: pd.Series | object, *, index: pd.Index) -> pd.Series:
    if not isinstance(series, pd.Series):
        return pd.Series(False, index=index, dtype=bool)
    lowered = series.astype(str).str.strip().str.lower()
    mask = lowered.isin({"1", "true", "t", "yes", "y", "on"})
    return mask.fillna(False).astype(bool)


def get_symbol_availability_mask(
    df: pd.DataFrame,
    provider: Literal["massive", "alpha_vantage", "nasdaq"],
) -> pd.Series:
    if df is None or df.empty:
        return pd.Series(dtype=bool)
    index = df.index
    if provider == "alpha_vantage":
        return _normalize_bool_series(df.get("source_alpha_vantage", False), index=index)

    column = PROVIDER_SOURCE_COLUMN_MAP[provider]
    return _normalize_bool_series(df.get(column, False), index=index)


def _normalize_massive_records(records: list[dict[str, object]]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    alias_resolution_count = 0
    raw_count = 0
    reject_reasons: Counter[str] = Counter()
    for record in records:
        if not isinstance(record, dict):
            reject_reasons["malformed_record"] += 1
            continue
        raw_count += 1
        raw_symbol = record.get("Symbol") or record.get("symbol") or record.get("ticker")
        normalized_raw = _normalize_symbol(raw_symbol)
        if not normalized_raw:
            reject_reasons["missing_symbol"] += 1
            continue
        try:
            symbol = _normalize_massive_symbol(raw_symbol)
        except SymbolIdentityResolutionError as exc:
            reject_reasons[_symbol_identity_reject_reason(exc)] += 1
            continue
        if symbol != normalized_raw:
            alias_resolution_count += 1
        rows.append(
            {
                "Symbol": symbol,
                "Name": record.get("Name") or record.get("name"),
                "Exchange": record.get("Exchange") or record.get("exchange") or record.get("primary_exchange"),
                "AssetType": record.get("AssetType") or record.get("asset_type") or record.get("type"),
                "source_massive": True,
            }
        )
    attrs = _massive_record_attrs(
        raw_count=raw_count,
        accepted_count=len(rows),
        alias_resolution_count=alias_resolution_count,
        reject_reasons=reject_reasons,
    )
    if not rows:
        out = pd.DataFrame(columns=["Symbol", "Name", "Exchange", "AssetType", "source_massive"])
        out.attrs.update(attrs)
        return out
    out = pd.DataFrame(rows)
    out["Symbol"] = out["Symbol"].astype(str).str.strip().str.upper()
    out = out[out["Symbol"].ne("")]
    out = out.drop_duplicates(subset=["Symbol"]).reset_index(drop=True)
    attrs["provider_symbol_accepted_count"] = int(len(out))
    out.attrs.update(attrs)
    return out


def _market_domain_eligibility_mask(df: pd.DataFrame) -> pd.Series:
    if df is None or df.empty:
        return pd.Series(dtype=bool)
    index = df.index
    asset_type_series = df.get("AssetType")
    if isinstance(asset_type_series, pd.Series):
        asset_type_mask = asset_type_series.apply(_normalize_asset_type).isin(_MARKET_ALLOWED_ASSET_TYPES)
    else:
        asset_type_mask = pd.Series(False, index=index, dtype=bool)
    symbol_series = df.get("Symbol")
    if isinstance(symbol_series, pd.Series):
        required_symbol_mask = symbol_series.apply(_normalize_symbol).isin(_MARKET_REQUIRED_SYMBOLS)
    else:
        required_symbol_mask = pd.Series(False, index=index, dtype=bool)
    return (asset_type_mask | required_symbol_mask).fillna(False).astype(bool)


def _market_excluded_asset_type_breakdown(df: pd.DataFrame, *, eligible_mask: pd.Series) -> dict[str, int]:
    if df is None or df.empty:
        return {}
    excluded = df[~eligible_mask].copy()
    if excluded.empty:
        return {}
    symbol_series = excluded.get("Symbol")
    if isinstance(symbol_series, pd.Series):
        excluded = excluded[~symbol_series.apply(_normalize_symbol).isin(_MARKET_REQUIRED_SYMBOLS)].copy()
    if excluded.empty:
        return {}
    asset_type_series = excluded.get("AssetType")
    if isinstance(asset_type_series, pd.Series):
        normalized = asset_type_series.apply(_normalize_asset_type).replace("", "UNKNOWN").fillna("UNKNOWN")
    else:
        normalized = pd.Series("UNKNOWN", index=excluded.index, dtype="object")
    counts = normalized.value_counts()
    return {str(name): int(count) for name, count in counts.items()}


def _fetch_massive_symbols_df() -> pd.DataFrame:
    with MassiveGatewayClient.from_env() as client:
        records = client.get_tickers(market="stocks", locale="us", active=True)
    df = _normalize_massive_records(records)
    if df.empty:
        raise EmptyProviderSymbolSetError(provider="massive", source_column="source_massive")
    return df


def _fetch_alpha_vantage_symbols_df() -> pd.DataFrame:
    with AlphaVantageGatewayClient.from_env() as client:
        csv_text = client.get_listing_status_csv(state="active")
    df = mdc._parse_alpha_vantage_listing_status_csv(str(csv_text))
    if df.empty:
        raise EmptyProviderSymbolSetError(provider="alpha_vantage", source_column="source_alpha_vantage")
    df["source_alpha_vantage"] = True
    return df


def _fetch_price_target_symbols_df() -> pd.DataFrame:
    api_key = str(os.environ.get("NASDAQ_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("NASDAQ_API_KEY is required for Nasdaq price-target symbol sync.")
    nasdaqdatalink.ApiConfig.api_key = api_key
    df = nasdaqdatalink.get_table("ZACKS/TP", paginate=True, qopts={"columns": ["ticker"]})
    if df is None or df.empty or "ticker" not in df.columns:
        raise EmptyProviderSymbolSetError(provider="nasdaq", source_column="source_nasdaq")
    out = pd.DataFrame({"Symbol": df["ticker"].astype(str).str.strip().str.upper()})
    out = out[out["Symbol"].ne("")]
    out = out.drop_duplicates(subset=["Symbol"]).reset_index(drop=True)
    out["source_nasdaq"] = True
    if out.empty:
        raise EmptyProviderSymbolSetError(provider="nasdaq", source_column="source_nasdaq")
    return out


def _fetch_provider_symbols_df(provider: ProviderName) -> pd.DataFrame:
    if provider == "massive":
        return _fetch_massive_symbols_df()
    if provider == "alpha_vantage":
        return _fetch_alpha_vantage_symbols_df()
    if provider == "nasdaq":
        return _fetch_price_target_symbols_df()
    raise ValueError(f"Unsupported provider={provider!r}")


def _provider_sync_payload(*, domain: DomainName, result: SyncResult) -> dict[str, object]:
    return {
        "symbol_availability": {
            "domain": domain,
            "provider": result.provider,
            "source_column": result.source_column,
            "listed_count": int(result.listed_count),
            "inserted_count": int(result.inserted_count),
            "disabled_count": int(result.disabled_count),
            "duration_ms": int(result.duration_ms),
            "lock_wait_ms": int(result.lock_wait_ms),
            "alias_resolution_count": int(result.alias_resolution_count),
            "alias_resolution_failure_count": int(result.alias_resolution_failure_count),
            "provider_symbol_raw_count": int(result.provider_symbol_raw_count),
            "provider_symbol_accepted_count": int(result.provider_symbol_accepted_count),
            "provider_symbol_reject_count": int(result.provider_symbol_reject_count),
            "provider_symbol_reject_reasons": dict(result.provider_symbol_reject_reasons),
            "refreshed_at": pd.Timestamp.utcnow().isoformat(),
        }
    }


def _format_reject_reasons(reasons: dict[str, int]) -> str:
    if not reasons:
        return "none"
    return ", ".join(f"{reason}={int(count)}" for reason, count in sorted(reasons.items()))


def _apply_availability_sync(cur, *, df_symbols: pd.DataFrame, source_column: str) -> tuple[int, int]:
    mdc._ensure_symbols_tables(cur)
    symbols = [
        _normalize_symbol(symbol)
        for symbol in df_symbols.get("Symbol", pd.Series(dtype="object")).tolist()
        if _normalize_symbol(symbol)
    ]
    symbols = list(dict.fromkeys(symbols))
    if not symbols:
        raise EmptyProviderSymbolSetError(provider=source_column, source_column=source_column)

    cur.execute("CREATE TEMP TABLE tmp_symbol_availability (symbol TEXT PRIMARY KEY) ON COMMIT DROP;")
    cur.executemany(
        "INSERT INTO tmp_symbol_availability(symbol) VALUES (%s) ON CONFLICT DO NOTHING;",
        [(symbol,) for symbol in symbols],
    )
    cur.execute(
        f"""
        SELECT COUNT(*)
        FROM {mdc._SYMBOLS_TABLE} AS s
        INNER JOIN tmp_symbol_availability AS t
          ON t.symbol = s.symbol;
        """
    )
    row = cur.fetchone()
    existing_count = int(row[0] or 0) if row else 0

    mdc.upsert_symbols_to_db(df_symbols, cur=cur)

    set_false = f"{source_column} = FALSE, updated_at = now()"
    current_true = f"COALESCE(s.{source_column}, FALSE)"

    cur.execute(
        f"""
        UPDATE {mdc._SYMBOLS_TABLE} AS s
        SET {set_false}
        WHERE {current_true}
          AND NOT EXISTS (
              SELECT 1
              FROM tmp_symbol_availability AS t
              WHERE t.symbol = s.symbol
          );
        """
    )
    disabled_count = int(getattr(cur, "rowcount", 0) or 0)
    inserted_count = max(0, len(symbols) - existing_count)
    return inserted_count, disabled_count


def get_domain_symbols(domain: DomainName) -> pd.DataFrame:
    """Return the Postgres-backed symbol subset available for a Bronze domain."""
    provider = DOMAIN_PROVIDER_MAP[domain]
    df = mdc.get_symbols_from_db()
    if df is None:
        raise RuntimeError("Postgres symbol availability state is unavailable.")
    if df.empty:
        return df
    mask = get_symbol_availability_mask(df, provider)
    domain_df = df[mask].copy().reset_index(drop=True)
    if domain != "market" or domain_df.empty:
        return domain_df

    eligible_mask = _market_domain_eligibility_mask(domain_df)
    excluded_count = int((~eligible_mask).sum())
    if excluded_count:
        breakdown = _market_excluded_asset_type_breakdown(domain_df, eligible_mask=eligible_mask)
        breakdown_text = ", ".join(f"{asset_type}={count}" for asset_type, count in breakdown.items()) or "UNKNOWN=0"
        mdc.write_line(
            "Market domain eligibility filter excluded "
            f"{excluded_count} symbols by asset_type: {breakdown_text}"
        )
    return domain_df[eligible_mask].copy().reset_index(drop=True)


def sync_domain_availability(domain: DomainName) -> SyncResult:
    """Refresh the provider-scoped availability set for a Bronze domain."""
    provider = DOMAIN_PROVIDER_MAP[domain]
    source_column = DOMAIN_SOURCE_COLUMN_MAP[domain]
    dsn = str(os.environ.get("POSTGRES_DSN") or "").strip()
    if not dsn:
        raise RuntimeError("POSTGRES_DSN is required for symbol availability sync.")

    started = time.perf_counter()
    df_symbols = _fetch_provider_symbols_df(provider)
    df_symbols = df_symbols.copy()
    listed_count = int(len(df_symbols))
    if listed_count <= 0:
        raise EmptyProviderSymbolSetError(provider=provider, source_column=source_column, domain=domain)
    provider_symbol_raw_count = int(df_symbols.attrs.get("provider_symbol_raw_count", listed_count) or listed_count)
    provider_symbol_accepted_count = int(df_symbols.attrs.get("provider_symbol_accepted_count", listed_count) or listed_count)
    provider_symbol_reject_count = int(df_symbols.attrs.get("provider_symbol_reject_count", 0) or 0)
    provider_symbol_reject_reasons = dict(df_symbols.attrs.get("provider_symbol_reject_reasons", {}) or {})
    if provider_symbol_reject_count:
        mdc.write_line(
            "Symbol availability provider records rejected: "
            f"provider={provider} domain={domain} accepted={provider_symbol_accepted_count} "
            f"rejected={provider_symbol_reject_count} reasons={_format_reject_reasons(provider_symbol_reject_reasons)}"
        )

    lock_key = _ADVISORY_LOCK_KEYS[source_column]
    with connect(dsn) as conn:
        with conn.cursor() as cur:
            lock_started = time.perf_counter()
            cur.execute("SELECT pg_advisory_lock(%s, %s);", lock_key)
            lock_wait_ms = int((time.perf_counter() - lock_started) * 1000)
            try:
                inserted_count, disabled_count = _apply_availability_sync(
                    cur,
                    df_symbols=df_symbols,
                    source_column=source_column,
                )
                result = SyncResult(
                    provider=provider,
                    source_column=source_column,
                    listed_count=listed_count,
                    inserted_count=inserted_count,
                    disabled_count=disabled_count,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    lock_wait_ms=lock_wait_ms,
                    alias_resolution_count=int(df_symbols.attrs.get("alias_resolution_count", 0) or 0),
                    alias_resolution_failure_count=int(df_symbols.attrs.get("alias_resolution_failure_count", 0) or 0),
                    provider_symbol_raw_count=provider_symbol_raw_count,
                    provider_symbol_accepted_count=provider_symbol_accepted_count,
                    provider_symbol_reject_count=provider_symbol_reject_count,
                    provider_symbol_reject_reasons=provider_symbol_reject_reasons,
                )
                cur.execute(
                    f"""
                    INSERT INTO {mdc._SYMBOL_SYNC_STATE_TABLE}(id, last_refreshed_at, last_refreshed_sources, last_refresh_error)
                    VALUES (1, now(), %s, NULL)
                    ON CONFLICT (id) DO UPDATE
                    SET last_refreshed_at = EXCLUDED.last_refreshed_at,
                        last_refreshed_sources = EXCLUDED.last_refreshed_sources,
                        last_refresh_error = NULL;
                    """,
                    (json.dumps(_provider_sync_payload(domain=domain, result=result)),),
                )
                return result
            finally:
                cur.execute("SELECT pg_advisory_unlock(%s, %s);", lock_key)
