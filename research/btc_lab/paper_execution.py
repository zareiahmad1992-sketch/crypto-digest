"""Paper-only order planning and Mark Price fill simulation.

This module never calls an exchange, Telegram, broker, or order endpoint.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import math

from research.btc_lab.mark_price_execution_replay import (
    TARGET_R_MULTIPLES,
    simulate_mark_trade,
)


def _blocked(reason):
    return {"status": "BLOCKED", "reason": reason, "order_submitted": False}


def _positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(number) and number > 0


def _signal_id(signal):
    identity = {
        "policy_id": signal.get("policy_id"),
        "candidate": signal.get("candidate"),
        "horizon_hours": signal.get("horizon_hours"),
        "setup_close_time_ms": signal.get("setup_close_time_ms"),
    }
    if not all(identity.values()):
        return None
    raw = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def prepare_paper_order(signal, risk_result, *, ledger=None):
    """Create a simulated order plan only after both confirmation and risk pass."""
    if signal.get("confirmation_status") != "CONFIRMED":
        return _blocked("ENTRY_CONFIRMATION_REQUIRED")
    if signal.get("authorization_status") != "ENTRY_READY":
        return _blocked("MARK_PRICE_ENTRY_NOT_AUTHORIZED")
    if risk_result.get("status") != "SIZED_RESEARCH_ONLY":
        return _blocked("RISK_GATE_BLOCKED")
    if risk_result.get("order_submitted") is not False:
        return _blocked("RISK_RESULT_NOT_RESEARCH_ONLY")

    signal_id = _signal_id(signal)
    if signal_id is None:
        return _blocked("INCOMPLETE_SIGNAL_IDENTITY")
    side = str(signal.get("side", "")).upper()
    entry = signal.get("entry_mark_price")
    stop = (signal.get("risk_plan") or {}).get("stop_loss")
    quantity = risk_result.get("quantity_btc")
    if side not in ("LONG", "SHORT") or not all(_positive(x) for x in (entry, stop, quantity)):
        return _blocked("INVALID_PAPER_ORDER_INPUT")
    entry, stop, quantity = float(entry), float(stop), float(quantity)
    if (side == "LONG" and stop >= entry) or (side == "SHORT" and stop <= entry):
        return _blocked("STOP_ON_WRONG_SIDE")
    risk_entry = risk_result.get("entry_reference")
    risk_stop = risk_result.get("stop_reference")
    if not _positive(risk_entry) or not math.isclose(float(risk_entry), entry, rel_tol=1e-9, abs_tol=1e-8):
        return _blocked("RISK_ENTRY_REFERENCE_MISMATCH")
    if not _positive(risk_stop) or not math.isclose(float(risk_stop), stop, rel_tol=1e-9, abs_tol=1e-8):
        return _blocked("RISK_STOP_REFERENCE_MISMATCH")

    risk = abs(entry - stop)
    sign = 1.0 if side == "LONG" else -1.0
    targets = {f"{int(r)}R": entry + sign * risk * r for r in TARGET_R_MULTIPLES}
    plan = {
        "status": "READY_FOR_PAPER",
        "signal_id": signal_id,
        "policy_id": signal["policy_id"],
        "candidate": signal["candidate"],
        "horizon_hours": int(signal["horizon_hours"]),
        "setup_close_time_ms": int(signal["setup_close_time_ms"]),
        "signal_close_time_ms": int(signal["confirmation_close_time_ms"]),
        "entry_open_time_ms": int(signal["entry_open_time_ms"]),
        "side": side,
        "entry_reference": entry,
        "stop_loss": stop,
        "risk_per_btc": risk,
        "quantity_btc": quantity,
        "notional_reference": entry * quantity,
        "targets": targets,
        "risk_result": risk_result,
        "execution_mode": "PAPER_ONLY",
        "exchange_order_id": None,
        "order_submitted": False,
    }
    if ledger is not None:
        ledger.record_plan(plan)
    return plan


def apply_paper_fill(book, plan, mark_bar, *, ledger=None):
    """Record a paper fill only from the exact expected Mark Price 15m open."""
    if plan.get("status") != "READY_FOR_PAPER":
        return _blocked("PAPER_PLAN_NOT_READY")
    signal_id = plan["signal_id"]
    if ledger is not None:
        recovered = ledger.recover()["positions"]
        stored = recovered.get(signal_id)
        if stored is not None:
            if stored["status"] != "READY_FOR_PAPER":
                return _blocked("DUPLICATE_SIGNAL")
            if stored["plan"] != plan:
                return _blocked("PERSISTED_PLAN_MISMATCH")
    if signal_id in book:
        return _blocked("DUPLICATE_SIGNAL")
    if (
        mark_bar.get("source") != "binance_usdm_mark_price"
        or mark_bar.get("symbol") != "BTCUSDT"
        or mark_bar.get("interval") != "15m"
    ):
        return _blocked("WRONG_EXECUTION_DATA_SOURCE")
    if int(mark_bar.get("open_time_ms", -1)) != int(plan["entry_open_time_ms"]):
        return _blocked("MISSING_EXPECTED_MARK_PRICE_OPEN")
    if not _positive(mark_bar.get("open")):
        return _blocked("INVALID_MARK_PRICE_FILL")
    fill = float(mark_bar["open"])
    side = plan["side"]
    stop = float(plan["stop_loss"])
    if (side == "LONG" and stop >= fill) or (side == "SHORT" and stop <= fill):
        return _blocked("MARK_BASIS_STOP_INVALID")
    position = {
        **plan,
        "status": "PAPER_OPEN",
        "entry_fill_mark_price": fill,
        "entry_fill_time_ms": int(mark_bar["open_time_ms"]),
        "risk_per_btc_actual": abs(fill - stop),
        "execution_source": "binance_usdm_mark_price",
        "order_submitted": False,
    }
    if ledger is not None:
        ledger.record_fill(position)
    book[signal_id] = position
    return position


def simulate_paper_exit(position, mark_bars, *, target_r, fee_bps_per_side=5.0,
                        slippage_bps_per_side=2.0, ledger=None):
    """Replay a paper position's exit using Mark Price bars, never Last Price."""
    if position.get("status") != "PAPER_OPEN":
        return _blocked("PAPER_POSITION_NOT_OPEN")
    if target_r not in TARGET_R_MULTIPLES:
        return _blocked("UNSUPPORTED_TARGET")
    opens = [int(row["open_time_ms"]) for row in mark_bars]
    expected = int(position["entry_open_time_ms"])
    entry_index = bisect.bisect_left(opens, expected)
    if entry_index >= len(mark_bars) or opens[entry_index] != expected:
        return _blocked("MISSING_EXPECTED_MARK_PRICE_OPEN")
    plan = {"side": position["side"], "stop_loss": position["stop_loss"]}
    trade = simulate_mark_trade(
        mark_bars, entry_index=entry_index,
        signal_close_time_ms=int(position["signal_close_time_ms"]),
        horizon_hours=int(position["horizon_hours"]),
        plan=plan, target_r=target_r,
        fee_bps_per_side=fee_bps_per_side,
        slippage_bps_per_side=slippage_bps_per_side,
        mark_opens=opens,
    )
    if trade.get("status") != "CLOSED":
        result = {
            "status": "PAPER_EXIT_INCOMPLETE",
            "signal_id": position["signal_id"],
            "trade": trade,
            "order_submitted": False,
        }
        if ledger is not None:
            ledger.record_exit(result)
        return result
    result = {
        "status": "PAPER_CLOSED",
        "signal_id": position["signal_id"],
        "target_r": target_r,
        "trade": trade,
        "order_submitted": False,
    }
    if ledger is not None:
        ledger.record_exit(result)
    return result
