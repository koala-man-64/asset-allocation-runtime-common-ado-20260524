from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

RiskCheckStatus = Literal["pass", "warning", "blocked"]


@dataclass(frozen=True)
class RiskPolicyOrderContext:
    side: str
    asset_class: str = "equity"
    symbol: str | None = None
    is_live: bool = False
    reduces_exposure: bool = False
    has_approval: bool = False
    borrow_locate_available: bool | None = None


@dataclass(frozen=True)
class RiskPolicyPortfolioContext:
    gross_exposure_pct: float | None = None
    net_exposure_pct: float | None = None
    long_exposure_pct: float | None = None
    short_exposure_pct: float | None = None
    single_name_pct: float | None = None
    sector_pct: float | None = None
    theme_pct: float | None = None
    correlated_cluster_pct: float | None = None
    leverage_multiple: float | None = None
    factor_beta_abs: float | None = None
    daily_loss_pct: float | None = None
    weekly_loss_pct: float | None = None
    drawdown_pct: float | None = None
    adv_participation_pct: float | None = None
    liquidity_score: float | None = None
    exit_horizon_days: float | None = None
    bid_ask_spread_bps: float | None = None
    slippage_bps: float | None = None
    quote_age_seconds: int | None = None
    security_master_age_seconds: int | None = None
    vendor_quorum: int | None = None
    symbol_identity_locked: bool | None = None
    pending_corporate_action: bool | None = None
    adjustment_statuses: frozenset[str] = field(default_factory=frozenset)
    coverage_pct: float | None = None
    active_overlay_triggers: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class RiskPolicyCheck:
    check_id: str
    status: RiskCheckStatus
    message: str
    observed: Any = None
    limit: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RiskPolicyEvaluationResult:
    checks: tuple[RiskPolicyCheck, ...]
    effective_limits: dict[str, Any]
    triggered_overlays: tuple[str, ...]
    audit_metadata: dict[str, Any]

    @property
    def blocked(self) -> bool:
        return any(check.status == "blocked" for check in self.checks)

    @property
    def warnings(self) -> tuple[RiskPolicyCheck, ...]:
        return tuple(check for check in self.checks if check.status == "warning")


def evaluate_complete_risk_policy(
    strategy_policy: Any | None,
    *,
    account_policy: Any | None = None,
    order: RiskPolicyOrderContext | None = None,
    portfolio: RiskPolicyPortfolioContext | None = None,
    fail_on_missing_live_context: bool = True,
) -> RiskPolicyEvaluationResult:
    checks: list[RiskPolicyCheck] = []
    triggered_overlays: list[str] = []
    effective_limits: dict[str, Any] = {}

    policy_enabled = bool(_get(strategy_policy, "enabled", True)) if strategy_policy is not None else False
    if strategy_policy is not None and not policy_enabled:
        checks.append(_check("strategy_policy.enabled", "pass", "Strategy risk policy is disabled."))
    elif strategy_policy is None and account_policy is None:
        checks.append(_check("risk_policy.present", "blocked", "No strategy or account risk policy is available."))

    _evaluate_trading_permissions(
        checks,
        effective_limits,
        strategy_policy=strategy_policy,
        account_policy=account_policy,
        order=order,
    )
    _evaluate_exposure_limits(
        checks,
        effective_limits,
        strategy_policy=strategy_policy,
        account_policy=account_policy,
        portfolio=portfolio,
        live=bool(order and order.is_live),
        fail_on_missing_live_context=fail_on_missing_live_context,
    )
    _evaluate_liquidity_limits(
        checks,
        effective_limits,
        strategy_policy=strategy_policy,
        account_policy=account_policy,
        portfolio=portfolio,
        live=bool(order and order.is_live),
        fail_on_missing_live_context=fail_on_missing_live_context,
    )
    _evaluate_data_quality(
        checks,
        strategy_policy=strategy_policy,
        portfolio=portfolio,
        live=bool(order and order.is_live),
        fail_on_missing_live_context=fail_on_missing_live_context,
    )
    _evaluate_overlays(
        checks,
        effective_limits,
        triggered_overlays,
        strategy_policy=strategy_policy,
        order=order,
        portfolio=portfolio,
    )

    if not checks:
        checks.append(_check("risk_policy.evaluated", "pass", "Risk policy evaluated with no configured checks."))

    audit_metadata = {
        "strategyOperatingMode": _get(strategy_policy, "operatingMode"),
        "checkCount": len(checks),
        "blocked": any(check.status == "blocked" for check in checks),
        "triggeredOverlays": tuple(triggered_overlays),
    }
    return RiskPolicyEvaluationResult(
        checks=tuple(checks),
        effective_limits=effective_limits,
        triggered_overlays=tuple(triggered_overlays),
        audit_metadata=audit_metadata,
    )


def risk_policy_event_rows(result: RiskPolicyEvaluationResult) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for index, check in enumerate(result.checks):
        if check.status == "pass":
            continue
        rows.append(
            {
                "scope": "strategy",
                "policy_type": "risk_policy",
                "decision": "blocked" if check.status == "blocked" else "warn",
                "reason_code": check.check_id,
                "message": check.message,
                "policy_id": check.metadata.get("policy_id") or "complete-risk-policy",
                "metadata": {
                    "index": index,
                    "observed": check.observed,
                    "limit": check.limit,
                    **check.metadata,
                },
            }
        )
    return tuple(rows)


def _evaluate_trading_permissions(
    checks: list[RiskPolicyCheck],
    effective_limits: dict[str, Any],
    *,
    strategy_policy: Any | None,
    account_policy: Any | None,
    order: RiskPolicyOrderContext | None,
) -> None:
    strategy_permissions = _get(strategy_policy, "tradingPermissions")
    allowed_sides = _intersect(
        _list(_get(strategy_permissions, "allowedSides")),
        _list(_get(account_policy, "allowedSides")),
    )
    allowed_assets = _intersect(
        _list(_get(strategy_permissions, "allowedAssetClasses")),
        _list(_get(account_policy, "allowedAssetClasses")),
    )
    reduce_only = bool(_get(strategy_permissions, "reduceOnly", False)) or bool(_get(account_policy, "reduceOnly", False))
    allow_live = _strict_bool(_get(strategy_permissions, "allowLiveOrders"), _get(account_policy, "allowLiveOrders"))
    require_borrow = bool(_get(strategy_permissions, "requireBorrowLocate", True)) or bool(
        _get(account_policy, "requireBorrowLocate", True)
    )

    if allowed_sides:
        effective_limits["allowedSides"] = tuple(allowed_sides)
    if allowed_assets:
        effective_limits["allowedAssetClasses"] = tuple(allowed_assets)
    effective_limits["reduceOnly"] = reduce_only
    if allow_live is not None:
        effective_limits["allowLiveOrders"] = allow_live

    if order is None:
        return

    side = order.side.strip().lower()
    asset_class = order.asset_class.strip().lower()
    if allowed_sides and side not in allowed_sides:
        checks.append(_check("trading.allowed_sides", "blocked", "Order side is not allowed by effective policy.", side, allowed_sides))
    if allowed_assets and asset_class not in allowed_assets:
        checks.append(
            _check("trading.allowed_asset_classes", "blocked", "Asset class is not allowed by effective policy.", asset_class, allowed_assets)
        )
    if reduce_only and not order.reduces_exposure:
        checks.append(_check("trading.reduce_only", "blocked", "Effective policy is reduce-only for new exposure."))
    if order.is_live and allow_live is False:
        checks.append(_check("trading.live_permission", "blocked", "Effective policy does not permit live orders."))
    if side == "short" and require_borrow and order.borrow_locate_available is not True:
        checks.append(_check("trading.borrow_locate", "blocked", "Short orders require confirmed borrow/locate availability."))


def _evaluate_exposure_limits(
    checks: list[RiskPolicyCheck],
    effective_limits: dict[str, Any],
    *,
    strategy_policy: Any | None,
    account_policy: Any | None,
    portfolio: RiskPolicyPortfolioContext | None,
    live: bool,
    fail_on_missing_live_context: bool,
) -> None:
    limits = _get(strategy_policy, "exposureLimits")
    configured = {
        "exposure.max_gross": ("maxGrossExposurePct", "gross_exposure_pct", _min_limit(_get(limits, "maxGrossExposurePct"), _get(account_policy, "maxGrossExposurePct"))),
        "exposure.max_net": ("maxNetExposurePct", "net_exposure_pct", _min_limit(_get(limits, "maxNetExposurePct"), _get(account_policy, "maxNetExposurePct"))),
        "exposure.max_long": ("maxLongExposurePct", "long_exposure_pct", _get(limits, "maxLongExposurePct")),
        "exposure.max_short": ("maxShortExposurePct", "short_exposure_pct", _get(limits, "maxShortExposurePct")),
        "exposure.max_single_name": ("maxSingleNamePct", "single_name_pct", _get(limits, "maxSingleNamePct")),
        "exposure.max_sector": ("maxSectorPct", "sector_pct", _get(limits, "maxSectorPct")),
        "exposure.max_theme": ("maxThemePct", "theme_pct", _get(limits, "maxThemePct")),
        "exposure.max_correlated_cluster": ("maxCorrelatedClusterPct", "correlated_cluster_pct", _get(limits, "maxCorrelatedClusterPct")),
        "exposure.max_leverage": ("maxLeverageMultiple", "leverage_multiple", _get(limits, "maxLeverageMultiple")),
        "exposure.max_factor_beta": ("maxFactorBetaAbs", "factor_beta_abs", _get(limits, "maxFactorBetaAbs")),
        "loss.daily": ("dailyLossLimitPct", "daily_loss_pct", _min_limit(_get(limits, "dailyLossLimitPct"), _get(account_policy, "maxDailyLossPct"))),
        "loss.weekly": ("weeklyLossLimitPct", "weekly_loss_pct", _get(limits, "weeklyLossLimitPct")),
        "drawdown.reduce": ("drawdownReducePct", "drawdown_pct", _get(limits, "drawdownReducePct")),
        "drawdown.block": ("drawdownBlockPct", "drawdown_pct", _get(limits, "drawdownBlockPct")),
    }
    for check_id, (limit_name, context_name, limit) in configured.items():
        if limit is None:
            continue
        effective_limits[limit_name] = limit
        observed = getattr(portfolio, context_name) if portfolio is not None else None
        _append_threshold_check(
            checks,
            check_id,
            observed=observed,
            limit=limit,
            message=f"{limit_name} breached.",
            live=live,
            fail_on_missing_live_context=fail_on_missing_live_context,
        )


def _evaluate_liquidity_limits(
    checks: list[RiskPolicyCheck],
    effective_limits: dict[str, Any],
    *,
    strategy_policy: Any | None,
    account_policy: Any | None,
    portfolio: RiskPolicyPortfolioContext | None,
    live: bool,
    fail_on_missing_live_context: bool,
) -> None:
    limits = _get(strategy_policy, "liquidityLimits")
    configured = {
        "liquidity.adv_participation": ("maxAdvParticipationPct", "adv_participation_pct", _min_limit(_get(limits, "maxAdvParticipationPct"), _get(account_policy, "maxAdvParticipationPct")), False),
        "liquidity.score": ("minLiquidityScore", "liquidity_score", _get(limits, "minLiquidityScore"), True),
        "liquidity.exit_horizon": ("maxExitHorizonDays", "exit_horizon_days", _get(limits, "maxExitHorizonDays"), False),
        "liquidity.spread": ("maxBidAskSpreadBps", "bid_ask_spread_bps", _get(limits, "maxBidAskSpreadBps"), False),
        "liquidity.slippage": ("maxSlippageBps", "slippage_bps", _get(limits, "maxSlippageBps"), False),
    }
    for check_id, (limit_name, context_name, limit, minimum_required) in configured.items():
        if limit is None:
            continue
        effective_limits[limit_name] = limit
        observed = getattr(portfolio, context_name) if portfolio is not None else None
        _append_threshold_check(
            checks,
            check_id,
            observed=observed,
            limit=limit,
            message=f"{limit_name} breached.",
            live=live,
            fail_on_missing_live_context=fail_on_missing_live_context,
            minimum_required=minimum_required,
        )


def _evaluate_data_quality(
    checks: list[RiskPolicyCheck],
    *,
    strategy_policy: Any | None,
    portfolio: RiskPolicyPortfolioContext | None,
    live: bool,
    fail_on_missing_live_context: bool,
) -> None:
    gates = _get(strategy_policy, "dataQualityGates")
    if gates is None:
        return
    _append_threshold_check(
        checks,
        "data_quality.quote_freshness",
        observed=getattr(portfolio, "quote_age_seconds") if portfolio is not None else None,
        limit=_get(gates, "maxQuoteAgeSeconds"),
        message="Quote snapshot is stale.",
        live=live,
        fail_on_missing_live_context=fail_on_missing_live_context,
    )
    _append_threshold_check(
        checks,
        "data_quality.security_master_freshness",
        observed=getattr(portfolio, "security_master_age_seconds") if portfolio is not None else None,
        limit=_get(gates, "maxSecurityMasterAgeSeconds"),
        message="Security master snapshot is stale.",
        live=live,
        fail_on_missing_live_context=fail_on_missing_live_context,
    )
    _append_threshold_check(
        checks,
        "data_quality.vendor_quorum",
        observed=getattr(portfolio, "vendor_quorum") if portfolio is not None else None,
        limit=_get(gates, "minVendorQuorum"),
        message="Vendor quorum is below policy.",
        live=live,
        fail_on_missing_live_context=fail_on_missing_live_context,
        minimum_required=True,
    )
    if _get(gates, "requireSymbolIdentityLock", False) and portfolio is not None and portfolio.symbol_identity_locked is not True:
        checks.append(_check("data_quality.symbol_identity_lock", "blocked", "Symbol identity lock is required."))
    if _get(gates, "corporateActionPolicy") == "freeze":
        pending = getattr(portfolio, "pending_corporate_action") if portfolio is not None else None
        if pending is True:
            checks.append(_check("data_quality.corporate_action_freeze", "blocked", "Pending corporate action freezes new risk."))
        elif pending is None and live and fail_on_missing_live_context:
            checks.append(_check("data_quality.corporate_action_context", "blocked", "Corporate-action context is required."))
    required_adjustments = set(_list(_get(gates, "requiredAdjustmentStatuses")))
    if required_adjustments:
        observed = set(portfolio.adjustment_statuses) if portfolio is not None else set()
        missing = required_adjustments - observed
        if missing:
            checks.append(_check("data_quality.adjustment_status", "blocked", "Required adjustment statuses are missing.", sorted(observed), sorted(required_adjustments)))
    _append_threshold_check(
        checks,
        "data_quality.coverage",
        observed=getattr(portfolio, "coverage_pct") if portfolio is not None else None,
        limit=_get(gates, "minCoveragePct"),
        message="Coverage is below policy.",
        live=live,
        fail_on_missing_live_context=fail_on_missing_live_context,
        minimum_required=True,
    )


def _evaluate_overlays(
    checks: list[RiskPolicyCheck],
    effective_limits: dict[str, Any],
    triggered_overlays: list[str],
    *,
    strategy_policy: Any | None,
    order: RiskPolicyOrderContext | None,
    portfolio: RiskPolicyPortfolioContext | None,
) -> None:
    overlays = _get(strategy_policy, "overlays")
    if overlays is None or portfolio is None:
        return
    active = set(portfolio.active_overlay_triggers)
    for bucket in ("regime", "event", "liquidityStress", "correlationShock", "dataQuality"):
        for rule in _items(_get(overlays, bucket)):
            if not bool(_get(rule, "enabled", True)):
                continue
            rule_id = str(_get(rule, "id"))
            trigger = str(_get(rule, "trigger"))
            if rule_id not in active and trigger not in active:
                continue
            action = str(_get(rule, "action"))
            triggered_overlays.append(rule_id)
            if _get(rule, "exposureReductionPct") is not None:
                current = effective_limits.get("overlayExposureReductionPct")
                effective_limits["overlayExposureReductionPct"] = max(float(current or 0.0), float(_get(rule, "exposureReductionPct")))
            if _get(rule, "requireApproval", False) and order is not None and not order.has_approval:
                checks.append(_check(f"overlay.{rule_id}.approval", "blocked", "Triggered overlay requires approval."))
            elif action == "warn":
                checks.append(_check(f"overlay.{rule_id}", "warning", "Risk overlay is active."))
            elif action in {"block_new_orders", "freeze_buys", "reduce_only"} and order is not None and not order.reduces_exposure:
                checks.append(_check(f"overlay.{rule_id}", "blocked", "Risk overlay blocks new exposure."))
            elif action == "liquidate":
                checks.append(_check(f"overlay.{rule_id}", "blocked", "Risk overlay requires liquidation workflow."))
            elif action == "reduce_exposure":
                checks.append(_check(f"overlay.{rule_id}", "warning", "Risk overlay reduces effective exposure."))


def _append_threshold_check(
    checks: list[RiskPolicyCheck],
    check_id: str,
    *,
    observed: Any,
    limit: Any,
    message: str,
    live: bool,
    fail_on_missing_live_context: bool,
    minimum_required: bool = False,
) -> None:
    if limit is None:
        return
    if observed is None:
        status: RiskCheckStatus = "blocked" if live and fail_on_missing_live_context else "warning"
        checks.append(_check(check_id, status, f"{message} Context value is missing.", observed, limit))
        return
    observed_value = abs(float(observed))
    limit_value = float(limit)
    breached = observed_value < limit_value if minimum_required else observed_value > limit_value
    if breached:
        checks.append(_check(check_id, "blocked", message, observed_value, limit_value))


def _get(source: Any | None, name: str, default: Any = None) -> Any:
    if source is None:
        return default
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        return [str(item).strip().lower() for item in value if str(item).strip()]
    return []


def _items(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    return []


def _intersect(left: list[Any], right: list[Any]) -> list[Any]:
    if left and right:
        return [item for item in left if item in set(right)]
    return left or right


def _min_limit(*values: Any) -> float | None:
    numeric = [float(value) for value in values if value is not None]
    return min(numeric) if numeric else None


def _strict_bool(*values: Any) -> bool | None:
    present = [bool(value) for value in values if value is not None]
    if not present:
        return None
    return all(present)


def _check(
    check_id: str,
    status: RiskCheckStatus,
    message: str,
    observed: Any = None,
    limit: Any = None,
    metadata: dict[str, Any] | None = None,
) -> RiskPolicyCheck:
    return RiskPolicyCheck(check_id=check_id, status=status, message=message, observed=observed, limit=limit, metadata=metadata or {})
