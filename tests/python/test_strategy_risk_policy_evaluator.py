from __future__ import annotations

from asset_allocation_runtime_common.strategy_engine.risk_policy import (
    RiskPolicyOrderContext,
    RiskPolicyPortfolioContext,
    evaluate_complete_risk_policy,
    risk_policy_event_rows,
)


def test_complete_risk_policy_blocks_gross_exposure_breach() -> None:
    result = evaluate_complete_risk_policy(
        {
            "enabled": True,
            "operatingMode": "core_diversified_long",
            "exposureLimits": {"maxGrossExposurePct": 100},
            "tradingPermissions": {"allowedSides": ["long"], "allowedAssetClasses": ["equity"]},
        },
        order=RiskPolicyOrderContext(side="long", asset_class="equity"),
        portfolio=RiskPolicyPortfolioContext(gross_exposure_pct=125),
    )

    assert result.blocked is True
    assert result.checks[0].check_id == "exposure.max_gross"
    assert result.effective_limits["maxGrossExposurePct"] == 100


def test_complete_risk_policy_uses_strictest_account_limit() -> None:
    result = evaluate_complete_risk_policy(
        {"enabled": True, "exposureLimits": {"maxGrossExposurePct": 125}},
        account_policy={"maxGrossExposurePct": 80},
        portfolio=RiskPolicyPortfolioContext(gross_exposure_pct=90),
    )

    assert result.blocked is True
    assert result.effective_limits["maxGrossExposurePct"] == 80
    assert result.checks[0].limit == 80


def test_live_orders_fail_closed_when_required_context_is_missing() -> None:
    result = evaluate_complete_risk_policy(
        {
            "enabled": True,
            "dataQualityGates": {
                "maxQuoteAgeSeconds": 300,
                "minVendorQuorum": 2,
                "requireSymbolIdentityLock": True,
            },
        },
        order=RiskPolicyOrderContext(side="long", is_live=True),
        portfolio=RiskPolicyPortfolioContext(),
    )

    assert result.blocked is True
    assert {check.check_id for check in result.checks} >= {
        "data_quality.quote_freshness",
        "data_quality.vendor_quorum",
        "data_quality.symbol_identity_lock",
    }


def test_overlay_blocks_new_exposure_and_emits_policy_event_rows() -> None:
    result = evaluate_complete_risk_policy(
        {
            "enabled": True,
            "overlays": {
                "event": [
                    {
                        "id": "earnings-blackout",
                        "trigger": "earnings_within=2d",
                        "action": "block_new_orders",
                    }
                ]
            },
        },
        order=RiskPolicyOrderContext(side="long", asset_class="equity", reduces_exposure=False),
        portfolio=RiskPolicyPortfolioContext(active_overlay_triggers=frozenset({"earnings_within=2d"})),
    )

    rows = risk_policy_event_rows(result)

    assert result.blocked is True
    assert result.triggered_overlays == ("earnings-blackout",)
    assert rows[0]["decision"] == "blocked"
    assert rows[0]["reason_code"] == "overlay.earnings-blackout"


def test_short_orders_require_borrow_locate_confirmation() -> None:
    result = evaluate_complete_risk_policy(
        {
            "enabled": True,
            "tradingPermissions": {
                "allowedSides": ["long", "short"],
                "allowedAssetClasses": ["equity"],
                "requireBorrowLocate": True,
            },
        },
        order=RiskPolicyOrderContext(side="short", asset_class="equity", borrow_locate_available=False),
    )

    assert result.blocked is True
    assert result.checks[0].check_id == "trading.borrow_locate"
