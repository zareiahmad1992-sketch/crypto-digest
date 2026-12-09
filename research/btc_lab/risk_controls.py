"""Fail-closed position sizing and portfolio guardrails for BTC research.

This module calculates a hypothetical size only. It has no exchange, Telegram,
broker, filesystem, or order-submission integration.
"""
from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class RiskLimits:
    max_trade_risk_fraction: float = 0.0025  # 0.25% equity
    max_daily_loss_fraction: float = 0.01    # 1.00% equity
    max_open_risk_fraction: float = 0.005    # 0.50% equity
    max_notional_fraction: float = 1.0       # 1.00x equity, unlevered cap
    max_positions: int = 1
    max_spread_bps: float = 5.0
    max_data_age_seconds: int = 120


def _finite_positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number) and number > 0


def calculate_research_position(
    *,
    equity,
    entry,
    stop,
    side,
    daily_realized_pnl,
    open_risk_amount,
    open_positions,
    spread_bps,
    data_age_seconds,
    limits=RiskLimits(),
    fee_bps_per_side=5.0,
    slippage_bps_per_side=2.0,
):
    """Return a hypothetical quantity or a fail-closed block reason."""
    def blocked(reason):
        return {"status": "BLOCKED", "reason": reason, "order_submitted": False}

    if not isinstance(limits, RiskLimits):
        return blocked("INVALID_RISK_LIMITS")
    limit_values = (
        limits.max_trade_risk_fraction, limits.max_daily_loss_fraction,
        limits.max_open_risk_fraction, limits.max_notional_fraction,
        limits.max_spread_bps, limits.max_data_age_seconds,
    )
    try:
        parsed_limits = tuple(float(value) for value in limit_values)
    except (TypeError, ValueError, OverflowError):
        return blocked("INVALID_RISK_LIMITS")
    if (
        not all(math.isfinite(value) for value in parsed_limits)
        or any(value <= 0 for value in parsed_limits)
        or any(value > 1 for value in parsed_limits[:3])
        or not isinstance(limits.max_positions, int)
        or isinstance(limits.max_positions, bool)
        or limits.max_positions < 1
    ):
        return blocked("INVALID_RISK_LIMITS")

    if not _finite_positive(equity) or not _finite_positive(entry) or not _finite_positive(stop):
        return blocked("INVALID_EQUITY_OR_PRICE")
    side = str(side).upper()
    if side not in ("LONG", "SHORT"):
        return blocked("INVALID_SIDE")
    if (side == "LONG" and stop >= entry) or (side == "SHORT" and stop <= entry):
        return blocked("STOP_ON_WRONG_SIDE")
    numeric = (daily_realized_pnl, open_risk_amount, spread_bps,
               data_age_seconds, fee_bps_per_side, slippage_bps_per_side)
    try:
        daily_pnl, open_risk, spread, age, fee, slip = map(float, numeric)
    except (TypeError, ValueError, OverflowError):
        return blocked("INVALID_RISK_INPUT")
    if not all(math.isfinite(x) for x in (daily_pnl, open_risk, spread, age, fee, slip)):
        return blocked("NONFINITE_RISK_INPUT")
    if open_risk < 0 or spread < 0 or age < 0 or fee < 0 or slip < 0:
        return blocked("NEGATIVE_RISK_INPUT")
    if not isinstance(open_positions, int) or open_positions < 0:
        return blocked("INVALID_OPEN_POSITION_COUNT")
    if age > limits.max_data_age_seconds:
        return blocked("STALE_MARKET_DATA")
    if spread > limits.max_spread_bps:
        return blocked("SPREAD_LIMIT_EXCEEDED")
    if daily_pnl <= -float(equity) * limits.max_daily_loss_fraction:
        return blocked("DAILY_LOSS_LIMIT_REACHED")
    if open_positions >= limits.max_positions:
        return blocked("MAX_OPEN_POSITIONS_REACHED")
    equity = float(equity)
    open_risk = float(open_risk)
    available_portfolio_risk = equity * limits.max_open_risk_fraction - open_risk
    if available_portfolio_risk <= 0:
        return blocked("OPEN_RISK_BUDGET_EXHAUSTED")

    stop_distance = abs(float(entry) - float(stop))
    # Round-trip fee/slippage and observed spread are conservative per-unit
    # risk reserves. Funding is deliberately not estimated or silently omitted.
    round_trip_cost_per_unit = float(entry) * (2 * (fee + slip) + spread) / 10_000.0
    risk_per_unit = stop_distance + round_trip_cost_per_unit
    if not math.isfinite(risk_per_unit) or risk_per_unit <= 0:
        return blocked("INVALID_RISK_PER_UNIT")
    trade_budget = min(
        equity * limits.max_trade_risk_fraction,
        available_portfolio_risk,
    )
    qty_by_risk = trade_budget / risk_per_unit
    notional_cap = equity * limits.max_notional_fraction
    qty_by_notional = notional_cap / float(entry)
    quantity = min(qty_by_risk, qty_by_notional)
    if not math.isfinite(quantity) or quantity <= 0:
        return blocked("ZERO_POSITION_SIZE")
    estimated_loss = quantity * risk_per_unit
    notional = quantity * float(entry)
    return {
        "status": "SIZED_RESEARCH_ONLY",
        "side": side,
        "quantity_btc": quantity,
        "entry_reference": float(entry),
        "stop_reference": float(stop),
        "notional": notional,
        "estimated_loss_including_assumed_costs": estimated_loss,
        "equity_risk_fraction": estimated_loss / equity,
        "notional_equity_multiple": notional / equity,
        "assumptions": {
            "fee_bps_per_side": fee,
            "slippage_bps_per_side": slip,
            "observed_spread_bps": spread,
            "funding_included": False,
        },
        "order_submitted": False,
    }
