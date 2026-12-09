"""Fail-closed Mark Price fill guard and restart recovery for paper sessions."""
from __future__ import annotations
import math
from research.btc_lab.paper_execution import apply_paper_fill

def guarded_paper_fill(book, plan, mark_bar, *, max_entry_deviation_bps, fee_bps_per_side=5.0, slippage_bps_per_side=2.0, ledger=None):
    """Reject excessive entry drift or realized-at-open risk above plan budget."""
    try:
        cap=float(max_entry_deviation_bps); fee=float(fee_bps_per_side); slip=float(slippage_bps_per_side)
        fill=float(mark_bar.get("open")); reference=float(plan.get("entry_reference"))
        stop=float(plan.get("stop_loss")); qty=float(plan.get("quantity_btc"))
    except (TypeError,ValueError,OverflowError):
        return {"status":"BLOCKED","reason":"INVALID_FILL_GUARD_INPUT","order_submitted":False}
    if not all(math.isfinite(x) for x in (cap,fee,slip,fill,reference,stop,qty)) or cap<0 or fee<0 or slip<0 or min(fill,reference,stop,qty)<=0:
        return {"status":"BLOCKED","reason":"INVALID_FILL_GUARD_INPUT","order_submitted":False}
    deviation=abs(fill-reference)/reference*10000.0
    if deviation>cap:
        return {"status":"BLOCKED","reason":"ENTRY_DEVIATION_LIMIT_EXCEEDED","entry_deviation_bps":deviation,"max_entry_deviation_bps":cap,"order_submitted":False}
    side=plan.get("side")
    if (side=="LONG" and stop>=fill) or (side=="SHORT" and stop<=fill):
        return {"status":"BLOCKED","reason":"MARK_BASIS_STOP_INVALID","order_submitted":False}
    market=plan.get("market_cost_validation")
    if not isinstance(market,dict) or market.get("status")!="VALIDATED":
        return {"status":"BLOCKED","reason":"MARKET_COST_VALIDATION_REQUIRED","order_submitted":False}
    try:
        budget=float(market["max_total_risk_usdt"]); funding=max(0.0,float(market["funding_reserve_usdt"]))
    except (KeyError,TypeError,ValueError,OverflowError):
        return {"status":"BLOCKED","reason":"INVALID_STORED_RISK_BUDGET","order_submitted":False}
    if not math.isfinite(budget) or not math.isfinite(funding) or budget<=0:
        return {"status":"BLOCKED","reason":"INVALID_STORED_RISK_BUDGET","order_submitted":False}
    notional=fill*qty
    total=abs(fill-stop)*qty + notional*2.0*(fee+slip)/10000.0 + funding
    if total>budget:
        return {"status":"BLOCKED","reason":"ACTUAL_FILL_RISK_BUDGET_EXCEEDED","estimated_total_risk_usdt":total,"max_total_risk_usdt":budget,"order_submitted":False}
    if ledger is not None:
        try:
            stored=ledger.recover()["positions"].get(plan.get("signal_id"))
        except Exception:
            return {"status":"BLOCKED","reason":"PAPER_LEDGER_RECOVERY_FAILED","order_submitted":False}
        if stored is None or stored.get("status")!="READY_FOR_PAPER" or stored.get("plan")!=plan:
            return {"status":"BLOCKED","reason":"PERSISTED_PLAN_MISMATCH","order_submitted":False}
    if plan.get("signal_id") in book:
        return {"status":"BLOCKED","reason":"DUPLICATE_SIGNAL","order_submitted":False}
    position=apply_paper_fill({},plan,mark_bar,ledger=None)
    if position.get("status")!="PAPER_OPEN": return position
    position["entry_deviation_bps"]=deviation
    position["estimated_total_risk_at_fill_usdt"]=total
    position["max_total_risk_usdt"]=budget
    position["fill_cost_assumptions"]={"fee_bps_per_side":fee,"slippage_bps_per_side":slip,"funding_reserve_usdt":funding}
    if ledger is not None:
        ledger.record_fill(position)
    book[plan["signal_id"]]=position
    return position

def recover_paper_session(ledger):
    """Rebuild open/incomplete positions and pending plans after process restart."""
    recovered=ledger.recover()
    if recovered.get("status")!="RECOVERED":
        return {"status":"BLOCKED","reason":"PAPER_LEDGER_RECOVERY_FAILED","order_submitted":False}
    positions={}; pending={}; closed=[]
    for signal_id,state in recovered["positions"].items():
        status=state.get("status")
        if status in ("PAPER_OPEN","PAPER_EXIT_INCOMPLETE"): positions[signal_id]=state["position"]
        elif status=="READY_FOR_PAPER": pending[signal_id]=state["plan"]
        elif status=="PAPER_CLOSED": closed.append(signal_id)
        else: return {"status":"BLOCKED","reason":"UNKNOWN_RECOVERED_POSITION_STATE","order_submitted":False}
    return {"status":"RECOVERED","open_positions":positions,"pending_plans":pending,"closed_signal_ids":sorted(closed),"ledger_events":recovered["events"],"order_submitted":False}
