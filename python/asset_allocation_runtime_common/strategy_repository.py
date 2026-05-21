from __future__ import annotations

import json
from typing import Any

from asset_allocation_runtime_common.control_plane_transport import ControlPlaneRequestError, ControlPlaneTransport


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return int(value)


def _normalize_component_ref_pin(
    normalized: dict[str, Any],
    *,
    ref_key: str,
    legacy_name_key: str,
    legacy_version_key: str,
) -> None:
    component_refs = normalized.get("componentRefs")
    if not isinstance(component_refs, dict):
        return
    ref_payload = component_refs.get(ref_key)
    if not isinstance(ref_payload, dict):
        return

    ref_name = str(ref_payload.get("name") or "").strip()
    if not ref_name:
        return

    legacy_name = str(normalized.get(legacy_name_key) or "").strip()
    if legacy_name and legacy_name != ref_name:
        raise ValueError(f"componentRefs.{ref_key}.name conflicts with {legacy_name_key}.")
    normalized[legacy_name_key] = ref_name

    ref_version = _optional_int(ref_payload.get("version"))
    legacy_version = _optional_int(normalized.get(legacy_version_key))
    if ref_version is None:
        if legacy_version is not None:
            raise ValueError(f"componentRefs.{ref_key}.version conflicts with {legacy_version_key}.")
        normalized.pop(legacy_version_key, None)
        return
    if legacy_version is not None and legacy_version != ref_version:
        raise ValueError(f"componentRefs.{ref_key}.version conflicts with {legacy_version_key}.")
    normalized[legacy_version_key] = ref_version


def normalize_strategy_config_document(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        return {}

    normalized = json.loads(json.dumps(config))

    regime_policy = normalized.get("regimePolicy")
    if isinstance(regime_policy, dict):
        if regime_policy.get("enabled") is False:
            normalized.pop("regimePolicy", None)
        else:
            regime_policy.pop("enabled", None)
            normalized["regimePolicy"] = regime_policy
            if normalized.get("regimeSource") in (None, {}):
                normalized["regimeSource"] = {
                    "modelName": regime_policy.get("modelName") or "default-regime",
                    "modelVersion": regime_policy.get("modelVersion"),
                }

    raw_exits = normalized.get("exits")
    if isinstance(raw_exits, list):
        cleaned_exits: list[dict[str, Any]] = []
        for raw_rule in raw_exits:
            if not isinstance(raw_rule, dict):
                continue
            if raw_rule.get("enabled") is False:
                continue
            cleaned_rule = dict(raw_rule)
            cleaned_rule.pop("enabled", None)
            cleaned_exits.append(cleaned_rule)
        normalized["exits"] = cleaned_exits

    component_refs = normalized.get("componentRefs")
    if isinstance(component_refs, dict):
        for ref_key, legacy_name_key, legacy_version_key in (
            ("universe", "universeConfigName", "universeConfigVersion"),
            ("ranking", "rankingSchemaName", "rankingSchemaVersion"),
        ):
            _normalize_component_ref_pin(
                normalized,
                ref_key=ref_key,
                legacy_name_key=legacy_name_key,
                legacy_version_key=legacy_version_key,
            )

    return normalized


class StrategyRepository:
    def __init__(self, dsn: str | None = None, *, transport: ControlPlaneTransport | None = None):
        self.transport = transport or ControlPlaneTransport.from_env()
        self.dsn = dsn

    def get_strategy_config(self, name: str) -> dict[str, Any] | None:
        strategy = self.get_strategy(name)
        if not strategy:
            return None
        return normalize_strategy_config_document(strategy.get("config"))

    def get_strategy(self, name: str) -> dict[str, Any] | None:
        try:
            payload = self.transport.request_json("GET", f"/api/internal/strategies/{name}")
        except ControlPlaneRequestError as exc:
            if exc.status_code == 404:
                return None
            raise
        if isinstance(payload, dict):
            payload["config"] = normalize_strategy_config_document(payload.get("config"))
            return payload
        return None

    def list_strategies(self) -> list[dict[str, Any]]:
        payload = self.transport.request_json("GET", "/api/internal/strategies")
        return payload if isinstance(payload, list) else []

    def get_strategy_revision(self, name: str, version: int | None = None) -> dict[str, Any] | None:
        try:
            payload = self.transport.request_json(
                "GET",
                f"/api/internal/strategies/{name}/revision",
                params={"version": version} if version is not None else None,
            )
        except ControlPlaneRequestError as exc:
            if exc.status_code == 404:
                return None
            raise
        if isinstance(payload, dict):
            payload["config"] = normalize_strategy_config_document(payload.get("config"))
            return payload
        return None

    def save_strategy(self, *args, **kwargs) -> None:
        raise NotImplementedError("Jobs repo does not mutate strategy control-plane state directly.")

    def delete_strategy(self, *args, **kwargs) -> bool:
        raise NotImplementedError("Jobs repo does not mutate strategy control-plane state directly.")

