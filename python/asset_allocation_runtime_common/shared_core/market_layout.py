from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from typing import Mapping

from asset_allocation_contracts.market_layout import (
    DEFAULT_MARKET_SYMBOL_HASH_SHARDS,
    MARKET_LAYOUT_ALPHA26,
    MARKET_LAYOUT_DATE_PARTITIONED_V1,
    MARKET_LAYOUT_SYMBOL_HASH_SHARD_V1,
    MarketLayoutManifest,
    market_symbol_hash_shard,
    market_symbol_hash_shard_key,
    normalize_market_date,
)


MARKET_LAYOUT_TOKEN_ALPHA26 = "alpha26"
MARKET_LAYOUT_TOKEN_DATE = "date"
MARKET_LAYOUT_TOKEN_SYMBOL_HASH_SHARD = "symbol_hash_shard"
MARKET_POSTGRES_SYNC_MODE_ACTIVE = "active"
MARKET_POSTGRES_SYNC_MODE_SHADOW = "shadow"

MARKET_BRONZE_LAYOUT_WRITE_ENV = "MARKET_BRONZE_LAYOUT_WRITE"
MARKET_SILVER_LAYOUT_READ_ENV = "MARKET_SILVER_LAYOUT_READ"
MARKET_SILVER_LAYOUT_WRITE_ENV = "MARKET_SILVER_LAYOUT_WRITE"
MARKET_GOLD_COMPUTE_PARTITION_ENV = "MARKET_GOLD_COMPUTE_PARTITION"
MARKET_POSTGRES_SYNC_MODE_ENV = "MARKET_POSTGRES_SYNC_MODE"
MARKET_LAYOUT_SHADOW_WRITE_ENV = "MARKET_LAYOUT_SHADOW_WRITE"

_BRONZE_WRITE_ALLOWED = frozenset({MARKET_LAYOUT_TOKEN_ALPHA26, MARKET_LAYOUT_TOKEN_DATE})
_SILVER_READ_ALLOWED = frozenset({MARKET_LAYOUT_TOKEN_ALPHA26, MARKET_LAYOUT_TOKEN_DATE})
_SILVER_WRITE_ALLOWED = frozenset({MARKET_LAYOUT_TOKEN_ALPHA26, MARKET_LAYOUT_TOKEN_DATE})
_GOLD_COMPUTE_ALLOWED = frozenset({MARKET_LAYOUT_TOKEN_ALPHA26, MARKET_LAYOUT_TOKEN_SYMBOL_HASH_SHARD})
_POSTGRES_SYNC_ALLOWED = frozenset({MARKET_POSTGRES_SYNC_MODE_ACTIVE, MARKET_POSTGRES_SYNC_MODE_SHADOW})


@dataclass(frozen=True)
class MarketLayoutRuntimeSettings:
    bronze_layout_write: tuple[str, ...]
    silver_layout_read: str
    silver_layout_write: tuple[str, ...]
    gold_compute_partition: str
    postgres_sync_mode: str
    shadow_write: bool


def _env_value(env: Mapping[str, str] | None, name: str) -> str | None:
    source = os.environ if env is None else env
    value = source.get(name)
    return None if value is None else str(value)


def _is_truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "t", "yes", "y", "on"}


def _normalize_token(value: str) -> str:
    return str(value or "").strip().lower().replace("-", "_")


def _parse_csv_modes(
    env: Mapping[str, str] | None,
    *,
    name: str,
    default: tuple[str, ...],
    allowed: frozenset[str],
) -> tuple[str, ...]:
    raw = _env_value(env, name)
    if raw is None or not raw.strip():
        return default
    modes: list[str] = []
    for item in raw.split(","):
        mode = _normalize_token(item)
        if not mode:
            continue
        if mode not in allowed:
            raise ValueError(f"{name} contains unsupported mode {item!r}. Allowed values: {sorted(allowed)}.")
        if mode not in modes:
            modes.append(mode)
    if not modes:
        return default
    return tuple(modes)


def _parse_single_mode(
    env: Mapping[str, str] | None,
    *,
    name: str,
    default: str,
    allowed: frozenset[str],
) -> str:
    raw = _env_value(env, name)
    mode = default if raw is None or not raw.strip() else _normalize_token(raw)
    if mode not in allowed:
        raise ValueError(f"{name} must be one of {sorted(allowed)}, got {raw!r}.")
    return mode


def market_bronze_layout_write_modes(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    return _parse_csv_modes(
        env,
        name=MARKET_BRONZE_LAYOUT_WRITE_ENV,
        default=(MARKET_LAYOUT_TOKEN_ALPHA26,),
        allowed=_BRONZE_WRITE_ALLOWED,
    )


def market_silver_layout_read_mode(env: Mapping[str, str] | None = None) -> str:
    return _parse_single_mode(
        env,
        name=MARKET_SILVER_LAYOUT_READ_ENV,
        default=MARKET_LAYOUT_TOKEN_ALPHA26,
        allowed=_SILVER_READ_ALLOWED,
    )


def market_silver_layout_write_modes(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    return _parse_csv_modes(
        env,
        name=MARKET_SILVER_LAYOUT_WRITE_ENV,
        default=(MARKET_LAYOUT_TOKEN_ALPHA26,),
        allowed=_SILVER_WRITE_ALLOWED,
    )


def market_gold_compute_partition_mode(env: Mapping[str, str] | None = None) -> str:
    return _parse_single_mode(
        env,
        name=MARKET_GOLD_COMPUTE_PARTITION_ENV,
        default=MARKET_LAYOUT_TOKEN_ALPHA26,
        allowed=_GOLD_COMPUTE_ALLOWED,
    )


def market_postgres_sync_mode(env: Mapping[str, str] | None = None) -> str:
    return _parse_single_mode(
        env,
        name=MARKET_POSTGRES_SYNC_MODE_ENV,
        default=MARKET_POSTGRES_SYNC_MODE_ACTIVE,
        allowed=_POSTGRES_SYNC_ALLOWED,
    )


def market_layout_shadow_write_enabled(env: Mapping[str, str] | None = None) -> bool:
    return _is_truthy(_env_value(env, MARKET_LAYOUT_SHADOW_WRITE_ENV))


def market_layout_runtime_settings(env: Mapping[str, str] | None = None) -> MarketLayoutRuntimeSettings:
    return MarketLayoutRuntimeSettings(
        bronze_layout_write=market_bronze_layout_write_modes(env),
        silver_layout_read=market_silver_layout_read_mode(env),
        silver_layout_write=market_silver_layout_write_modes(env),
        gold_compute_partition=market_gold_compute_partition_mode(env),
        postgres_sync_mode=market_postgres_sync_mode(env),
        shadow_write=market_layout_shadow_write_enabled(env),
    )


def market_layout_token_to_version(token: str) -> str:
    normalized = _normalize_token(token)
    if normalized == MARKET_LAYOUT_TOKEN_ALPHA26:
        return MARKET_LAYOUT_ALPHA26
    if normalized == MARKET_LAYOUT_TOKEN_DATE:
        return MARKET_LAYOUT_DATE_PARTITIONED_V1
    if normalized == MARKET_LAYOUT_TOKEN_SYMBOL_HASH_SHARD:
        return MARKET_LAYOUT_SYMBOL_HASH_SHARD_V1
    raise ValueError(f"Unsupported market layout token: {token!r}")


def market_processed_state_key(
    *,
    domain: str,
    observation_date: date | str,
    symbol_hash_shard: str,
    symbol: str,
    processor_version: str,
) -> str:
    clean_domain = str(domain or "").strip().lower().replace("_", "-")
    clean_date = normalize_market_date(observation_date)
    clean_shard = str(symbol_hash_shard or "").strip()
    clean_symbol = str(symbol or "").strip().upper()
    clean_processor = str(processor_version or "").strip()
    if not clean_domain:
        raise ValueError("domain must be non-empty.")
    if not clean_shard:
        raise ValueError("symbol_hash_shard must be non-empty.")
    if not clean_symbol:
        raise ValueError("symbol must be non-empty.")
    if not clean_processor:
        raise ValueError("processor_version must be non-empty.")
    return (
        f"{clean_domain}|layout={MARKET_LAYOUT_DATE_PARTITIONED_V1}|"
        f"date={clean_date}|shard={clean_shard}|symbol={clean_symbol}|processor={clean_processor}"
    )


__all__ = [
    "DEFAULT_MARKET_SYMBOL_HASH_SHARDS",
    "MARKET_BRONZE_LAYOUT_WRITE_ENV",
    "MARKET_GOLD_COMPUTE_PARTITION_ENV",
    "MARKET_LAYOUT_ALPHA26",
    "MARKET_LAYOUT_DATE_PARTITIONED_V1",
    "MARKET_LAYOUT_SHADOW_WRITE_ENV",
    "MARKET_LAYOUT_SYMBOL_HASH_SHARD_V1",
    "MARKET_LAYOUT_TOKEN_ALPHA26",
    "MARKET_LAYOUT_TOKEN_DATE",
    "MARKET_LAYOUT_TOKEN_SYMBOL_HASH_SHARD",
    "MARKET_POSTGRES_SYNC_MODE_ACTIVE",
    "MARKET_POSTGRES_SYNC_MODE_ENV",
    "MARKET_POSTGRES_SYNC_MODE_SHADOW",
    "MARKET_SILVER_LAYOUT_READ_ENV",
    "MARKET_SILVER_LAYOUT_WRITE_ENV",
    "MarketLayoutManifest",
    "MarketLayoutRuntimeSettings",
    "market_bronze_layout_write_modes",
    "market_gold_compute_partition_mode",
    "market_layout_runtime_settings",
    "market_layout_shadow_write_enabled",
    "market_layout_token_to_version",
    "market_postgres_sync_mode",
    "market_processed_state_key",
    "market_silver_layout_read_mode",
    "market_silver_layout_write_modes",
    "market_symbol_hash_shard",
    "market_symbol_hash_shard_key",
]
