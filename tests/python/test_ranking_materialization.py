from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from asset_allocation_runtime_common.ranking_engine import service as service_module
from asset_allocation_runtime_common.ranking_engine.compat import normalize_ranking_schema_config_payload
from asset_allocation_runtime_common.ranking_engine.contracts import RankingSchemaConfig
from asset_allocation_runtime_common.ranking_engine.service import _compute_rankings_dataframe, _load_materialization_context
from asset_allocation_runtime_common.strategy_engine.contracts import StrategyConfig


def _universe(field: str = "market.close") -> dict[str, object]:
    return {
        "source": "postgres_gold",
        "root": {
            "kind": "group",
            "operator": "and",
            "clauses": [
                {
                    "kind": "condition",
                    "field": field,
                    "operator": "gt",
                    "value": 0,
                }
            ],
        },
    }


def _ranking_schema_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "universeConfigName": "quality-universe",
        "groups": [
            {
                "name": "momentum",
                "weight": 1,
                "factors": [
                    {
                        "name": "return",
                        "table": "market_data",
                        "column": "return_20d",
                        "weight": 1,
                        "direction": "desc",
                        "missingValuePolicy": "exclude",
                        "transforms": [],
                    }
                ],
                "transforms": [],
            }
        ],
        "overallTransforms": [],
    }
    payload.update(overrides)
    return payload


def _market_table_specs() -> dict[str, object]:
    return {
        "market_data": service_module.universe_service.UniverseTableSpec(
            name="market_data",
            as_of_column="date",
            columns={
                "close": service_module.universe_service.UniverseColumnSpec(
                    name="close",
                    data_type="double precision",
                    value_kind="number",
                    operators=("gt",),
                ),
                "return_20d": service_module.universe_service.UniverseColumnSpec(
                    name="return_20d",
                    data_type="double precision",
                    value_kind="number",
                    operators=("gt",),
                ),
            },
        )
    }


def test_ranking_schema_payload_normalization_strips_legacy_universe_name() -> None:
    normalized = normalize_ranking_schema_config_payload(
        _ranking_schema_payload(
            regimeGate={"blockedRegimes": ["high_volatility"]},
            universeConfigName="legacy-universe",
        )
    )

    assert "regimeGate" not in normalized
    assert "universeConfigName" not in normalized
    RankingSchemaConfig.model_validate(normalized)


def test_materialization_context_uses_component_refs_and_revision_pins(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, list[tuple[str, int | None]]] = {"ranking": [], "universe": []}

    class FakeRankingRepository:
        def __init__(self, _dsn: str) -> None:
            pass

        def get_ranking_schema_revision(self, name: str, version: int | None = None) -> dict[str, object] | None:
            captured["ranking"].append((name, version))
            return {"name": name, "version": version or 1, "config": _ranking_schema_payload()}

    class FakeUniverseRepository:
        def __init__(self, _dsn: str) -> None:
            pass

        def get_universe_config_revision(self, name: str, version: int | None = None) -> dict[str, object] | None:
            captured["universe"].append((name, version))
            return {"name": name, "version": version or 1, "config": _universe()}

    monkeypatch.setattr(service_module, "RankingRepository", FakeRankingRepository)
    monkeypatch.setattr(service_module, "UniverseRepository", FakeUniverseRepository)
    monkeypatch.setattr(service_module.universe_service, "_load_gold_table_specs", lambda _dsn: {})

    context = _load_materialization_context(
        "postgresql://test",
        "alpha",
        strategy_payload={
            "name": "alpha",
            "output_table_name": "alpha_rankings",
            "config": {
                "componentRefs": {
                    "ranking": {"name": "ref-ranking", "version": 9},
                    "universe": {"name": "ref-universe", "version": 11},
                },
                "rebalance": "monthly",
                "longOnly": True,
                "topN": 20,
            },
        },
    )

    assert context.ranking_schema_name == "ref-ranking"
    assert context.ranking_schema_version == 9
    assert captured["ranking"] == [("ref-ranking", 9)]
    assert captured["universe"] == [("ref-universe", 11)]


def test_materialization_context_rejects_component_ref_drift() -> None:
    with pytest.raises(ValueError, match="componentRefs\\.ranking\\.name conflicts with rankingSchemaName"):
        _load_materialization_context(
            "postgresql://test",
            "alpha",
            strategy_payload={
                "name": "alpha",
                "config": {
                    "rankingSchemaName": "flat-ranking",
                    "universeConfigName": "flat-universe",
                    "componentRefs": {
                        "ranking": {"name": "ref-ranking", "version": 9},
                        "universe": {"name": "flat-universe", "version": None},
                    },
                    "rebalance": "monthly",
                    "longOnly": True,
                    "topN": 20,
                },
            },
        )


def test_legacy_ranking_regime_gate_is_stripped_for_pure_signal_materialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = SimpleNamespace(**_universe())
    ranking_schema = RankingSchemaConfig.model_validate(
        normalize_ranking_schema_config_payload(
            _ranking_schema_payload(regimeGate={"blockedRegimes": ["high_volatility"]})
        )
    )

    monkeypatch.setattr(
        service_module,
        "_load_table_frames",
        lambda _dsn, **_kwargs: {
            "market_data": pd.DataFrame(
                {
                    "date": [date(2026, 3, 7), date(2026, 3, 7)],
                    "symbol": ["AAPL", "MSFT"],
                    "market_data__close": [20.0, 30.0],
                    "market_data__return_20d": [0.2, 0.1],
                }
            )
        },
    )

    ranked = _compute_rankings_dataframe(
        "postgresql://test",
        strategy_config=StrategyConfig.model_validate(
            {
                "universeConfigName": "large-cap",
                "rankingSchemaName": "quality",
                "rebalance": "monthly",
                "longOnly": True,
                "topN": 20,
            }
        ),
        ranking_schema=ranking_schema,
        start_date=date(2026, 3, 7),
        end_date=date(2026, 3, 7),
        table_specs=_market_table_specs(),
        strategy_universe=universe,
        ranking_universe=universe,
        required_columns={"market_data": {"close", "return_20d"}},
    )

    assert ranked[["symbol", "rank"]].to_dict("records") == [
        {"symbol": "AAPL", "rank": 1},
        {"symbol": "MSFT", "rank": 2},
    ]
