"""Mandatory contract/funding validation wrapper for guarded paper plans."""
from __future__ import annotations
import math
from research.btc_lab.paper_execution import prepare_paper_order
from research.btc_lab.paper_market_costs import (MarketCostDataError, estimate_funding_cost, validate_paper_order_constraints, validate_usdm_contract_metadata)
from research.btc_lab.binance_paper_market_data import (BinancePaperDataUnavailable, collect_paper_market_inputs)

def prepare_guarded_paper_order(signal, risk_result, *, contract_metadata, as_of_ms, expected_funding_times_ms, funding_records, max_total_risk_usdt, ledger=None):
    """Prepare a paper plan only after contract filters and full funding checks."""
    blocked = prepare_paper_order(signal, risk_result)
    if blocked.get("status") != "READY_FOR_PAPER":
        return blocked
    try:
        budget = float(max_total_risk_usdt)
    except (TypeError, ValueError, OverflowError):
        return {"status": "BLOCKED", "reason": "INVALID_TOTAL_RISK_BUDGET", "order_submitted": False}
    if not math.isfinite(budget) or budget <= 0:
        return {"status": "BLOCKED", "reason": "INVALID_TOTAL_RISK_BUDGET", "order_submitted": False}
    try:
        contract = validate_usdm_contract_metadata(contract_metadata, as_of_ms=as_of_ms)
        constraints = validate_paper_order_constraints(contract, entry_price=blocked["entry_reference"], stop_price=blocked["stop_loss"], quantity_btc=blocked["quantity_btc"])
        funding = estimate_funding_cost(side=blocked["side"], quantity_btc=blocked["quantity_btc"], expected_funding_times_ms=expected_funding_times_ms, funding_records=funding_records)
    except MarketCostDataError as exc:
        return {"status": "BLOCKED", "reason": str(exc), "order_submitted": False}
    try:
        base_risk = float(risk_result.get("estimated_loss_including_assumed_costs"))
    except (TypeError, ValueError, OverflowError):
        return {"status": "BLOCKED", "reason": "INVALID_BASE_RISK_ESTIMATE", "order_submitted": False}
    if not math.isfinite(base_risk) or base_risk < 0:
        return {"status": "BLOCKED", "reason": "INVALID_BASE_RISK_ESTIMATE", "order_submitted": False}
    funding_reserve = max(0.0, funding["funding_cost_usdt"])
    total_risk = base_risk + funding_reserve
    if total_risk > budget:
        return {"status": "BLOCKED", "reason": "TOTAL_RISK_BUDGET_EXCEEDED", "estimated_total_risk_usdt": total_risk, "max_total_risk_usdt": budget, "order_submitted": False}
    plan = {**blocked, "market_cost_validation": {"contract": contract, "order_constraints": constraints, "funding": funding, "base_risk_usdt": base_risk, "funding_reserve_usdt": funding_reserve, "estimated_total_risk_usdt": total_risk, "max_total_risk_usdt": budget, "validated_at_ms": as_of_ms, "status": "VALIDATED"}}
    if ledger is not None:
        ledger.record_plan(plan)
    return plan


def prepare_guarded_paper_order_from_binance(signal, risk_result, *, as_of_ms, expected_funding_times_ms, max_total_risk_usdt, request_get=None, ledger=None):
    """Collect fresh official inputs, then pass through every guarded paper check.

    Network/data failures fail closed. This is still paper planning only and
    cannot submit, amend, or cancel an exchange order.
    """
    try:
        snapshot = collect_paper_market_inputs(
            expected_funding_times_ms=expected_funding_times_ms,
            as_of_ms=as_of_ms,
            request_get=request_get,
        )
    except (BinancePaperDataUnavailable, MarketCostDataError) as exc:
        return {"status": "BLOCKED", "reason": str(exc), "order_submitted": False}
    plan = prepare_guarded_paper_order(
        signal, risk_result,
        contract_metadata=snapshot["contract_metadata"],
        as_of_ms=snapshot["collected_at_ms"],
        expected_funding_times_ms=expected_funding_times_ms,
        funding_records=snapshot["funding_records"],
        max_total_risk_usdt=max_total_risk_usdt,
        ledger=ledger,
    )
    if plan.get("status") == "READY_FOR_PAPER":
        plan["market_cost_validation"]["collection_source"] = snapshot["source"]
    return plan
