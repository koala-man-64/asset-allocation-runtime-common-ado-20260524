from __future__ import annotations

import json
from typing import Any


def normalize_ranking_schema_config_payload(value: Any) -> dict[str, Any]:
    payload = _ranking_schema_config_payload(value)
    payload.pop("regimeGate", None)
    payload.pop("universeConfigName", None)
    payload.pop("universeConfigVersion", None)
    return payload


def extract_legacy_ranking_universe_config_name(value: Any) -> str | None:
    payload = _ranking_schema_config_payload(value)
    normalized = str(payload.get("universeConfigName") or "").strip()
    return normalized or None


def _ranking_schema_config_payload(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, str):
        loaded = json.loads(value)
        return dict(loaded) if isinstance(loaded, dict) else {}
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(exclude_none=True)
        return dict(dumped) if isinstance(dumped, dict) else {}
    if isinstance(value, dict):
        return json.loads(json.dumps(value))
    return dict(value or {})
