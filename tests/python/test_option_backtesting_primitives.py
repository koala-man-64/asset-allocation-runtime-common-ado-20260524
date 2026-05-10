from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from asset_allocation_contracts.options import (
    OptionBacktestEvent,
    OptionBacktestResult,
    OptionChainSnapshot,
    OptionContractIdentity,
    OptionDataQualityGateSet,
    OptionLeg,
    OptionLegGroup,
    OptionLifecycleEvent,
    OptionQuoteSnapshot,
)
from asset_allocation_runtime_common.backtesting.options import (
    UnsupportedOptionStrategyError,
    build_option_payoff_profile,
    calculate_option_payoff_point,
    canonical_option_template,
    evaluate_option_research_risk,
    option_backtest_data_quality_event_rows,
    option_backtest_policy_event_rows,
    option_backtest_summary_metrics,
    research_supported_option_strategy_ids,
    validate_option_strategy_support,
)


def _contract(*, right: str, strike: float, expiration: date = date(2026, 6, 19)) -> OptionContractIdentity:
    return OptionContractIdentity(
        underlyingSymbol="MSFT",
        optionSymbol=f"MSFT{expiration:%y%m%d}{right[0].upper()}{int(strike * 1000):08d}",
        expirationDate=expiration,
        strikePrice=strike,
        right=right,
    )


def _leg(
    *,
    leg_id: str,
    right: str,
    strike: float,
    side: str,
    role: str,
    premium: float,
    quantity: int = 1,
) -> OptionLeg:
    return OptionLeg(
        legId=leg_id,
        contract=_contract(right=right, strike=strike),
        side=side,
        role=role,
        premium=premium,
        quantity=quantity,
    )


def _clean_chain() -> OptionChainSnapshot:
    return OptionChainSnapshot(
        snapshotId="chain-clean",
        underlyingSymbol="MSFT",
        asOf=datetime(2026, 5, 10, 15, tzinfo=timezone.utc),
        totalContractCount=1,
        paginationComplete=True,
        chainComplete=True,
        missingGreeksCount=0,
        maxQuoteAgeSeconds=60,
        feed="opra",
        quotes=[
            OptionQuoteSnapshot(
                snapshotId="quote-clean",
                contract=_contract(right="call", strike=100.0),
                asOf=datetime(2026, 5, 10, 15, tzinfo=timezone.utc),
                bid=3.9,
                ask=4.1,
                impliedVolatility=0.25,
                delta=0.55,
                gamma=0.02,
                theta=-0.03,
                vega=0.1,
                openInterest=1000,
                volume=100,
                feed="opra",
            )
        ],
    )


def _profile_case(strategy_id: str) -> tuple[OptionLegGroup, float | None, float | None, list[float]]:
    if strategy_id == "covered_call":
        return (
            OptionLegGroup(
                groupId="covered-call-1",
                strategyId="covered_call",
                underlyingSymbol="MSFT",
                stockQuantity=100,
                legs=[_leg(leg_id="short-call", right="call", strike=110.0, side="short", role="short_call", premium=2.0)],
            ),
            100.0,
            9800.0,
            [98.0],
        )
    if strategy_id == "cash_secured_put":
        return (
            OptionLegGroup(
                groupId="cash-secured-put-1",
                strategyId="cash_secured_put",
                underlyingSymbol="MSFT",
                cashReserved=10000.0,
                legs=[_leg(leg_id="short-put", right="put", strike=100.0, side="short", role="short_put", premium=2.0)],
            ),
            None,
            9800.0,
            [98.0],
        )
    if strategy_id == "long_call":
        return (
            OptionLegGroup(
                groupId="long-call-1",
                strategyId="long_call",
                underlyingSymbol="MSFT",
                legs=[_leg(leg_id="long-call", right="call", strike=100.0, side="long", role="long_call", premium=4.0)],
            ),
            None,
            400.0,
            [104.0],
        )
    if strategy_id == "long_put":
        return (
            OptionLegGroup(
                groupId="long-put-1",
                strategyId="long_put",
                underlyingSymbol="MSFT",
                legs=[_leg(leg_id="long-put", right="put", strike=100.0, side="long", role="long_put", premium=3.0)],
            ),
            None,
            300.0,
            [97.0],
        )
    if strategy_id == "protective_put":
        return (
            OptionLegGroup(
                groupId="protective-put-1",
                strategyId="protective_put",
                underlyingSymbol="MSFT",
                stockQuantity=100,
                legs=[_leg(leg_id="long-put", right="put", strike=95.0, side="long", role="long_put", premium=2.0)],
            ),
            100.0,
            700.0,
            [102.0],
        )
    if strategy_id == "collar":
        return (
            OptionLegGroup(
                groupId="collar-1",
                strategyId="collar",
                underlyingSymbol="MSFT",
                stockQuantity=100,
                legs=[
                    _leg(leg_id="long-put", right="put", strike=95.0, side="long", role="long_put", premium=2.0),
                    _leg(leg_id="short-call", right="call", strike=110.0, side="short", role="short_call", premium=1.0),
                ],
            ),
            100.0,
            600.0,
            [101.0],
        )
    if strategy_id == "bull_call_spread":
        return (
            OptionLegGroup(
                groupId="bull-call-1",
                strategyId="bull_call_spread",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-call", right="call", strike=100.0, side="long", role="long_call", premium=4.0),
                    _leg(leg_id="short-call", right="call", strike=110.0, side="short", role="short_call", premium=1.5),
                ],
            ),
            None,
            250.0,
            [102.5],
        )
    if strategy_id == "bear_put_spread":
        return (
            OptionLegGroup(
                groupId="bear-put-1",
                strategyId="bear_put_spread",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-put", right="put", strike=110.0, side="long", role="long_put", premium=6.0),
                    _leg(leg_id="short-put", right="put", strike=100.0, side="short", role="short_put", premium=2.0),
                ],
            ),
            None,
            400.0,
            [106.0],
        )
    if strategy_id == "bull_put_spread":
        return (
            OptionLegGroup(
                groupId="bull-put-1",
                strategyId="bull_put_spread",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="short-put", right="put", strike=100.0, side="short", role="short_put", premium=4.0),
                    _leg(leg_id="long-put", right="put", strike=90.0, side="long", role="long_put", premium=1.0),
                ],
            ),
            None,
            700.0,
            [97.0],
        )
    if strategy_id == "bear_call_spread":
        return (
            OptionLegGroup(
                groupId="bear-call-1",
                strategyId="bear_call_spread",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="short-call", right="call", strike=100.0, side="short", role="short_call", premium=4.0),
                    _leg(leg_id="long-call", right="call", strike=110.0, side="long", role="long_call", premium=1.0),
                ],
            ),
            None,
            700.0,
            [103.0],
        )
    if strategy_id == "long_straddle":
        return (
            OptionLegGroup(
                groupId="long-straddle-1",
                strategyId="long_straddle",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-call", right="call", strike=100.0, side="long", role="long_call", premium=5.0),
                    _leg(leg_id="long-put", right="put", strike=100.0, side="long", role="long_put", premium=4.0),
                ],
            ),
            None,
            900.0,
            [91.0, 109.0],
        )
    if strategy_id == "long_strangle":
        return (
            OptionLegGroup(
                groupId="long-strangle-1",
                strategyId="long_strangle",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-put", right="put", strike=95.0, side="long", role="long_put", premium=2.0),
                    _leg(leg_id="long-call", right="call", strike=105.0, side="long", role="long_call", premium=2.5),
                ],
            ),
            None,
            450.0,
            [90.5, 109.5],
        )
    if strategy_id == "iron_condor":
        return (
            OptionLegGroup(
                groupId="iron-condor-1",
                strategyId="iron_condor",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-put", right="put", strike=90.0, side="long", role="long_put", premium=1.0),
                    _leg(leg_id="short-put", right="put", strike=95.0, side="short", role="short_put", premium=2.0),
                    _leg(leg_id="short-call", right="call", strike=105.0, side="short", role="short_call", premium=2.0),
                    _leg(leg_id="long-call", right="call", strike=110.0, side="long", role="long_call", premium=1.0),
                ],
            ),
            None,
            300.0,
            [93.0, 107.0],
        )
    if strategy_id == "iron_butterfly":
        return (
            OptionLegGroup(
                groupId="iron-butterfly-1",
                strategyId="iron_butterfly",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-put", right="put", strike=90.0, side="long", role="long_put", premium=1.0),
                    _leg(leg_id="short-put", right="put", strike=100.0, side="short", role="short_put", premium=5.0),
                    _leg(leg_id="short-call", right="call", strike=100.0, side="short", role="short_call", premium=5.0),
                    _leg(leg_id="long-call", right="call", strike=110.0, side="long", role="long_call", premium=1.0),
                ],
            ),
            None,
            200.0,
            [92.0, 108.0],
        )
    if strategy_id == "long_butterfly":
        return (
            OptionLegGroup(
                groupId="long-butterfly-1",
                strategyId="long_butterfly",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="lower-wing", right="call", strike=90.0, side="long", role="long_wing", premium=12.0),
                    _leg(
                        leg_id="body",
                        right="call",
                        strike=100.0,
                        side="short",
                        role="short_body",
                        premium=5.0,
                        quantity=2,
                    ),
                    _leg(leg_id="upper-wing", right="call", strike=110.0, side="long", role="long_wing", premium=1.0),
                ],
            ),
            None,
            300.0,
            [93.0, 107.0],
        )
    raise AssertionError(f"Unhandled strategy test case: {strategy_id}")


def test_research_support_flags_are_fail_closed_for_blocked_and_live_paths() -> None:
    supported = research_supported_option_strategy_ids()

    assert "covered_call" in supported
    assert "calendar_spread" not in supported
    with pytest.raises(UnsupportedOptionStrategyError, match="runtime support"):
        validate_option_strategy_support("calendar_spread")
    with pytest.raises(UnsupportedOptionStrategyError, match="Live option submission is blocked"):
        validate_option_strategy_support("covered_call", require_live_submit=True)


def test_covered_call_payoff_profile_and_point_are_deterministic() -> None:
    group = OptionLegGroup(
        groupId="covered-call-1",
        strategyId="covered_call",
        underlyingSymbol="MSFT",
        stockQuantity=100,
        legs=[
            _leg(leg_id="short-call", right="call", strike=110.0, side="short", role="short_call", premium=2.0)
        ],
    )

    payoff = calculate_option_payoff_point(group, underlying_price=120.0, stock_basis=100.0)
    profile = build_option_payoff_profile(group, stock_basis=100.0)

    assert payoff.option_intrinsic_value == -1000.0
    assert payoff.premium_cashflow == 200.0
    assert payoff.stock_payoff == 2000.0
    assert payoff.total_payoff == 1200.0
    assert profile.maxProfit == 1200.0
    assert profile.maxLoss == 9800.0
    assert profile.breakevens == [98.0]
    assert profile.support.liveSubmitSupported is False


def test_bull_call_spread_profile_uses_width_minus_debit() -> None:
    group = OptionLegGroup(
        groupId="bull-call-1",
        strategyId="bull_call_spread",
        underlyingSymbol="MSFT",
        legs=[
            _leg(leg_id="long-call", right="call", strike=100.0, side="long", role="long_call", premium=4.0),
            _leg(leg_id="short-call", right="call", strike=110.0, side="short", role="short_call", premium=1.5),
        ],
    )

    payoff = calculate_option_payoff_point(group, underlying_price=115.0)
    profile = build_option_payoff_profile(group)

    assert payoff.total_payoff == 750.0
    assert profile.maxProfit == 750.0
    assert profile.maxLoss == 250.0
    assert profile.breakevens == [102.5]


@pytest.mark.parametrize("strategy_id", research_supported_option_strategy_ids())
def test_research_supported_payoff_profiles_are_covered_by_matrix(strategy_id: str) -> None:
    group, stock_basis, expected_max_loss, expected_breakevens = _profile_case(strategy_id)

    profile = build_option_payoff_profile(group, stock_basis=stock_basis)

    assert profile.support.researchBacktestSupported is True
    assert profile.support.liveSubmitSupported is False
    assert profile.maxLoss == expected_max_loss
    assert profile.breakevens == expected_breakevens


@pytest.mark.parametrize(
    ("group", "stock_basis", "error"),
    [
        (
            OptionLegGroup(
                groupId="undercovered-call",
                strategyId="covered_call",
                underlyingSymbol="MSFT",
                stockQuantity=50,
                legs=[
                    _leg(
                        leg_id="short-call",
                        right="call",
                        strike=110.0,
                        side="short",
                        role="short_call",
                        premium=2.0,
                    )
                ],
            ),
            100.0,
            "exactly match short call",
        ),
        (
            OptionLegGroup(
                groupId="underfunded-put",
                strategyId="cash_secured_put",
                underlyingSymbol="MSFT",
                cashReserved=1.0,
                legs=[_leg(leg_id="short-put", right="put", strike=100.0, side="short", role="short_put", premium=2.0)],
            ),
            None,
            "cashReserved to cover assignment",
        ),
        (
            OptionLegGroup(
                groupId="reversed-bull-call",
                strategyId="bull_call_spread",
                underlyingSymbol="MSFT",
                legs=[
                    _leg(leg_id="long-call", right="call", strike=110.0, side="long", role="long_call", premium=1.0),
                    _leg(leg_id="short-call", right="call", strike=100.0, side="short", role="short_call", premium=4.0),
                ],
            ),
            None,
            "long call strike below short call",
        ),
    ],
)
def test_invalid_option_topologies_fail_closed(group: OptionLegGroup, stock_basis: float | None, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        build_option_payoff_profile(group, stock_basis=stock_basis)


def test_research_risk_blocks_missing_chain_quality_evidence() -> None:
    group = OptionLegGroup(
        groupId="long-call-1",
        strategyId="long_call",
        underlyingSymbol="MSFT",
        legs=[_leg(leg_id="long-call", right="call", strike=100.0, side="long", role="long_call", premium=4.0)],
    )
    chain = OptionChainSnapshot(
        snapshotId="chain-1",
        underlyingSymbol="MSFT",
        asOf=datetime(2026, 5, 10, 15, tzinfo=timezone.utc),
        totalContractCount=1,
        paginationComplete=False,
        chainComplete=False,
        missingGreeksCount=1,
        maxQuoteAgeSeconds=1200,
        feed=None,
        quotes=[
            OptionQuoteSnapshot(
                snapshotId="quote-1",
                contract=_contract(right="call", strike=100.0),
                asOf=datetime(2026, 5, 10, 15, tzinfo=timezone.utc),
                bid=3.9,
                ask=4.2,
                impliedVolatility=None,
            )
        ],
    )

    evaluation = evaluate_option_research_risk(group, chain_snapshot=chain)

    assert evaluation.approvedForResearchBacktest is False
    blocking_codes = {gate.code for gate in evaluation.gateResults if gate.blocking and gate.status == "fail"}
    assert "option_chain_complete" in blocking_codes
    assert "missing_greeks_count" in blocking_codes
    assert "MSFT260619C00100000:iv_present" in blocking_codes


def test_research_risk_does_not_approve_broker_preview_from_research_helper() -> None:
    group, _, _, _ = _profile_case("long_call")

    evaluation = evaluate_option_research_risk(group, chain_snapshot=_clean_chain())

    assert evaluation.approvedForResearchBacktest is True
    assert evaluation.approvedForBrokerPreview is False
    assert evaluation.approvedForLiveSubmit is False


def test_research_risk_requires_quote_age_greeks_and_spread_evidence() -> None:
    group, _, _, _ = _profile_case("long_call")
    chain = _clean_chain().model_copy(
        update={
            "maxQuoteAgeSeconds": None,
            "quotes": [
                _clean_chain().quotes[0].model_copy(
                    update={
                        "bidAskWidthPct": None,
                        "delta": None,
                        "gamma": None,
                        "theta": None,
                        "vega": None,
                    }
                )
            ],
        }
    )

    evaluation = evaluate_option_research_risk(
        group,
        chain_snapshot=chain,
        data_quality_gates=OptionDataQualityGateSet(maxQuoteAgeSeconds=900, maxBidAskWidthPct=0.05),
    )

    blocking_codes = {gate.code for gate in evaluation.gateResults if gate.blocking and gate.status == "fail"}
    assert evaluation.approvedForResearchBacktest is False
    assert "max_quote_age_seconds_present" in blocking_codes
    assert "missing_greeks_count" in blocking_codes
    assert "MSFT260619C00100000:bid_ask_width_pct_present" in blocking_codes


def test_option_backtest_result_helpers_emit_summary_and_existing_event_rows() -> None:
    group = OptionLegGroup(
        groupId="long-call-1",
        strategyId="long_call",
        underlyingSymbol="MSFT",
        legs=[_leg(leg_id="long-call", right="call", strike=100.0, side="long", role="long_call", premium=4.0)],
    )
    result = OptionBacktestResult(
        resultId="result-1",
        runId="run-1",
        strategyTemplate=canonical_option_template("long_call"),
        payoff=build_option_payoff_profile(group),
        modelQuality="fixture_backed",
        lifecycleEvents=[
            OptionLifecycleEvent(
                eventId="expiry-1",
                eventType="expiration",
                occurredAt=datetime(2026, 6, 19, 20, tzinfo=timezone.utc),
                strategyId="long_call",
            )
        ],
        events=[
            OptionBacktestEvent(
                eventId="risk-1",
                runId="run-1",
                eventType="risk_gate",
                severity="error",
                occurredAt=datetime(2026, 5, 10, 15, tzinfo=timezone.utc),
                strategyId="long_call",
                contract=_contract(right="call", strike=100.0),
                message="blocked",
                blocking=True,
                metadata={"reason_code": "max_premium_at_risk", "threshold_value": 300.0, "observed_value": 400.0},
            ),
            OptionBacktestEvent(
                eventId="quality-1",
                runId="run-1",
                eventType="data_quality_gate",
                severity="error",
                occurredAt=datetime(2026, 5, 10, 15, tzinfo=timezone.utc),
                strategyId="long_call",
                contract=_contract(right="call", strike=100.0),
                message="wide spread",
                blocking=True,
                metadata={"reason_code": "wide_spread"},
            ),
        ],
    )

    summary = option_backtest_summary_metrics(result)
    policy_rows = option_backtest_policy_event_rows(result)
    quality_rows = option_backtest_data_quality_event_rows(result)

    assert summary["option_strategy_id"] == "long_call"
    assert summary["expiry_event_count"] == 1
    assert summary["wide_spread_reject_count"] == 1
    assert summary["option_backtest_model_quality"] == "fixture_backed"
    assert policy_rows[0]["decision"] == "blocked"
    assert policy_rows[0]["reason_code"] == "max_premium_at_risk"
    assert quality_rows[0]["reason_code"] == "wide_spread"
