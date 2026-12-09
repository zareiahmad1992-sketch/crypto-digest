"""Derive fail-closed portfolio risk inputs from the durable paper ledger.

Equity, spread, data age, and kill-switch state must be supplied explicitly.
No balance is inferred, persisted, or fetched from an exchange.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from research.btc_lab.paper_ledger import PaperLedger, PaperLedgerError
from research.btc_lab.risk_controls import RiskLimits, calculate_research_position


def _number(value, name, *, positive=False):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PaperLedgerError(f"INVALID_PORTFOLIO_FIELD:{name}") from exc
    if not math.isfinite(number) or (positive and number <= 0):
        raise PaperLedgerError(f"INVALID_PORTFOLIO_FIELD:{name}")
    return number


def portfolio_metrics(ledger: PaperLedger, *, as_of_ms: int):
    """Return UTC-day realized PnL and current open risk from recovered events."""
    if not isinstance(as_of_ms, int) or as_of_ms < 0:
        raise PaperLedgerError("INVALID_AS_OF_TIMESTAMP")
    day_start_ms = (
        int(datetime.fromtimestamp(as_of_ms / 1000, tz=timezone.utc)
            .replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    )
    recovered = ledger.recover()
    daily_realized_pnl = 0.0
    open_risk_amount = 0.0
    open_positions = 0

    for state in recovered["positions"].values():
        status = state["status"]
        if status in ("PAPER_OPEN", "PAPER_EXIT_INCOMPLETE"):
            position = state["position"]
            quantity = _number(position.get("quantity_btc"), "quantity_btc", positive=True)
            risk_result = state["plan"].get("risk_result")
            if not isinstance(risk_result, dict):
                raise PaperLedgerError("MISSING_PERSISTED_RISK_RESULT")
            if risk_result.get("status") != "SIZED_RESEARCH_ONLY" or risk_result.get("order_submitted") is not False:
                raise PaperLedgerError("INVALID_PERSISTED_RISK_RESULT")
            risk_quantity = _number(risk_result.get("quantity_btc"), "risk_quantity_btc", positive=True)
            plan = state["plan"]
            if not math.isclose(risk_quantity, quantity, rel_tol=1e-9, abs_tol=1e-12):
                raise PaperLedgerError("PERSISTED_RISK_QUANTITY_MISMATCH")
            if not math.isclose(
                _number(risk_result.get("entry_reference"), "risk_entry_reference", positive=True),
                _number(plan.get("entry_reference"), "plan_entry_reference", positive=True),
                rel_tol=1e-9, abs_tol=1e-8,
            ):
                raise PaperLedgerError("PERSISTED_RISK_ENTRY_MISMATCH")
            if not math.isclose(
                _number(risk_result.get("stop_reference"), "risk_stop_reference", positive=True),
                _number(plan.get("stop_loss"), "plan_stop_loss", positive=True),
                rel_tol=1e-9, abs_tol=1e-8,
            ):
                raise PaperLedgerError("PERSISTED_RISK_STOP_MISMATCH")
            open_risk_amount += _number(
                risk_result.get("estimated_loss_including_assumed_costs"),
                "estimated_loss_including_assumed_costs",
                positive=True,
            )
            open_positions += 1
        elif status == "PAPER_CLOSED":
            position = state["position"]
            exit_result = state["exit"]
            trade = exit_result.get("trade")
            if not isinstance(trade, dict):
                raise PaperLedgerError("MISSING_CLOSED_TRADE_RESULT")
            exit_time = trade.get("exit_time_ms")
            if not isinstance(exit_time, int) or exit_time < 0:
                raise PaperLedgerError("INVALID_CLOSED_EXIT_TIMESTAMP")
            if day_start_ms <= exit_time <= as_of_ms:
                quantity = _number(position.get("quantity_btc"), "quantity_btc", positive=True)
                pnl_per_btc = _number(
                    trade.get("net_pnl_per_btc_assumed"), "net_pnl_per_btc_assumed"
                )
                daily_realized_pnl += pnl_per_btc * quantity

    return {
        "daily_realized_pnl": daily_realized_pnl,
        "open_risk_amount": open_risk_amount,
        "open_positions": open_positions,
        "utc_day_start_ms": day_start_ms,
        "as_of_ms": as_of_ms,
        "ledger_events": recovered["events"],
        "order_submitted": False,
    }


def calculate_paper_risk(
    ledger: PaperLedger,
    *,
    equity,
    entry,
    stop,
    side,
    spread_bps,
    data_age_seconds,
    as_of_ms,
    kill_switch_active=None,
    kill_switch_latch=None,
    limits=RiskLimits(),
    fee_bps_per_side=5.0,
    slippage_bps_per_side=2.0,
):
    """Size a hypothetical paper position using persisted portfolio exposure.

    Explicit equity and kill-switch state are mandatory inputs. This helper
    never creates an order or a paper fill.
    """
    if kill_switch_latch is not None:
        try:
            latch_state = kill_switch_latch.read()
            if not isinstance(latch_state, dict) or not isinstance(latch_state.get("active"), bool):
                raise ValueError("INVALID_LATCH_STATE")
        except Exception as exc:
            return {"status": "BLOCKED", "reason": f"PERSISTENT_KILL_SWITCH_UNAVAILABLE:{exc}",
                    "order_submitted": False}
        kill_switch_active = latch_state["active"]
    if not isinstance(kill_switch_active, bool):
        return {"status": "BLOCKED", "reason": "KILL_SWITCH_STATE_REQUIRED",
                "order_submitted": False}
    if kill_switch_active:
        return {"status": "BLOCKED", "reason": "KILL_SWITCH_ACTIVE",
                "order_submitted": False}
    try:
        metrics = portfolio_metrics(ledger, as_of_ms=as_of_ms)
    except (PaperLedgerError, OSError, ValueError, OverflowError) as exc:
        return {"status": "BLOCKED", "reason": f"PORTFOLIO_LEDGER_UNAVAILABLE:{exc}",
                "order_submitted": False}
    result = calculate_research_position(
        equity=equity,
        entry=entry,
        stop=stop,
        side=side,
        daily_realized_pnl=metrics["daily_realized_pnl"],
        open_risk_amount=metrics["open_risk_amount"],
        open_positions=metrics["open_positions"],
        spread_bps=spread_bps,
        data_age_seconds=data_age_seconds,
        limits=limits,
        fee_bps_per_side=fee_bps_per_side,
        slippage_bps_per_side=slippage_bps_per_side,
    )
    return {
        **result,
        "portfolio_snapshot": metrics,
        "kill_switch_active": False,
        "equity_source": "EXPLICIT_CALLER_INPUT_NOT_EXCHANGE_VERIFIED",
        "order_submitted": False,
    }
