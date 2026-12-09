"""End-to-end fail-closed paper session orchestration; no exchange order path."""
from __future__ import annotations
from research.btc_lab.paper_portfolio_risk import calculate_paper_risk
from research.btc_lab.paper_order_guards import prepare_guarded_paper_order_from_binance
from research.btc_lab.paper_execution import prepare_paper_order
from research.btc_lab.risk_controls import RiskLimits
from research.btc_lab.paper_fill_guards import guarded_paper_fill, recover_paper_session

def prepare_paper_session(signal, ledger, safety_latch, *, equity, spread_bps, data_age_seconds, as_of_ms, expected_funding_times_ms, max_total_risk_usdt, limits=RiskLimits(), request_get=None):
    """Require confirmed entry, inactive persistent latch, portfolio sizing,
    fresh official contract/funding inputs, then persist a guarded paper plan.

    This function cannot fill a position or submit/amend/cancel an exchange order.
    """
    if signal.get("confirmation_status") != "CONFIRMED":
        return prepare_paper_order(signal, {})
    if signal.get("authorization_status") != "ENTRY_READY":
        return {"status": "BLOCKED", "reason": "MARK_PRICE_ENTRY_NOT_AUTHORIZED", "order_submitted": False}
    risk = calculate_paper_risk(
        ledger, equity=equity, entry=signal.get("entry_mark_price"),
        stop=(signal.get("risk_plan") or {}).get("stop_loss"),
        side=signal.get("side"), spread_bps=spread_bps,
        data_age_seconds=data_age_seconds, as_of_ms=as_of_ms,
        kill_switch_latch=safety_latch, limits=limits,
    )
    if risk.get("status") != "SIZED_RESEARCH_ONLY":
        return {"status": "BLOCKED", "reason": risk.get("reason", "RISK_GATE_BLOCKED"), "risk_result": risk, "order_submitted": False}
    return prepare_guarded_paper_order_from_binance(
        signal, risk, as_of_ms=as_of_ms,
        expected_funding_times_ms=expected_funding_times_ms,
        max_total_risk_usdt=max_total_risk_usdt,
        request_get=request_get, ledger=ledger,
    )


def restore_paper_session(ledger):
    """Restore pending plans and open paper positions after restart."""
    return recover_paper_session(ledger)


def apply_paper_session_fill(book, plan, mark_bar, *, max_entry_deviation_bps, ledger=None, fee_bps_per_side=5.0, slippage_bps_per_side=2.0):
    """Apply the independently guarded Mark Price fill within the paper session."""
    return guarded_paper_fill(
        book, plan, mark_bar,
        max_entry_deviation_bps=max_entry_deviation_bps,
        fee_bps_per_side=fee_bps_per_side,
        slippage_bps_per_side=slippage_bps_per_side,
        ledger=ledger,
    )
