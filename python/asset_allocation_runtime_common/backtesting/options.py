from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

from asset_allocation_contracts.options import (
    REQUIRED_OPTION_OBSERVABILITY_METRICS,
    OptionBacktestEvent,
    OptionBacktestResult,
    OptionChainSnapshot,
    OptionDataQualityGateSet,
    OptionGateStatus,
    OptionLeg,
    OptionLegGroup,
    OptionLifecycleEvent,
    OptionLifecycleGateSet,
    OptionPayoffProfile,
    OptionRiskEvaluation,
    OptionRiskGateResult,
    OptionRiskLimitSet,
    OptionStrategySupportFlags,
    OptionStrategyTemplate,
    canonical_option_strategy_templates,
)

_STOCK_ROLE_NAMES = {"underlying_stock", "stock"}
_CASH_ROLE_NAMES = {"cash_reserve"}
_OPTION_TEMPLATES_BY_ID: dict[str, OptionStrategyTemplate] = {
    template.strategyId: template for template in canonical_option_strategy_templates()
}


class UnsupportedOptionStrategyError(ValueError):
    """Raised when an option strategy is specified but blocked for the requested runtime path."""


@dataclass(frozen=True)
class OptionPayoffPoint:
    underlying_price: float
    option_intrinsic_value: float
    premium_cashflow: float
    stock_payoff: float
    total_payoff: float


def canonical_option_template(strategy_id: str) -> OptionStrategyTemplate:
    template = _OPTION_TEMPLATES_BY_ID.get(strategy_id)
    if template is None:
        raise UnsupportedOptionStrategyError(f"Unknown option strategyId '{strategy_id}'.")
    return template


def normalize_option_leg_group(value: OptionLegGroup | dict[str, Any]) -> OptionLegGroup:
    group = value if isinstance(value, OptionLegGroup) else OptionLegGroup.model_validate(value)
    _validate_option_leg_group_shape(group)
    return group


def research_supported_option_strategy_ids() -> tuple[str, ...]:
    return tuple(
        template.strategyId
        for template in _OPTION_TEMPLATES_BY_ID.values()
        if template.support.researchBacktestSupported
    )


def validate_option_strategy_support(
    strategy_id: str,
    *,
    require_research_backtest: bool = True,
    require_broker_preview: bool = False,
    require_live_submit: bool = False,
) -> OptionStrategyTemplate:
    template = canonical_option_template(strategy_id)
    support = template.support
    _raise_if_unsupported(template, support)
    if require_research_backtest and not support.researchBacktestSupported:
        raise UnsupportedOptionStrategyError(_blocked_message(template, "research backtests"))
    if require_broker_preview and not support.brokerPreviewSupported:
        raise UnsupportedOptionStrategyError(_blocked_message(template, "broker previews"))
    if require_live_submit:
        raise UnsupportedOptionStrategyError("Live option submission is blocked for v1 options capability.")
    return template


def validate_option_leg_group_support(
    value: OptionLegGroup | dict[str, Any],
    *,
    require_research_backtest: bool = True,
    require_broker_preview: bool = False,
    require_live_submit: bool = False,
) -> OptionStrategyTemplate:
    group = normalize_option_leg_group(value)
    return validate_option_strategy_support(
        group.strategyId,
        require_research_backtest=require_research_backtest,
        require_broker_preview=require_broker_preview,
        require_live_submit=require_live_submit,
    )


def calculate_option_payoff_point(
    value: OptionLegGroup | dict[str, Any],
    *,
    underlying_price: float,
    stock_basis: float | None = None,
) -> OptionPayoffPoint:
    group = normalize_option_leg_group(value)
    validate_option_strategy_support(group.strategyId)
    price = _non_negative_float(underlying_price, "underlying_price")
    option_intrinsic_value = sum(_signed_intrinsic_value(leg, price) for leg in group.legs)
    premium_cashflow = net_option_premium_cashflow(group)
    stock_payoff = _stock_payoff(group, underlying_price=price, stock_basis=stock_basis)
    total_payoff = option_intrinsic_value + premium_cashflow + stock_payoff
    return OptionPayoffPoint(
        underlying_price=price,
        option_intrinsic_value=option_intrinsic_value,
        premium_cashflow=premium_cashflow,
        stock_payoff=stock_payoff,
        total_payoff=total_payoff,
    )


def build_option_payoff_grid(
    value: OptionLegGroup | dict[str, Any],
    *,
    underlying_prices: Iterable[float],
    stock_basis: float | None = None,
) -> tuple[OptionPayoffPoint, ...]:
    prices = tuple(_non_negative_float(price, "underlying_price") for price in underlying_prices)
    if not prices:
        raise ValueError("underlying_prices must include at least one price.")
    group = normalize_option_leg_group(value)
    return tuple(
        calculate_option_payoff_point(group, underlying_price=price, stock_basis=stock_basis)
        for price in sorted(prices)
    )


def build_option_payoff_profile(
    value: OptionLegGroup | dict[str, Any],
    *,
    stock_basis: float | None = None,
) -> OptionPayoffProfile:
    group = normalize_option_leg_group(value)
    template = validate_option_strategy_support(group.strategyId)
    strategy_id = group.strategyId
    if strategy_id == "covered_call":
        return _covered_call_profile(group, template, stock_basis=stock_basis)
    if strategy_id == "cash_secured_put":
        return _cash_secured_put_profile(group, template)
    if strategy_id == "long_call":
        return _long_call_profile(group, template)
    if strategy_id == "long_put":
        return _long_put_profile(group, template)
    if strategy_id == "protective_put":
        return _protective_put_profile(group, template, stock_basis=stock_basis)
    if strategy_id == "collar":
        return _collar_profile(group, template, stock_basis=stock_basis)
    if strategy_id in {"bull_call_spread", "bear_put_spread", "bull_put_spread", "bear_call_spread"}:
        return _vertical_profile(group, template)
    if strategy_id in {"long_straddle", "long_strangle"}:
        return _long_volatility_profile(group, template)
    if strategy_id in {"iron_condor", "iron_butterfly"}:
        return _short_volatility_wing_profile(group, template)
    if strategy_id == "long_butterfly":
        return _long_butterfly_profile(group, template)
    raise UnsupportedOptionStrategyError(_blocked_message(template, "payoff evaluation"))


def net_option_premium_cashflow(value: OptionLegGroup | dict[str, Any]) -> float:
    group = normalize_option_leg_group(value)
    return sum(_signed_premium_cashflow(leg) for leg in group.legs)


def gross_option_notional(value: OptionLegGroup | dict[str, Any]) -> float:
    group = normalize_option_leg_group(value)
    return sum(float(leg.contract.strikePrice) * _contract_units(leg) for leg in group.legs)


def evaluate_option_research_risk(
    value: OptionLegGroup | dict[str, Any],
    *,
    payoff: OptionPayoffProfile | None = None,
    risk_limits: OptionRiskLimitSet | None = None,
    data_quality_gates: OptionDataQualityGateSet | None = None,
    lifecycle_gates: OptionLifecycleGateSet | None = None,
    chain_snapshot: OptionChainSnapshot | None = None,
    generated_at: datetime | None = None,
) -> OptionRiskEvaluation:
    group = normalize_option_leg_group(value)
    template = validate_option_strategy_support(group.strategyId)
    profile = payoff or build_option_payoff_profile(group)
    limits = risk_limits or OptionRiskLimitSet()
    data_gates = data_quality_gates or OptionDataQualityGateSet(maxQuoteAgeSeconds=900)
    lifecycle = lifecycle_gates or OptionLifecycleGateSet()
    gate_results = [
        *_evaluate_option_risk_limits(group, profile, limits),
        *_evaluate_option_data_quality(chain_snapshot, data_gates),
        *_evaluate_lifecycle_gate_shape(lifecycle),
        _support_gate(template.support),
    ]
    blocking = any(result.blocking and result.status == "fail" for result in gate_results)
    return OptionRiskEvaluation(
        evaluationId=f"{group.groupId}:risk",
        strategyId=group.strategyId,
        generatedAt=generated_at or datetime.now(timezone.utc),
        support=template.support,
        payoff=profile,
        riskLimits=limits,
        dataQualityGates=data_gates,
        lifecycleGates=lifecycle,
        gateResults=gate_results,
        metrics=list(REQUIRED_OPTION_OBSERVABILITY_METRICS),
        approvedForResearchBacktest=template.support.researchBacktestSupported and not blocking,
        approvedForBrokerPreview=False,
        approvedForLiveSubmit=False,
    )


def option_backtest_summary_metrics(result: OptionBacktestResult) -> dict[str, Any]:
    chain_staleness = [
        snapshot.maxQuoteAgeSeconds for snapshot in result.chainSnapshots if snapshot.maxQuoteAgeSeconds is not None
    ]
    quotes = list(result.quoteSnapshots)
    for chain in result.chainSnapshots:
        quotes.extend(chain.quotes)
    missing_quote_count = sum(1 for quote in quotes if quote.bid is None or quote.ask is None)
    missing_greeks_count = sum(
        1
        for quote in quotes
        if quote.delta is None or quote.gamma is None or quote.theta is None or quote.vega is None
    )
    lifecycle_counts = _count_lifecycle_events(result.lifecycleEvents)
    return {
        "option_strategy_id": result.strategyTemplate.strategyId,
        "option_chain_snapshot_count": len(result.chainSnapshots),
        "option_quote_missing_count": sum(chain.missingQuoteCount for chain in result.chainSnapshots)
        + missing_quote_count,
        "greeks_missing_count": sum(chain.missingGreeksCount for chain in result.chainSnapshots)
        + missing_greeks_count,
        "chain_staleness_seconds": max(chain_staleness) if chain_staleness else None,
        "wide_spread_reject_count": _count_option_events(result.events, reason_code="wide_spread"),
        "assignment_event_count": lifecycle_counts["assignment"],
        "exercise_event_count": lifecycle_counts["exercise"],
        "expiry_event_count": lifecycle_counts["expiration"],
        "research_only_block_count": _count_option_events(result.events, event_type="research_only_block"),
        "option_backtest_model_quality": result.modelQuality,
    }


def option_backtest_policy_event_rows(result: OptionBacktestResult) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for event in result.events:
        if event.eventType not in {"risk_gate", "research_only_block", "broker_preview_block"}:
            continue
        rows.append(_option_event_row(event, scope="option", policy_type=str(event.eventType)))
    return tuple(rows)


def option_backtest_data_quality_event_rows(result: OptionBacktestResult) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for event in result.events:
        if event.eventType != "data_quality_gate":
            continue
        rows.append(_option_event_row(event, scope="option", policy_type="data_quality"))
    return tuple(rows)


def _validate_option_leg_group_shape(group: OptionLegGroup) -> None:
    template = canonical_option_template(group.strategyId)
    leg_count = len(group.legs)
    if leg_count < template.minLegs or leg_count > template.maxLegs:
        raise ValueError(
            f"{group.strategyId} requires between {template.minLegs} and {template.maxLegs} option legs; got {leg_count}."
        )
    roles = {leg.role for leg in group.legs}
    missing_roles = [
        role
        for role in template.requiredLegRoles
        if role not in _STOCK_ROLE_NAMES
        and role not in _CASH_ROLE_NAMES
        and role not in roles
    ]
    if missing_roles:
        raise ValueError(f"{group.strategyId} is missing required option leg roles: {missing_roles}.")
    if template.requiresStockPosition and not group.stockQuantity:
        raise ValueError(f"{group.strategyId} requires a positive stockQuantity.")
    if template.requiresCashSecuring and (group.cashReserved is None or group.cashReserved <= 0):
        raise ValueError(f"{group.strategyId} requires positive cashReserved.")
    _validate_role_side_consistency(group)
    _validate_strategy_collateral(group)
    _validate_strategy_geometry(group)


def _validate_role_side_consistency(group: OptionLegGroup) -> None:
    for leg in group.legs:
        if leg.role == "short_body" and leg.side != "short":
            raise ValueError("short_body option legs require side='short'.")
        if leg.role == "long_wing" and leg.side != "long":
            raise ValueError("long_wing option legs require side='long'.")


def _validate_strategy_collateral(group: OptionLegGroup) -> None:
    short_call_units = sum(_contract_units(leg) for leg in _legs_for_role(group, "short_call"))
    if group.strategyId in {"covered_call", "collar"} and short_call_units:
        if not group.stockQuantity or float(group.stockQuantity) != short_call_units:
            raise ValueError(
                f"{group.strategyId} requires stockQuantity to exactly match short call contract units."
            )

    if group.strategyId == "protective_put":
        long_put_units = sum(_contract_units(leg) for leg in _legs_for_role(group, "long_put"))
        if long_put_units and (not group.stockQuantity or float(group.stockQuantity) != long_put_units):
            raise ValueError("protective_put requires stockQuantity to exactly match long put contract units.")

    if group.strategyId == "cash_secured_put":
        assignment_cash = sum(float(leg.contract.strikePrice) * _contract_units(leg) for leg in _legs_for_role(group, "short_put"))
        if group.cashReserved is None or float(group.cashReserved) < assignment_cash:
            raise ValueError("cash_secured_put requires cashReserved to cover assignment at the short put strike.")


def _validate_strategy_geometry(group: OptionLegGroup) -> None:
    strategy_id = group.strategyId
    if strategy_id == "covered_call":
        return
    if strategy_id == "cash_secured_put":
        return
    if strategy_id == "long_call":
        _single_leg(group, role="long_call")
        return
    if strategy_id == "long_put":
        _single_leg(group, role="long_put")
        return
    if strategy_id == "protective_put":
        _single_leg(group, role="long_put")
        return
    if strategy_id == "collar":
        put = _single_leg(group, role="long_put")
        call = _single_leg(group, role="short_call")
        if float(put.contract.strikePrice) >= float(call.contract.strikePrice):
            raise ValueError("collar requires the long put strike to be below the short call strike.")
        return
    if strategy_id == "bull_call_spread":
        long_leg = _single_leg(group, role="long_call")
        short_leg = _single_leg(group, role="short_call")
        if float(long_leg.contract.strikePrice) >= float(short_leg.contract.strikePrice):
            raise ValueError("bull_call_spread requires long call strike below short call strike.")
        return
    if strategy_id == "bear_put_spread":
        long_leg = _single_leg(group, role="long_put")
        short_leg = _single_leg(group, role="short_put")
        if float(long_leg.contract.strikePrice) <= float(short_leg.contract.strikePrice):
            raise ValueError("bear_put_spread requires long put strike above short put strike.")
        return
    if strategy_id == "bull_put_spread":
        short_leg = _single_leg(group, role="short_put")
        long_leg = _single_leg(group, role="long_put")
        if float(short_leg.contract.strikePrice) <= float(long_leg.contract.strikePrice):
            raise ValueError("bull_put_spread requires short put strike above long put strike.")
        return
    if strategy_id == "bear_call_spread":
        short_leg = _single_leg(group, role="short_call")
        long_leg = _single_leg(group, role="long_call")
        if float(short_leg.contract.strikePrice) >= float(long_leg.contract.strikePrice):
            raise ValueError("bear_call_spread requires short call strike below long call strike.")
        return
    if strategy_id == "long_straddle":
        call = _single_leg(group, role="long_call")
        put = _single_leg(group, role="long_put")
        if float(call.contract.strikePrice) != float(put.contract.strikePrice):
            raise ValueError("long_straddle requires call and put strikes to match.")
        return
    if strategy_id == "long_strangle":
        call = _single_leg(group, role="long_call")
        put = _single_leg(group, role="long_put")
        if float(put.contract.strikePrice) >= float(call.contract.strikePrice):
            raise ValueError("long_strangle requires put strike below call strike.")
        return
    if strategy_id == "iron_condor":
        long_put = _single_leg(group, role="long_put")
        short_put = _single_leg(group, role="short_put")
        short_call = _single_leg(group, role="short_call")
        long_call = _single_leg(group, role="long_call")
        strikes = [
            float(long_put.contract.strikePrice),
            float(short_put.contract.strikePrice),
            float(short_call.contract.strikePrice),
            float(long_call.contract.strikePrice),
        ]
        if not strikes[0] < strikes[1] < strikes[2] < strikes[3]:
            raise ValueError("iron_condor requires long put < short put < short call < long call strikes.")
        return
    if strategy_id == "iron_butterfly":
        short_put = _single_leg(group, role="short_put")
        short_call = _single_leg(group, role="short_call")
        long_put = _single_leg(group, role="long_put")
        long_call = _single_leg(group, role="long_call")
        body = float(short_put.contract.strikePrice)
        if body != float(short_call.contract.strikePrice):
            raise ValueError("iron_butterfly requires short put and short call strikes to match.")
        if not float(long_put.contract.strikePrice) < body < float(long_call.contract.strikePrice):
            raise ValueError("iron_butterfly requires long put strike below body and long call strike above body.")
        return
    if strategy_id == "long_butterfly":
        wings = _legs_for_role(group, "long_wing")
        bodies = _legs_for_role(group, "short_body")
        if len(wings) != 2 or len(bodies) != 1:
            raise ValueError("long_butterfly requires two long_wing legs and one short_body leg.")
        wing_strikes = sorted(float(leg.contract.strikePrice) for leg in wings)
        body_strike = float(bodies[0].contract.strikePrice)
        if not wing_strikes[0] < body_strike < wing_strikes[1]:
            raise ValueError("long_butterfly requires the short body strike between the wing strikes.")
        wing_units = {_contract_units(leg) for leg in wings}
        if len(wing_units) != 1:
            raise ValueError("long_butterfly requires equal contract units on both wings.")
        if _contract_units(bodies[0]) != 2 * wing_units.pop():
            raise ValueError("long_butterfly requires the short body to be twice the wing contract units.")


def _raise_if_unsupported(template: OptionStrategyTemplate, support: OptionStrategySupportFlags) -> None:
    if not (support.researchBacktestSupported or support.brokerPreviewSupported):
        raise UnsupportedOptionStrategyError(_blocked_message(template, "runtime support"))
    if support.liveSubmitSupported:
        raise UnsupportedOptionStrategyError("Option live submission is blocked for v1 options capability.")


def _blocked_message(template: OptionStrategyTemplate, capability: str) -> str:
    reason = template.support.blockedReason or "support flag is false"
    return f"{template.strategyId} is not supported for {capability}: {reason}."


def _non_negative_float(value: float, name: str) -> float:
    normalized = float(value)
    if normalized < 0:
        raise ValueError(f"{name} must be non-negative.")
    return normalized


def _contract_units(leg: OptionLeg) -> float:
    return float(leg.quantity * leg.ratio * leg.contract.multiplier)


def _entry_premium(leg: OptionLeg) -> float:
    if leg.premium is not None:
        return float(leg.premium)
    if leg.limitPrice is not None:
        return float(leg.limitPrice)
    raise ValueError(f"Option leg '{leg.legId}' requires premium or limitPrice for payoff evaluation.")


def _signed_premium_cashflow(leg: OptionLeg) -> float:
    value = _entry_premium(leg) * _contract_units(leg)
    return value if leg.side == "short" else -value


def _intrinsic_value(leg: OptionLeg, underlying_price: float) -> float:
    strike = float(leg.contract.strikePrice)
    if leg.contract.right == "call":
        return max(underlying_price - strike, 0.0) * _contract_units(leg)
    return max(strike - underlying_price, 0.0) * _contract_units(leg)


def _signed_intrinsic_value(leg: OptionLeg, underlying_price: float) -> float:
    value = _intrinsic_value(leg, underlying_price)
    return value if leg.side == "long" else -value


def _stock_payoff(group: OptionLegGroup, *, underlying_price: float, stock_basis: float | None) -> float:
    if not group.stockQuantity:
        return 0.0
    if stock_basis is None:
        raise ValueError(f"{group.strategyId} payoff requires stock_basis because stockQuantity is present.")
    return float(group.stockQuantity) * (underlying_price - float(stock_basis))


def _single_leg(group: OptionLegGroup, *, role: str) -> OptionLeg:
    matches = [leg for leg in group.legs if leg.role == role]
    if len(matches) != 1:
        raise ValueError(f"{group.strategyId} requires exactly one {role} leg.")
    return matches[0]


def _legs_for_role(group: OptionLegGroup, role: str) -> list[OptionLeg]:
    return [leg for leg in group.legs if leg.role == role]


def _stock_quantity(group: OptionLegGroup) -> float:
    if not group.stockQuantity or group.stockQuantity <= 0:
        raise ValueError(f"{group.strategyId} requires positive stockQuantity.")
    return float(group.stockQuantity)


def _required_stock_basis(group: OptionLegGroup, stock_basis: float | None) -> float:
    if stock_basis is None:
        raise ValueError(f"{group.strategyId} payoff profile requires stock_basis.")
    if stock_basis < 0:
        raise ValueError("stock_basis must be non-negative.")
    return float(stock_basis)


def _leg_premium_per_share(leg: OptionLeg) -> float:
    return _entry_premium(leg)


def _net_premium_per_underlier(group: OptionLegGroup, units: float) -> float:
    if units <= 0:
        raise ValueError("Option contract units must be positive.")
    return net_option_premium_cashflow(group) / units


def _profile(
    template: OptionStrategyTemplate,
    *,
    max_profit: float | None,
    max_profit_description: str | None,
    max_loss: float | None,
    max_loss_description: str | None,
    breakevens: list[float],
    profit_window_lower: float | None,
    profit_window_upper: float | None,
    profit_window_description: str,
    delta_sign: str,
    theta_sign: str,
    vega_sign: str,
    ideal_iv_environment: str,
) -> OptionPayoffProfile:
    return OptionPayoffProfile(
        strategyId=template.strategyId,
        expirationScope="final_expiration",
        maxProfit=max_profit,
        maxProfitDescription=max_profit_description,
        maxLoss=max_loss,
        maxLossDescription=max_loss_description,
        breakevens=sorted(round(value, 10) for value in breakevens if value >= 0),
        profitWindowLower=profit_window_lower,
        profitWindowUpper=profit_window_upper,
        profitWindowDescription=profit_window_description,
        deltaSign=delta_sign,  # type: ignore[arg-type]
        thetaSign=theta_sign,  # type: ignore[arg-type]
        vegaSign=vega_sign,  # type: ignore[arg-type]
        idealIvEnvironment=ideal_iv_environment,  # type: ignore[arg-type]
        support=template.support,
    )


def _covered_call_profile(
    group: OptionLegGroup,
    template: OptionStrategyTemplate,
    *,
    stock_basis: float | None,
) -> OptionPayoffProfile:
    call = _single_leg(group, role="short_call")
    quantity = _stock_quantity(group)
    basis = _required_stock_basis(group, stock_basis)
    premium = _leg_premium_per_share(call) * _contract_units(call)
    strike = float(call.contract.strikePrice)
    max_profit = (strike - basis) * quantity + premium
    max_loss = max((basis * quantity) - premium, 0.0)
    breakeven = basis - premium / quantity
    return _profile(
        template,
        max_profit=max_profit,
        max_profit_description="Capped above the short call strike.",
        max_loss=max_loss,
        max_loss_description="Stock can fall to zero, partly offset by the call premium.",
        breakevens=[breakeven],
        profit_window_lower=breakeven,
        profit_window_upper=None,
        profit_window_description="Profitable above stock basis minus received premium; upside capped at the short call.",
        delta_sign="positive",
        theta_sign="positive",
        vega_sign="negative",
        ideal_iv_environment="rich",
    )


def _cash_secured_put_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    put = _single_leg(group, role="short_put")
    units = _contract_units(put)
    premium = _leg_premium_per_share(put) * units
    strike = float(put.contract.strikePrice)
    breakeven = strike - premium / units
    return _profile(
        template,
        max_profit=premium,
        max_profit_description="Limited to premium received.",
        max_loss=max((strike * units) - premium, 0.0),
        max_loss_description="Assignment at the strike if the underlying goes to zero.",
        breakevens=[breakeven],
        profit_window_lower=breakeven,
        profit_window_upper=None,
        profit_window_description="Profitable above short put strike minus premium received.",
        delta_sign="positive",
        theta_sign="positive",
        vega_sign="negative",
        ideal_iv_environment="rich",
    )


def _long_call_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    call = _single_leg(group, role="long_call")
    units = _contract_units(call)
    debit = _leg_premium_per_share(call) * units
    strike = float(call.contract.strikePrice)
    breakeven = strike + debit / units
    return _profile(
        template,
        max_profit=None,
        max_profit_description="Unlimited upside above breakeven.",
        max_loss=debit,
        max_loss_description="Limited to premium paid.",
        breakevens=[breakeven],
        profit_window_lower=breakeven,
        profit_window_upper=None,
        profit_window_description="Profitable above call strike plus premium paid.",
        delta_sign="positive",
        theta_sign="negative",
        vega_sign="positive",
        ideal_iv_environment="cheap",
    )


def _long_put_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    put = _single_leg(group, role="long_put")
    units = _contract_units(put)
    debit = _leg_premium_per_share(put) * units
    strike = float(put.contract.strikePrice)
    breakeven = strike - debit / units
    return _profile(
        template,
        max_profit=max((strike * units) - debit, 0.0),
        max_profit_description="Maximum if the underlying goes to zero.",
        max_loss=debit,
        max_loss_description="Limited to premium paid.",
        breakevens=[breakeven],
        profit_window_lower=None,
        profit_window_upper=breakeven,
        profit_window_description="Profitable below put strike minus premium paid.",
        delta_sign="negative",
        theta_sign="negative",
        vega_sign="positive",
        ideal_iv_environment="cheap",
    )


def _protective_put_profile(
    group: OptionLegGroup,
    template: OptionStrategyTemplate,
    *,
    stock_basis: float | None,
) -> OptionPayoffProfile:
    put = _single_leg(group, role="long_put")
    quantity = _stock_quantity(group)
    basis = _required_stock_basis(group, stock_basis)
    premium = _leg_premium_per_share(put) * _contract_units(put)
    strike = float(put.contract.strikePrice)
    breakeven = basis + premium / quantity
    max_loss = max((basis - strike) * quantity + premium, 0.0)
    return _profile(
        template,
        max_profit=None,
        max_profit_description="Unlimited stock upside, reduced by put cost.",
        max_loss=max_loss,
        max_loss_description="Stock downside is floored at the put strike, plus premium paid.",
        breakevens=[breakeven],
        profit_window_lower=breakeven,
        profit_window_upper=None,
        profit_window_description="Profitable above stock basis plus put premium.",
        delta_sign="positive",
        theta_sign="negative",
        vega_sign="positive",
        ideal_iv_environment="cheap",
    )


def _collar_profile(
    group: OptionLegGroup,
    template: OptionStrategyTemplate,
    *,
    stock_basis: float | None,
) -> OptionPayoffProfile:
    put = _single_leg(group, role="long_put")
    call = _single_leg(group, role="short_call")
    quantity = _stock_quantity(group)
    basis = _required_stock_basis(group, stock_basis)
    net_premium = net_option_premium_cashflow(group)
    put_strike = float(put.contract.strikePrice)
    call_strike = float(call.contract.strikePrice)
    breakeven = basis - net_premium / quantity
    max_profit = (call_strike - basis) * quantity + net_premium
    max_loss = max((basis - put_strike) * quantity - net_premium, 0.0)
    return _profile(
        template,
        max_profit=max_profit,
        max_profit_description="Capped above the short call strike.",
        max_loss=max_loss,
        max_loss_description="Floored by the long put strike after net collar cost or credit.",
        breakevens=[breakeven],
        profit_window_lower=breakeven,
        profit_window_upper=None,
        profit_window_description="Profitable above stock basis adjusted for the net collar premium.",
        delta_sign="positive",
        theta_sign="mixed",
        vega_sign="mixed",
        ideal_iv_environment="neutral",
    )


def _vertical_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    units = _common_units(group)
    net_premium = net_option_premium_cashflow(group)
    strategy_id = group.strategyId
    if strategy_id == "bull_call_spread":
        long_leg = _single_leg(group, role="long_call")
        short_leg = _single_leg(group, role="short_call")
        width = float(short_leg.contract.strikePrice - long_leg.contract.strikePrice)
        debit = -net_premium
        breakeven = float(long_leg.contract.strikePrice) + debit / units
        return _profile(
            template,
            max_profit=width * units - debit,
            max_profit_description="Spread width minus net debit.",
            max_loss=debit,
            max_loss_description="Limited to net debit paid.",
            breakevens=[breakeven],
            profit_window_lower=breakeven,
            profit_window_upper=None,
            profit_window_description="Profitable above long call strike plus net debit; max profit at the short strike.",
            delta_sign="positive",
            theta_sign="mixed",
            vega_sign="mixed",
            ideal_iv_environment="neutral",
        )
    if strategy_id == "bear_put_spread":
        long_leg = _single_leg(group, role="long_put")
        short_leg = _single_leg(group, role="short_put")
        width = float(long_leg.contract.strikePrice - short_leg.contract.strikePrice)
        debit = -net_premium
        breakeven = float(long_leg.contract.strikePrice) - debit / units
        return _profile(
            template,
            max_profit=width * units - debit,
            max_profit_description="Spread width minus net debit.",
            max_loss=debit,
            max_loss_description="Limited to net debit paid.",
            breakevens=[breakeven],
            profit_window_lower=None,
            profit_window_upper=breakeven,
            profit_window_description="Profitable below long put strike minus net debit; max profit at the short strike.",
            delta_sign="negative",
            theta_sign="mixed",
            vega_sign="mixed",
            ideal_iv_environment="neutral",
        )
    if strategy_id == "bull_put_spread":
        short_leg = _single_leg(group, role="short_put")
        long_leg = _single_leg(group, role="long_put")
        width = float(short_leg.contract.strikePrice - long_leg.contract.strikePrice)
        credit = net_premium
        breakeven = float(short_leg.contract.strikePrice) - credit / units
        return _profile(
            template,
            max_profit=credit,
            max_profit_description="Limited to net credit received.",
            max_loss=width * units - credit,
            max_loss_description="Spread width minus net credit.",
            breakevens=[breakeven],
            profit_window_lower=breakeven,
            profit_window_upper=None,
            profit_window_description="Profitable above short put strike minus credit received.",
            delta_sign="positive",
            theta_sign="positive",
            vega_sign="negative",
            ideal_iv_environment="rich",
        )
    short_leg = _single_leg(group, role="short_call")
    long_leg = _single_leg(group, role="long_call")
    width = float(long_leg.contract.strikePrice - short_leg.contract.strikePrice)
    credit = net_premium
    breakeven = float(short_leg.contract.strikePrice) + credit / units
    return _profile(
        template,
        max_profit=credit,
        max_profit_description="Limited to net credit received.",
        max_loss=width * units - credit,
        max_loss_description="Spread width minus net credit.",
        breakevens=[breakeven],
        profit_window_lower=None,
        profit_window_upper=breakeven,
        profit_window_description="Profitable below short call strike plus credit received.",
        delta_sign="negative",
        theta_sign="positive",
        vega_sign="negative",
        ideal_iv_environment="rich",
    )


def _long_volatility_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    units = _common_units(group)
    debit = -net_option_premium_cashflow(group)
    calls = sorted(_legs_for_role(group, "long_call"), key=lambda leg: leg.contract.strikePrice)
    puts = sorted(_legs_for_role(group, "long_put"), key=lambda leg: leg.contract.strikePrice)
    if not calls or not puts:
        raise ValueError(f"{group.strategyId} requires long call and long put legs.")
    put_strike = float(puts[0].contract.strikePrice)
    call_strike = float(calls[-1].contract.strikePrice)
    lower = put_strike - debit / units
    upper = call_strike + debit / units
    return _profile(
        template,
        max_profit=None,
        max_profit_description="Unlimited upside with substantial downside profit if the underlying falls far enough.",
        max_loss=debit,
        max_loss_description="Limited to total premium paid.",
        breakevens=[lower, upper],
        profit_window_lower=None,
        profit_window_upper=None,
        profit_window_description="Profitable below the lower breakeven or above the upper breakeven.",
        delta_sign="mixed",
        theta_sign="negative",
        vega_sign="positive",
        ideal_iv_environment="event_vol",
    )


def _short_volatility_wing_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    units = _common_units(group)
    credit = net_option_premium_cashflow(group)
    short_put = max(_legs_for_role(group, "short_put"), key=lambda leg: leg.contract.strikePrice)
    short_call = min(_legs_for_role(group, "short_call"), key=lambda leg: leg.contract.strikePrice)
    long_put = min(_legs_for_role(group, "long_put"), key=lambda leg: leg.contract.strikePrice)
    long_call = max(_legs_for_role(group, "long_call"), key=lambda leg: leg.contract.strikePrice)
    put_width = float(short_put.contract.strikePrice - long_put.contract.strikePrice)
    call_width = float(long_call.contract.strikePrice - short_call.contract.strikePrice)
    lower = float(short_put.contract.strikePrice) - credit / units
    upper = float(short_call.contract.strikePrice) + credit / units
    return _profile(
        template,
        max_profit=credit,
        max_profit_description="Limited to net credit received.",
        max_loss=max(put_width, call_width) * units - credit,
        max_loss_description="Wider wing width minus net credit.",
        breakevens=[lower, upper],
        profit_window_lower=lower,
        profit_window_upper=upper,
        profit_window_description="Profitable between the lower and upper breakevens.",
        delta_sign="neutral",
        theta_sign="positive",
        vega_sign="negative",
        ideal_iv_environment="rich",
    )


def _long_butterfly_profile(group: OptionLegGroup, template: OptionStrategyTemplate) -> OptionPayoffProfile:
    wings = _legs_for_role(group, "long_wing")
    units = {_contract_units(leg) for leg in wings}.pop()
    debit = -net_option_premium_cashflow(group)
    strikes = sorted({float(leg.contract.strikePrice) for leg in group.legs})
    if len(strikes) != 3:
        raise ValueError("long_butterfly requires exactly three distinct strikes.")
    lower, middle, upper = strikes
    wing_width = min(middle - lower, upper - middle)
    lower_breakeven = lower + debit / units
    upper_breakeven = upper - debit / units
    return _profile(
        template,
        max_profit=wing_width * units - debit,
        max_profit_description="Wing width minus net debit, with max profit at the body strike.",
        max_loss=debit,
        max_loss_description="Limited to net debit paid.",
        breakevens=[lower_breakeven, upper_breakeven],
        profit_window_lower=lower_breakeven,
        profit_window_upper=upper_breakeven,
        profit_window_description="Profitable between lower wing plus debit and upper wing minus debit.",
        delta_sign="neutral",
        theta_sign="positive",
        vega_sign="negative",
        ideal_iv_environment="neutral",
    )


def _common_units(group: OptionLegGroup) -> float:
    units = {_contract_units(leg) for leg in group.legs}
    if len(units) != 1:
        raise ValueError(f"{group.strategyId} payoff profile requires equal contract units across option legs.")
    return units.pop()


def _evaluate_option_risk_limits(
    group: OptionLegGroup,
    payoff: OptionPayoffProfile,
    limits: OptionRiskLimitSet,
) -> tuple[OptionRiskGateResult, ...]:
    results: list[OptionRiskGateResult] = []
    option_notional = gross_option_notional(group)
    contract_count = sum(leg.quantity * leg.ratio for leg in group.legs)
    expiration_counts: dict[str, int] = {}
    for leg in group.legs:
        key = leg.contract.expirationDate.isoformat()
        expiration_counts[key] = expiration_counts.get(key, 0) + leg.quantity * leg.ratio
    premium_at_risk = max(-net_option_premium_cashflow(group), 0.0)
    max_loss = payoff.maxLoss
    results.append(
        _numeric_limit_gate(
            "max_gross_option_notional",
            observed=option_notional,
            limit=limits.maxGrossOptionNotional,
        )
    )
    results.append(
        _numeric_limit_gate(
            "max_premium_at_risk",
            observed=premium_at_risk,
            limit=limits.maxPremiumAtRisk,
        )
    )
    if max_loss is not None:
        results.append(
            _numeric_limit_gate(
                "max_defined_max_loss",
                observed=max_loss,
                limit=limits.maxDefinedMaxLoss,
            )
        )
    results.append(
        _numeric_limit_gate(
            "max_contracts_per_underlier",
            observed=float(contract_count),
            limit=float(limits.maxContractsPerUnderlier) if limits.maxContractsPerUnderlier else None,
        )
    )
    max_expiry_count = max(expiration_counts.values()) if expiration_counts else 0
    results.append(
        _numeric_limit_gate(
            "max_contracts_per_expiry",
            observed=float(max_expiry_count),
            limit=float(limits.maxContractsPerExpiry) if limits.maxContractsPerExpiry else None,
        )
    )
    results.append(
        _numeric_limit_gate(
            "max_contracts_per_family",
            observed=float(contract_count),
            limit=float(limits.maxContractsPerFamily) if limits.maxContractsPerFamily else None,
        )
    )
    return tuple(results)


def _evaluate_option_data_quality(
    chain: OptionChainSnapshot | None,
    gates: OptionDataQualityGateSet,
) -> tuple[OptionRiskGateResult, ...]:
    if chain is None:
        return (
            _gate(
                "option_chain_snapshot_present",
                "fail",
                blocking=True,
                message="Option chain snapshot is required for option research approval.",
            ),
        )
    results = [
        _boolean_gate(
            "option_chain_complete",
            observed=chain.chainComplete,
            required=gates.requireChainCompleteness,
            message="Option chain completeness gate.",
        ),
        _boolean_gate(
            "option_pagination_complete",
            observed=chain.paginationComplete,
            required=gates.requirePaginationCoverage,
            message="Option chain pagination gate.",
        ),
    ]
    if gates.rejectStaleChain and chain.maxQuoteAgeSeconds is None:
        results.append(
            _gate(
                "max_quote_age_seconds_present",
                "fail",
                blocking=True,
                message="Option chain maxQuoteAgeSeconds is required when stale chains are rejected.",
            )
        )
    elif gates.rejectStaleChain:
        results.append(
            _numeric_limit_gate(
                "max_quote_age_seconds",
                observed=float(chain.maxQuoteAgeSeconds),
                limit=float(gates.maxQuoteAgeSeconds),
            )
        )
    if gates.requireFeedMetadata:
        results.append(
            _boolean_gate(
                "option_feed_metadata_present",
                observed=bool(chain.feed),
                required=True,
                message="Option feed metadata is required.",
            )
        )
    if gates.requireGreeks:
        quote_level_missing_greeks = sum(
            1
            for quote in chain.quotes
            if quote.delta is None or quote.gamma is None or quote.theta is None or quote.vega is None
        )
        missing_greeks_count = max(int(chain.missingGreeksCount), quote_level_missing_greeks)
        results.append(
            _numeric_limit_gate(
                "missing_greeks_count",
                observed=float(missing_greeks_count),
                limit=0.0,
            )
        )
    for quote in chain.quotes:
        if gates.requireImpliedVolatility:
            results.append(
                _boolean_gate(
                    f"{quote.contract.optionSymbol}:iv_present",
                    observed=quote.impliedVolatility is not None,
                    required=True,
                    message="Option implied volatility is required.",
                )
            )
        if gates.maxBidAskWidthPct is not None and quote.bidAskWidthPct is None:
            results.append(
                _gate(
                    f"{quote.contract.optionSymbol}:bid_ask_width_pct_present",
                    "fail",
                    blocking=True,
                    message="Option bidAskWidthPct is required when maxBidAskWidthPct is configured.",
                )
            )
        elif gates.maxBidAskWidthPct is not None:
            results.append(
                _numeric_limit_gate(
                    f"{quote.contract.optionSymbol}:max_bid_ask_width_pct",
                    observed=float(quote.bidAskWidthPct),
                    limit=float(gates.maxBidAskWidthPct),
                )
            )
        if gates.minOpenInterest is not None:
            observed_oi = -1.0 if quote.openInterest is None else float(quote.openInterest)
            results.append(
                _minimum_gate(
                    f"{quote.contract.optionSymbol}:min_open_interest",
                    observed=observed_oi,
                    limit=float(gates.minOpenInterest),
                )
            )
        if gates.minVolume is not None:
            observed_volume = -1.0 if quote.volume is None else float(quote.volume)
            results.append(
                _minimum_gate(
                    f"{quote.contract.optionSymbol}:min_volume",
                    observed=observed_volume,
                    limit=float(gates.minVolume),
                )
            )
    return tuple(results)


def _evaluate_lifecycle_gate_shape(gates: OptionLifecycleGateSet) -> tuple[OptionRiskGateResult, ...]:
    required = {
        "handle_expiration": gates.handleExpiration,
        "handle_assignment": gates.handleAssignment,
        "handle_exercise": gates.handleExercise,
        "handle_dne_gap": gates.handleDoNotExerciseGap,
        "block_insufficient_buying_power_at_expiry": gates.blockInsufficientBuyingPowerAtExpiry,
        "handle_forced_liquidation_window": gates.handleForcedLiquidationWindow,
        "track_post_assignment_stock_cash_exposure": gates.trackPostAssignmentStockCashExposure,
    }
    return tuple(
        _gate(
            code,
            "pass" if enabled else "fail",
            blocking=not enabled,
            message=f"Lifecycle gate {code} must be enabled.",
        )
        for code, enabled in required.items()
    )


def _support_gate(support: OptionStrategySupportFlags) -> OptionRiskGateResult:
    return _gate(
        "research_support_flag",
        "pass" if support.researchBacktestSupported else "fail",
        blocking=not support.researchBacktestSupported,
        message="Option strategy must be researchBacktestSupported.",
    )


def _numeric_limit_gate(code: str, *, observed: float, limit: float | None) -> OptionRiskGateResult:
    if limit is None:
        return _gate(code, "pass", observed=observed, limit=None, message="No limit configured.")
    passed = observed <= limit
    return _gate(
        code,
        "pass" if passed else "fail",
        blocking=not passed,
        observed=observed,
        limit=limit,
        message=f"{code} observed={observed} limit={limit}.",
    )


def _minimum_gate(code: str, *, observed: float, limit: float) -> OptionRiskGateResult:
    passed = observed >= limit
    return _gate(
        code,
        "pass" if passed else "fail",
        blocking=not passed,
        observed=observed,
        limit=limit,
        message=f"{code} observed={observed} minimum={limit}.",
    )


def _boolean_gate(code: str, *, observed: bool, required: bool, message: str) -> OptionRiskGateResult:
    passed = (not required) or observed
    return _gate(
        code,
        "pass" if passed else "fail",
        blocking=not passed,
        observed=observed,
        limit=required,
        message=message,
    )


def _gate(
    code: str,
    status: OptionGateStatus,
    *,
    blocking: bool = False,
    observed: float | str | bool | None = None,
    limit: float | str | bool | None = None,
    message: str = "",
) -> OptionRiskGateResult:
    return OptionRiskGateResult(
        code=code,
        status=status,
        severity="error" if status == "fail" else "info",
        blocking=blocking,
        message=message,
        observedValue=observed,
        limitValue=limit,
    )


def _count_lifecycle_events(events: Iterable[OptionLifecycleEvent]) -> dict[str, int]:
    counts = {"assignment": 0, "exercise": 0, "expiration": 0}
    for event in events:
        if event.eventType in counts:
            counts[event.eventType] += 1
    return counts


def _count_option_events(
    events: Iterable[OptionBacktestEvent],
    *,
    event_type: str | None = None,
    reason_code: str | None = None,
) -> int:
    count = 0
    for event in events:
        if event_type is not None and event.eventType != event_type:
            continue
        if reason_code is not None and event.metadata.get("reason_code") != reason_code:
            continue
        count += 1
    return count


def _option_event_row(event: OptionBacktestEvent, *, scope: str, policy_type: str) -> dict[str, Any]:
    return {
        "bar_ts": event.occurredAt.isoformat(),
        "scope": scope,
        "policy_type": policy_type,
        "decision": "blocked" if event.blocking else "recorded",
        "reason_code": event.metadata.get("reason_code") or event.eventType,
        "symbol": event.contract.underlyingSymbol if event.contract else None,
        "position_id": event.metadata.get("position_id"),
        "policy_id": event.strategyId,
        "observed_value": event.metadata.get("observed_value"),
        "threshold_value": event.metadata.get("threshold_value"),
        "action": event.metadata.get("action") or ("block" if event.blocking else "record"),
        "details": {"event_id": event.eventId, "message": event.message, **event.metadata},
    }
