from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from asset_allocation_runtime_common.backtesting.runtime_engine import (
    RebalanceTarget,
    ResolvedBacktestDefinition,
    _apply_position_regime_target_quantities,
    _build_snapshot_symbol_index,
    _execution_settings_from_run,
    _score_snapshot,
    _strategy_regime_playbook_decision,
    _target_quantities_for_pending_targets,
    resolve_backtest_definition_for_run,
    resolve_backtest_definition_from_config,
    validate_backtest_submission,
)
from asset_allocation_runtime_common.ranking_engine.contracts import RankingSchemaConfig
from asset_allocation_runtime_common.strategy_engine.contracts import StrategyConfig
from asset_allocation_runtime_common.strategy_engine.position_state import PositionState


def _sample_universe() -> SimpleNamespace:
    return SimpleNamespace(
        source="postgres_gold",
        root={
            "kind": "group",
            "operator": "and",
            "clauses": [
                {
                    "kind": "condition",
                    "field": "market.close",
                    "operator": "gt",
                    "value": 1,
                }
            ],
        },
    )


def _definition_with_position_policy(
    position_policy: dict[str, object],
    *,
    top_n: int = 3,
) -> ResolvedBacktestDefinition:
    universe = _sample_universe()
    raw_config = {
        "universeConfigName": "large-cap-quality",
        "rebalance": "weekly",
        "longOnly": True,
        "topN": top_n,
        "lookbackWindow": 20,
        "holdingPeriod": 5,
        "costModel": "default",
        "rankingSchemaName": "quality",
        "intrabarConflictPolicy": "stop_first",
        "positionPolicy": position_policy,
        "exits": [],
    }
    return ResolvedBacktestDefinition(
        strategy_name="mom-spy-res",
        strategy_version=3,
        strategy_config=StrategyConfig.model_validate(raw_config),
        strategy_config_raw=raw_config,
        strategy_universe=universe,
        ranking_schema_name="quality",
        ranking_schema_version=7,
        ranking_schema=RankingSchemaConfig.model_validate(
            {
                "universeConfigName": "large-cap-quality",
                "groups": [
                    {
                        "name": "quality",
                        "weight": 1,
                        "factors": [
                            {
                                "name": "f1",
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
        ),
        ranking_universe_name="large-cap-quality",
        ranking_universe_version=5,
        ranking_universe=universe,
    )


def _ranking_snapshot() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": [pd.Timestamp("2026-03-03T14:30:00Z")] * 4,
            "symbol": ["MSFT", "AAPL", "NVDA", "GOOG"],
            "market_data__close": [10.0, 10.0, 10.0, 10.0],
            "market_data__return_20d": [0.5, 0.6, 0.2, 0.4],
        }
    )


def test_score_snapshot_applies_position_policy_limits() -> None:
    ranked = _score_snapshot(
        _ranking_snapshot(),
        definition=_definition_with_position_policy(
            {
                "targetPositionSize": {"mode": "pct_of_allocatable_capital", "value": 30},
                "maxPositionSize": {"mode": "pct_of_allocatable_capital", "value": 20},
                "maxOpenPositions": 2,
            }
        ),
        rebalance_ts=datetime(2026, 3, 3, 14, 30, tzinfo=timezone.utc),
    )

    selected = ranked[ranked["selected"]]
    assert selected["symbol"].tolist() == ["AAPL", "MSFT"]
    assert selected["target_weight"].tolist() == pytest.approx([0.2, 0.2])


def test_target_quantities_reject_long_only_overallocation() -> None:
    snapshot_index = _build_snapshot_symbol_index(
        pd.DataFrame(
            [
                {"symbol": "AAPL", "market_data__open": 100.0},
                {"symbol": "MSFT", "market_data__open": 100.0},
            ]
        )
    )

    with pytest.raises(ValueError, match="exceeds available strategy capital"):
        _target_quantities_for_pending_targets(
            {
                "AAPL": RebalanceTarget(target_weight=0.0, target_notional=60_000.0),
                "MSFT": RebalanceTarget(target_weight=0.0, target_notional=50_000.0),
            },
            snapshot_index=snapshot_index,
            market_equity_open=100_000.0,
            definition=_definition_with_position_policy(
                {"targetPositionSize": {"mode": "notional_base_ccy", "value": 60_000}},
                top_n=2,
            ),
        )


def test_position_regime_gate_target_quantities_are_reduce_only() -> None:
    positions = {
        "MSFT": PositionState(
            symbol="MSFT",
            entry_date=datetime(2026, 3, 2, 14, 30, tzinfo=timezone.utc),
            entry_price=100.0,
            quantity=200.0,
        ),
        "NVDA": PositionState(
            symbol="NVDA",
            entry_date=datetime(2026, 3, 2, 14, 30, tzinfo=timezone.utc),
            entry_price=100.0,
            quantity=400.0,
        ),
    }

    targets = _apply_position_regime_target_quantities(
        {"MSFT": 500.0, "AAPL": 300.0, "NVDA": 100.0},
        positions=positions,
    )

    assert targets == {"MSFT": 200.0, "NVDA": 100.0}


def test_validate_backtest_submission_rejects_option_only_policy() -> None:
    with pytest.raises(ValueError, match="equity execution only"):
        validate_backtest_submission(
            "postgresql://test:test@localhost:5432/asset_allocation",
            definition=_definition_with_position_policy({"allowedAssetClasses": ["option"]}),
            start_ts=datetime(2026, 3, 3, 14, 30, tzinfo=timezone.utc),
            end_ts=datetime(2026, 3, 3, 14, 35, tzinfo=timezone.utc),
            bar_size="5m",
        )


def test_validate_backtest_submission_rejects_mixed_equity_option_policy() -> None:
    with pytest.raises(ValueError, match="exactly"):
        validate_backtest_submission(
            "postgresql://test:test@localhost:5432/asset_allocation",
            definition=_definition_with_position_policy({"allowedAssetClasses": ["equity", "option"]}),
            start_ts=datetime(2026, 3, 3, 14, 30, tzinfo=timezone.utc),
            end_ts=datetime(2026, 3, 3, 14, 35, tzinfo=timezone.utc),
            bar_size="5m",
        )


def test_execution_settings_from_run_accepts_legacy_assumptions_payload() -> None:
    settings = _execution_settings_from_run(
        {
            "config": {
                "assumptions": {
                    "initialCapital": 250_000,
                    "costModel": "default",
                    "commissionBps": 2.0,
                    "slippageBps": 3.0,
                }
            }
        }
    )

    assert settings is not None
    assert settings.initialCapital == pytest.approx(250_000)
    assert settings.executionModel == "simple_bps"
    assert settings.commissionBps == pytest.approx(2.0)


def test_resolve_backtest_definition_from_config_uses_matching_component_refs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ASSET_ALLOCATION_API_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("ASSET_ALLOCATION_API_SCOPE", "api://test/.default")
    captured: dict[str, object] = {}
    universe_config = {
        "source": "postgres_gold",
        "root": {
            "kind": "group",
            "operator": "and",
            "clauses": [{"kind": "condition", "field": "market.close", "operator": "gt", "value": 1}],
        },
    }

    def fake_get_ranking_revision(self, name, version=None):  # type: ignore[no-untyped-def]
        captured["ranking"] = (name, version)
        return {
            "name": name,
            "version": version or 7,
            "config": {
                "universeConfigName": "fallback-universe",
                "groups": [
                    {
                        "name": "quality",
                        "weight": 1,
                        "factors": [
                            {
                                "name": "f1",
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
            },
        }

    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine.RankingRepository.get_ranking_schema_revision",
        fake_get_ranking_revision,
    )

    def fake_get_universe_revision(self, name, version=None):  # type: ignore[no-untyped-def]
        captured.setdefault("universes", []).append((name, version))
        return {"name": name, "version": version or 5, "config": universe_config}

    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine.UniverseRepository.get_universe_config_revision",
        fake_get_universe_revision,
    )
    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine._resolve_regime_revision",
        lambda *args, **kwargs: (None, None, None),
    )

    definition = resolve_backtest_definition_from_config(
        "postgresql://test:test@localhost:5432/asset_allocation",
        strategy_config_raw={
            "universeConfigName": "ref-universe",
            "universeConfigVersion": 11,
            "rankingSchemaName": "ref-ranking",
            "rankingSchemaVersion": 9,
            "rebalance": "weekly",
            "longOnly": True,
            "topN": 2,
            "lookbackWindow": 20,
            "holdingPeriod": 5,
            "costModel": "default",
            "intrabarConflictPolicy": "stop_first",
            "componentRefs": {
                "ranking": {"name": "ref-ranking", "version": 9},
                "universe": {"name": "ref-universe", "version": 11},
            },
            "exits": [],
        },
    )

    assert captured["ranking"] == ("ref-ranking", 9)
    assert captured["universes"] == [("ref-universe", 11), ("ref-universe", 11)]
    assert definition.ranking_schema_name == "ref-ranking"
    assert definition.ranking_universe_name == "ref-universe"


def test_resolve_backtest_definition_for_run_replays_inline_effective_config(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = _definition_with_position_policy({"allowedAssetClasses": ["equity"]})
    captured: dict[str, object] = {}

    def fake_resolve_from_config(*args, **kwargs):  # type: ignore[no-untyped-def]
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine.resolve_backtest_definition_from_config",
        fake_resolve_from_config,
    )

    resolved = resolve_backtest_definition_for_run(
        "postgresql://test:test@localhost:5432/asset_allocation",
        run={
            "run_id": "run-inline-1",
            "strategy_name": None,
            "effective_config": {
                "inputMode": "inline",
                "strategy": _definition_with_position_policy({"allowedAssetClasses": ["equity"]}).strategy_config_raw,
                "pins": {
                    "rankingSchemaName": "quality",
                    "rankingSchemaVersion": 7,
                    "universeName": "large-cap-quality",
                    "universeVersion": 5,
                    "regimeModelName": "default-regime",
                    "regimeModelVersion": 1,
                },
            },
        },
    )

    assert resolved is expected
    assert captured["ranking_schema_name"] == "quality"
    assert captured["universe_name"] == "large-cap-quality"
    assert captured["regime_model_name"] == "default-regime"


def test_validate_backtest_submission_rejects_when_warmup_window_is_too_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    market_spec = SimpleNamespace(as_of_kind="intraday", as_of_column="as_of", columns={"bar_size": object()})
    schedule = [datetime(2026, 3, day, 14, 30, tzinfo=timezone.utc) for day in range(1, 21)]

    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine.universe_service._load_gold_table_specs",
        lambda dsn: {"market_data": market_spec},
    )
    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine._load_run_schedule",
        lambda *args, **kwargs: schedule,
    )
    monkeypatch.setattr(
        "asset_allocation_runtime_common.backtesting.runtime_engine._load_exact_coverage",
        lambda *args, **kwargs: set(schedule),
    )

    with pytest.raises(ValueError, match="lookbackWindow warmup requirements"):
        validate_backtest_submission(
            "postgresql://test:test@localhost:5432/asset_allocation",
            definition=_definition_with_position_policy({}),
            start_ts=schedule[0],
            end_ts=schedule[-1],
            bar_size="5m",
        )


def test_strategy_regime_playbook_normalizes_duplicate_allocations() -> None:
    strategy_config = StrategyConfig.model_validate(
        {
            "universe": {
                "source": "postgres_gold",
                "root": {
                    "kind": "group",
                    "operator": "and",
                    "clauses": [{"kind": "condition", "field": "market.close", "operator": "gt", "value": 1}],
                },
            },
            "rankingSchemaName": "quality",
            "regimeSource": {"modelName": "default-regime", "modelVersion": 1},
            "regimeGates": {
                "risk-on": {
                    "when": {"requiredRegimes": ["trending_up"]},
                    "allocations": [
                        {"strategyRef": {"name": "core-momentum", "version": 1}, "weight": 2.0},
                        {"strategyRef": {"name": "breakout-runner", "version": 3}, "weight": 1.0},
                    ],
                },
                "trend-confirmed": {
                    "when": {"requiredRegimes": ["trending_up"], "blockedRegimes": ["liquidity_stress"]},
                    "allocations": [
                        {"strategyRef": {"name": "core-momentum", "version": 1}, "weight": 1.0}
                    ],
                },
            },
        }
    )

    decision = _strategy_regime_playbook_decision(
        strategy_config,
        {"active_regimes": ["trending_up"], "halt_flag": False},
        model_name="default-regime",
        model_version=1,
    )

    assert decision["state"] == "active"
    assert decision["allocations"] == [
        {
            "strategyName": "breakout-runner",
            "strategyVersion": 3,
            "rawWeight": 1.0,
            "normalizedWeight": pytest.approx(0.25),
            "normalizedWeightPct": pytest.approx(25.0),
        },
        {
            "strategyName": "core-momentum",
            "strategyVersion": 1,
            "rawWeight": 3.0,
            "normalizedWeight": pytest.approx(0.75),
            "normalizedWeightPct": pytest.approx(75.0),
        },
    ]


def test_strategy_regime_playbook_targets_zero_when_no_gate_is_active() -> None:
    strategy_config = StrategyConfig.model_validate(
        {
            "universe": {
                "source": "postgres_gold",
                "root": {
                    "kind": "group",
                    "operator": "and",
                    "clauses": [{"kind": "condition", "field": "market.close", "operator": "gt", "value": 1}],
                },
            },
            "rankingSchemaName": "quality",
            "regimeSource": {"modelName": "default-regime", "modelVersion": 1},
            "regimeGates": {
                "risk-on": {
                    "when": {"requiredRegimes": ["trending_up"]},
                    "allocations": [
                        {"strategyRef": {"name": "core-momentum", "version": 1}, "weight": 1.0}
                    ],
                },
            },
        }
    )

    decision = _strategy_regime_playbook_decision(
        strategy_config,
        {"active_regimes": ["high_volatility"], "halt_flag": False},
        model_name="default-regime",
        model_version=1,
    )

    assert decision["state"] == "inactive"
    assert decision["reasonCode"] == "no_active_strategy_regime_gate"
    assert decision["targetWeightMultiplier"] == 0.0
    assert decision["allocations"] == []
    assert decision["gates"][0]["reasonCode"] == "missing_required_regime"
