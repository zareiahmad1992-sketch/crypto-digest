"""Isolated BOSWaves net-PnL scenario replay; never sends Telegram or places orders."""
from __future__ import annotations
import argparse, json, time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from supertrend_extensions import select_top_performers, INTERVAL_MS, calculate
from boswaves_historical_delivery_backtest import fetch_candles_range, replay_symbol

ALLOCATIONS = {
    "equal_25_each": [0.25, 0.25, 0.25, 0.25],
    "front_loaded_40_30_20_10": [0.40, 0.30, 0.20, 0.10],
    "back_loaded_10_20_30_40": [0.10, 0.20, 0.30, 0.40],
}
COSTS = {
    "zero_cost": (0.0, 0.0),
    "light_2bps_fee_1bps_slippage_each_side": (2.0, 1.0),
    "base_5bps_fee_2bps_slippage_each_side": (5.0, 2.0),
    "stress_10bps_fee_5bps_slippage_each_side": (10.0, 5.0),
}

def signed_move(direction, entry, exit_price):
    return (exit_price-entry) if direction == "LONG" else (entry-exit_price)

def evaluate_trade(event, candles, flip_by_ts, allocation, fee_bps, slip_bps):
    symbol, direction = event["symbol"], event["direction"]
    opened, entry = int(event["candle_open_ms"]), float(event["signal_price"])
    initial_stop = float(event["stop"])
    risk = abs(entry-initial_stop)
    if risk <= 0:
        return None
    long = direction == "LONG"
    targets = sorted(event["targets"], key=lambda x:int(x["index"]))
    stop = initial_stop
    remaining = 1.0
    gross_r = 0.0
    cost_r = 0.0
    hit_indices, fills = [], []
    outcome, exit_ts, final_exit = "open", None, None
    next_flip = next((t for t in sorted(flip_by_ts) if t > opened), None)

    def book(qty, px, label):
        nonlocal gross_r, cost_r, remaining
        if qty <= 0: return
        gross_r += qty * signed_move(direction, entry, px) / risk
        # Fee and slippage are charged on entry and exit notional, normalized by initial risk.
        cost_r += qty * ((fee_bps + slip_bps) / 10000.0) * (entry + px) / risk
        remaining -= qty
        fills.append({"type":label,"fraction":round(qty,6),"price":px})

    for c in candles:
        ts = int(c["timestamp_ms"])
        if ts <= opened:
            continue
        if next_flip is not None and ts >= next_flip:
            px = float(flip_by_ts[next_flip])
            book(remaining, px, "reversal")
            outcome, exit_ts, final_exit = "reversal", next_flip, px
            break
        sl_hit = float(c["low"]) <= stop if long else float(c["high"]) >= stop
        if sl_hit:
            op = float(c["open"])
            px = min(stop, op) if long else max(stop, op)
            book(remaining, px, "stop")
            outcome = "SL_after_TP" if hit_indices else "SL_before_TP"
            exit_ts, final_exit = ts, px
            break
        touched = [t for t in targets if int(t["index"]) not in hit_indices and
                   (float(c["high"]) >= float(t["price"]) if long else float(c["low"]) <= float(t["price"]))]
        for t in touched:
            idx = int(t["index"])
            qty = allocation[idx-1]
            book(qty, float(t["price"]), f"TP{idx}")
            hit_indices.append(idx)
            candidate = entry if idx == 1 else float(next(x["price"] for x in targets if int(x["index"]) == idx-1))
            stop = max(stop,candidate) if long else min(stop,candidate)

            # A target can tighten the stop during this candle. OHLC cannot reveal
            # whether price touched the target before revisiting that new stop.
            # Apply the conservative path: target fill, then the newly active stop
            # for all remaining size if the same candle's range also crosses it.
            tightened_stop_hit = (float(c["low"]) <= stop if long else float(c["high"]) >= stop)
            if tightened_stop_hit and remaining > 1e-9:
                op = float(c["open"])
                px = min(stop, op) if long else max(stop, op)
                book(remaining, px, "stop_after_same_candle_tp")
                outcome, exit_ts, final_exit = "SL_after_TP", ts, px
                break
            if remaining <= 1e-9:
                outcome, exit_ts, final_exit = "TP4", ts, float(targets[-1]["price"])
                break
        if outcome != "open":
            break
        if remaining <= 1e-9:
            outcome, exit_ts, final_exit = "TP4", ts, float(targets[-1]["price"])
            break
    if outcome == "open":
        last = candles[-1]
        final_exit = float(last["close"])
        # Mark-to-market only; exclude from realized statistics.
        unrealized_r = remaining * signed_move(direction, entry, final_exit) / risk
        unrealized_cost_r = remaining * ((fee_bps + slip_bps) / 10000.0) * (entry + final_exit) / risk
    else:
        unrealized_r = 0.0
        unrealized_cost_r = 0.0
    return {
        "symbol":symbol,"trade_id":event["trade_id"],"entry_ts":opened,"direction":direction,
        "entry":entry,"initial_stop":initial_stop,"risk_distance":risk,
        "outcome":outcome,"tp_hits":hit_indices,"exit_ts":exit_ts,
        "fills":fills,"gross_r":round(gross_r,8),"cost_r":round(cost_r,8),
        "net_r":round(gross_r-cost_r,8) if outcome!="open" else None,
        "unrealized_r_remaining_net_estimate":round(unrealized_r-unrealized_cost_r,8) if outcome=="open" else 0.0,
    }

def metrics(rows):
    realized=[r for r in rows if r["net_r"] is not None]
    vals=[r["net_r"] for r in realized]
    wins=[x for x in vals if x>0]
    losses=[x for x in vals if x<0]
    gp=sum(wins); gl=abs(sum(losses))
    return {
        "trades":len(realized),"open_marked_to_market":len(rows)-len(realized),
        "wins":len(wins),"losses":len(losses),"breakeven":sum(x==0 for x in vals),
        "win_rate":round(len(wins)/len(vals),4) if vals else None,
        "gross_r":round(sum(r["gross_r"] for r in realized),4),
        "cost_r":round(sum(r["cost_r"] for r in realized),4),
        "net_r":round(sum(vals),4),"expectancy_r":round(sum(vals)/len(vals),5) if vals else None,
        "profit_factor":round(gp/gl,4) if gl else (None if not gp else "infinite"),
        "avg_win_r":round(sum(wins)/len(wins),5) if wins else None,
        "avg_loss_r":round(sum(losses)/len(losses),5) if losses else None,
        "max_trade_r":round(max(vals),5) if vals else None,
        "min_trade_r":round(min(vals),5) if vals else None,
        "outcomes":dict(Counter(r["outcome"] for r in rows)),
    }


def diagnostic_group(rows):
    realized = [r for r in rows if r["net_r"] is not None]
    m = metrics(rows)
    durations = [(int(r["exit_ts"]) - int(r["entry_ts"])) / 3600000
                 for r in realized if r.get("exit_ts") is not None]
    same_candle = sum(any(fill["type"] == "stop_after_same_candle_tp" for fill in r["fills"])
                      for r in rows)
    return {
        **m,
        "avg_duration_hours": round(sum(durations) / len(durations), 2) if durations else None,
        "median_duration_hours": round(sorted(durations)[len(durations)//2], 2) if durations else None,
        "same_candle_tp_then_stop": same_candle,
        "by_direction": {d: metrics([r for r in rows if r["direction"] == d]) for d in ("LONG", "SHORT")},
        "by_tp_progress": {str(n): metrics([r for r in rows if len(r["tp_hits"]) == n])
                           for n in range(0, 5) if any(len(r["tp_hits"]) == n for r in rows)},
    }


def build_exit_diagnostics(rows, ranked_symbols):
    reversals = [r for r in rows if r["outcome"] == "reversal"]
    partial_stops = [r for r in rows if r["outcome"] == "SL_after_TP"]
    same_candle = [r for r in partial_stops
                   if any(fill["type"] == "stop_after_same_candle_tp" for fill in r["fills"])]
    later_stop = [r for r in partial_stops if r not in same_candle]
    target_sequences = Counter("+".join(str(x) for x in r["tp_hits"]) or "none"
                               for r in partial_stops)
    best_five = [x["symbol"] for x in ranked_symbols[:5]]
    per_best = {}
    for symbol in best_five:
        sr = [r for r in rows if r["symbol"] == symbol]
        per_best[symbol] = {
            "all_trades": diagnostic_group(sr),
            "reversal": diagnostic_group([r for r in sr if r["outcome"] == "reversal"]),
            "partial_tp_then_stop": diagnostic_group([r for r in sr if r["outcome"] == "SL_after_TP"]),
        }
    return {
        "basis": "equal 25% exits, base illustrative costs (5 bps fee + 2 bps slippage each side)",
        "reversal": diagnostic_group(reversals),
        "partial_tp_then_stop": {
            **diagnostic_group(partial_stops),
            "same_candle_stop": diagnostic_group(same_candle),
            "later_candle_stop": diagnostic_group(later_stop),
            "tp_hit_sequences": dict(target_sequences),
        },
        "top_five_symbols_by_prior_base_case_expectancy": per_best,
        "interpretation_limits": [
            "OHLC bars do not reveal true intrabar path; same-candle TP/stop order is conservatively modeled.",
            "Reversal exits are valued at the opposite flip candle close, not a reconstructed real-time fill.",
            "The five symbols are selected from the same 90-day sample, so their ranking is exploratory, not independent validation.",
            "Universe selection uses current top performers replayed backward and is subject to survivorship/selection bias.",
        ],
    }

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--days",type=int,default=90); p.add_argument("--limit",type=int,default=40)
    p.add_argument("--output",default="artifacts/boswaves_historical_net_pnl.json")
    a=p.parse_args()
    end=int(time.time()*1000); start=end-a.days*86400000
    symbols=[x["symbol"] for x in select_top_performers(limit=a.limit)]
    per_symbol={}; errors=[]; all_scenarios={}
    for i,sym in enumerate(symbols,1):
        try:
            candles=fetch_candles_range(sym,"15m",start-110*INTERVAL_MS["15m"],end)
            signals=replay_symbol(sym,candles,"15m",start,end)
            flips=calculate(candles)["flips"]
            flip_by_ts={int(f["timestamp_ms"]):float(f["flip_price"]) for f in flips}
            for alloc_name,alloc in ALLOCATIONS.items():
                for cost_name,(fee,slip) in COSTS.items():
                    key=f"{alloc_name}|{cost_name}"
                    all_scenarios.setdefault(key,[])
                    for ev in signals:
                        row=evaluate_trade(ev,candles,flip_by_ts,alloc,fee,slip)
                        if row: all_scenarios[key].append(row)
            print(f"[{i}/{len(symbols)}] {sym}: {len(signals)} signals")
        except Exception as exc:
            errors.append({"symbol":sym,"error":f"{type(exc).__name__}: {str(exc)[:200]}"})
    summary={k:metrics(v) for k,v in all_scenarios.items()}
    oos_cutoff = start + int((end-start)*0.70)
    chronological_validation = {
        "split_method":"first 70% chronological train, final 30% untouched OOS by entry timestamp",
        "oos_start_utc":datetime.fromtimestamp(oos_cutoff/1000,timezone.utc).isoformat(),
        "scenarios":{
            key:{
                "train":metrics([r for r in rows if int(r["entry_ts"]) < oos_cutoff]),
                "oos":metrics([r for r in rows if int(r["entry_ts"]) >= oos_cutoff]),
            } for key,rows in all_scenarios.items()
        },
    }
    by_direction={key:{dr:metrics([r for r in rows if r["direction"]==dr]) for dr in ("LONG","SHORT")}
                  for key,rows in all_scenarios.items()}
    base_key="equal_25_each|base_5bps_fee_2bps_slippage_each_side"
    ranked_symbols=[]
    for sym in symbols:
        sr=[r for r in all_scenarios.get(base_key,[]) if r["symbol"]==sym]
        m=metrics(sr)
        if m["trades"]>=20:
            ranked_symbols.append({"symbol":sym,**m})
    ranked_symbols.sort(key=lambda x:x["expectancy_r"] if x["expectancy_r"] is not None else -999,reverse=True)
    for sym in symbols:
        per_symbol[sym]={}
        for key,rows in all_scenarios.items():
            sr=[r for r in rows if r["symbol"]==sym]
            per_symbol[sym][key]=metrics(sr)
    exit_diagnostics = build_exit_diagnostics(all_scenarios[base_key], ranked_symbols)
    report={
        "mode":"historical_net_pnl_scenario_replay_no_telegram_no_orders",
        "timeframe":"15m","start_utc":datetime.fromtimestamp(start/1000,timezone.utc).isoformat(),
        "end_utc":datetime.fromtimestamp(end/1000,timezone.utc).isoformat(),
        "symbols_requested":len(symbols),"symbols_successfully_scanned":len(symbols)-len(errors),
        "signals_replayed":sum(len(v) for v in all_scenarios.values())//(len(ALLOCATIONS)*len(COSTS)),
        "allocation_scenarios":ALLOCATIONS,
        "cost_scenarios_bps_per_side":{k:{"fee":v[0],"slippage":v[1]} for k,v in COSTS.items()},
        "assumptions":{
            "entry":"confirmed flip candle close, same as tracker",
            "partial_exits":"four tranches at TP1..TP4; compare equal, front-loaded, and back-loaded allocation",
            "reversal":"remaining size exits at opposite flip candle close",
            "stop":"same tracker rule; stop wins same-candle ambiguity; gap-aware open price",
            "costs":"illustrative fee/slippage stress only; replace with account's actual XT fee tier and fills",
            "open":"remaining position marked to last close; excluded from realized expectancy/PF",
            "risk":"R normalized by entry-to-initial-stop distance; no leverage or equity compounding",
            "universe":"current top-40 selection replayed backward; survivorship/selection bias",
        },
        "overall":summary,"chronological_train_oos":chronological_validation,"by_direction":by_direction,"base_case_symbol_ranking_min_20_trades":ranked_symbols,"per_symbol":per_symbol,"exit_diagnostics":exit_diagnostics,"errors":errors,
        "generated_at_utc":datetime.now(timezone.utc).isoformat(),
    }
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    diagnostic_out = Path("artifacts/boswaves_exit_diagnostics.json")
    diagnostic_out.parent.mkdir(parents=True, exist_ok=True)
    diagnostic_out.write_text(json.dumps({
        "start_utc": report["start_utc"], "end_utc": report["end_utc"],
        "symbols_requested": report["symbols_requested"],
        "symbols_successfully_scanned": report["symbols_successfully_scanned"],
        "signals_replayed": report["signals_replayed"],
        "oos_start_utc": chronological_validation["oos_start_utc"],
        "overall_base_case": summary[base_key],
        "oos_base_case": chronological_validation["scenarios"][base_key]["oos"],
        **exit_diagnostics,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"signals":report["signals_replayed"],"errors":errors,"base_case":summary[base_key],"exit_diagnostics":exit_diagnostics},ensure_ascii=False,indent=2))
    if errors: raise SystemExit(f"{len(errors)} symbol errors")

if __name__=="__main__": main()
