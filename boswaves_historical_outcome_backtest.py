"""Evaluate reconstructed BOSWaves signals against subsequent closed 15m candles.

Uses the same lifecycle semantics as boswaves_signal_tracker.py:
- entry at the confirmed flip candle close;
- begin checking from the following candle;
- stop wins same-candle stop/target ambiguity;
- after TPn, move stop to entry (TP1) or TP(n-1), effective next candle;
- opposite confirmed flip closes the prior signal before evaluating that candle.
No Telegram calls, state writes, or orders.
"""
from __future__ import annotations
import argparse, json, time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from supertrend_extensions import select_top_performers, INTERVAL_MS, calculate
from boswaves_historical_delivery_backtest import fetch_candles_range, replay_symbol

def evaluate_symbol(symbol: str, candles: list[dict], events: list[dict]) -> list[dict]:
    ordered = sorted(events, key=lambda e: e["candle_open_ms"])
    out = []
    flips = calculate(candles)["flips"]
    flip_times = sorted(int(f["timestamp_ms"]) for f in flips)
    for event in ordered:
        opened = int(event["candle_open_ms"])
        next_flip = next((t for t in flip_times if t > opened), None)
        long = event["direction"] == "LONG"
        entry = float(event["signal_price"])
        initial_stop = float(event["stop"])
        stop = initial_stop
        targets = sorted(event["targets"], key=lambda x: int(x["index"]))
        hit_indices = []
        result = "open"
        exit_ts = None
        exit_price = None
        for candle in candles:
            ts = int(candle["timestamp_ms"])
            if ts <= opened:
                continue
            # Tracker closes an existing signal on an opposite flip before evaluating that candle.
            if next_flip is not None and ts >= next_flip:
                result = "reversal"
                exit_ts = next_flip
                break
            sl_hit = float(candle["low"]) <= stop if long else float(candle["high"]) >= stop
            if sl_hit:
                result = "SL_after_TP" if hit_indices else "SL_before_TP"
                op = float(candle["open"])
                exit_price = min(stop, op) if long else max(stop, op)
                exit_ts = ts
                break
            touched = [t for t in targets if int(t["index"]) not in hit_indices and
                       (float(candle["high"]) >= float(t["price"]) if long else float(candle["low"]) <= float(t["price"]))]
            for target in touched:
                idx = int(target["index"])
                hit_indices.append(idx)
                # stop_after_target from the live tracker; new stop applies next candle.
                candidate = entry if idx == 1 else next(float(t["price"]) for t in targets if int(t["index"]) == idx - 1)
                stop = max(stop, candidate) if long else min(stop, candidate)
            if len(hit_indices) == len(targets):
                result = "TP4"
                exit_ts = ts
                exit_price = float(targets[-1]["price"])
                break
        out.append({
            "symbol": symbol, "trade_id": event["trade_id"], "direction": event["direction"],
            "entry": entry, "initial_stop": initial_stop, "targets": targets,
            "tp_hits": hit_indices, "max_tp": max(hit_indices, default=0),
            "outcome": result, "exit_ts": exit_ts, "exit_price": exit_price,
            "bars_observed": sum(1 for c in candles if opened < int(c["timestamp_ms"]) < (exit_ts or 2**63-1)),
        })
    return out

def summarize(rows: list[dict], symbols: list[str], start_ms: int, end_ms: int) -> dict:
    counts = Counter(r["outcome"] for r in rows)
    tp_counts = {f"tp{i}_hit": sum(i in r["tp_hits"] for r in rows) for i in range(1,5)}
    by_symbol = {}
    for sym in symbols:
        rs = [r for r in rows if r["symbol"] == sym]
        c = Counter(r["outcome"] for r in rs)
        by_symbol[sym] = {
            "signals": len(rs), "tp1": sum(1 in r["tp_hits"] for r in rs),
            "tp2": sum(2 in r["tp_hits"] for r in rs), "tp3": sum(3 in r["tp_hits"] for r in rs),
            "tp4": sum(4 in r["tp_hits"] for r in rs),
            "sl_before_tp": c["SL_before_TP"], "partial_then_sl": c["SL_after_TP"],
            "reversal": c["reversal"], "still_open": c["open"],
        }
    total = len(rows)
    closed = total - counts["open"]
    return {
        "mode": "historical_outcome_replay_no_telegram_no_orders",
        "timeframe": "15m", "entry_model": "confirmed flip candle close (matches live lifecycle tracker)",
        "evaluation": "next closed candle onward; conservative stop-first intrabar ambiguity; staged stop after targets",
        "start_utc": datetime.fromtimestamp(start_ms/1000, timezone.utc).isoformat(),
        "end_utc": datetime.fromtimestamp(end_ms/1000, timezone.utc).isoformat(),
        "symbols": len(symbols), "signals": total, "closed_or_reversed": closed,
        "tp4_complete": counts["TP4"], "sl_before_tp": counts["SL_before_TP"],
        "partial_tp_then_sl": counts["SL_after_TP"], "reversal_exit": counts["reversal"],
        "still_open_or_insufficient_future": counts["open"],
        "target_touch_counts": tp_counts,
        "tp1_rate": round(tp_counts["tp1_hit"]/total,4) if total else None,
        "tp4_complete_rate": round(counts["TP4"]/total,4) if total else None,
        "per_symbol": by_symbol,
        "limitations": [
            "Entry is the flip candle close as used by the lifecycle tracker; actual Telegram arrival price is not reconstructed.",
            "OHLC cannot reveal intrabar ordering; if stop and target are both touched, stop is conservatively first.",
            "Current top-40 universe is replayed backward; historical membership/survivorship bias remains.",
            "No fees, funding, slippage, leverage, or position sizing are included; target-hit rates are not net profitability.",
            "Reversal closes the prior signal, matching tracker behavior; open results may lack a complete forward window."
        ],
        "events": rows,
    }

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--days",type=int,default=30); p.add_argument("--limit",type=int,default=40)
    p.add_argument("--output",default="artifacts/boswaves_historical_outcomes.json")
    a=p.parse_args()
    end=int(time.time()*1000); start=end-a.days*86400000
    symbols=[x["symbol"] for x in select_top_performers(limit=a.limit)]
    rows=[]; errors=[]
    for i,sym in enumerate(symbols,1):
        try:
            candles=fetch_candles_range(sym,"15m",start-110*INTERVAL_MS["15m"],end)
            signals=replay_symbol(sym,candles,"15m",start,end)
            evaluated=evaluate_symbol(sym,candles,signals)
            rows.extend(evaluated)
            print(f"[{i}/{len(symbols)}] {sym}: {len(signals)} signals evaluated")
        except Exception as exc:
            errors.append({"symbol":sym,"error":f"{type(exc).__name__}: {str(exc)[:200]}"})
            print(f"[{i}/{len(symbols)}] {sym}: ERROR {exc}")
    result=summarize(rows,symbols,start,end); result["errors"]=errors
    result["symbols_successfully_scanned"]=len(symbols)-len(errors)
    result["generated_at_utc"]=datetime.now(timezone.utc).isoformat()
    path=Path(a.output); path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k not in ("events","per_symbol")},ensure_ascii=False,indent=2))
    if errors: raise SystemExit(f"{len(errors)} symbol errors")

if __name__=="__main__": main()
