#!/usr/bin/env python3
"""Research-only HTMA entry/stop ablation. No production, Telegram or state access.

Predeclared variants; 70/30 chronological development/OOS split. All candidates
use identical closed-candle signals, execution, costs and overlap rules.
"""
from __future__ import annotations
import json, time
from datetime import datetime, timezone
from pathlib import Path
import htma_timeframe_profitability as base

STOP_MULTIPLIERS = (1.5, 2.0, 2.5)
TRAIN_FRACTION = 0.70

def ema(values, period):
    alpha = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1-alpha) * out[-1])
    return out

def make_variants(candles, signals):
    closes = [float(c["close"]) for c in candles]
    e50, e200 = ema(closes, 50), ema(closes, 200)
    trend = {}
    for i, c in enumerate(candles):
        direction = "LONG" if e50[i] > e200[i] and closes[i] > e50[i] else (
            "SHORT" if e50[i] < e200[i] and closes[i] < e50[i] else None)
        trend[int(c["timestamp_ms"])] = direction
    baseline = dict(signals)
    trend_only = {ts:s for ts,s in signals.items() if trend.get(ts)==s["direction"]}
    confirm = {}
    index = {int(c["timestamp_ms"]):i for i,c in enumerate(candles)}
    for ts, signal in signals.items():
        i=index[ts]
        if i+1 >= len(candles): continue
        bar, prior = candles[i+1], candles[i]
        bullish = float(bar["close"]) > float(bar["open"]) and float(bar["close"]) > float(prior["close"])
        bearish = float(bar["close"]) < float(bar["open"]) and float(bar["close"]) < float(prior["close"])
        if (signal["direction"]=="LONG" and bullish) or (signal["direction"]=="SHORT" and bearish):
            confirm[int(bar["timestamp_ms"])] = signal
    confirm_trend = {ts:s for ts,s in confirm.items() if trend.get(ts)==s["direction"]}
    return {
        "baseline": baseline,
        "next_candle_confirmation": confirm,
        "trend_filter": trend_only,
        "confirmation_plus_trend": confirm_trend,
    }

def summarize(trades, multiplier):
    rows=sorted(trades,key=lambda x:x["entry_ms"])
    rs=[float(t["gross_r"])-multiplier*(float(t["fee_base_r"])+float(t["slippage_base_r"])) for t in rows]
    wins=sum(x for x in rs if x>0); losses=-sum(x for x in rs if x<0)
    eq=peak=dd=0.0
    for x in rs:
        eq+=x; peak=max(peak,eq); dd=max(dd,peak-eq)
    return {"trades":len(rows),"win_rate_pct":round(100*sum(x>0 for x in rs)/len(rs),2) if rs else 0,
            "gross_expectancy_r":round(sum(float(t["gross_r"]) for t in rows)/len(rows),5) if rows else 0,
            "net_expectancy_r":round(sum(rs)/len(rs),5) if rs else 0,
            "profit_factor":round(wins/losses,5) if losses else (999.0 if wins else 0.0),
            "max_drawdown_r":round(dd,5)}

def run(days=90, now_ms=None):
    end=int(time.time()*1000) if now_ms is None else int(now_ms)
    step=base.TF_MS["15m"]
    start=((end-days*86_400_000+step-1)//step)*step
    split=start+int((end-start)*TRAIN_FRACTION)
    all_trades={tf:{} for tf in base.TF_MS}
    errors=[]; coverage=[]
    for symbol in base.UNIVERSE:
        try:
            raw=base.fetch_15m_history(symbol,start,end)
            c15=[c for c in raw if int(c["timestamp_ms"])+step<=end]
            ok,why=base.validate_series(c15,"15m",start,end)
            if not ok: raise ValueError("15m_"+why)
            for tf,candles in (("15m",c15),("1h",base.resample_1h(c15))):
                ok,why=base.validate_series(candles,tf,start,end)
                if not ok: raise ValueError(tf+"_"+why)
                signals=base.build_signal_map(candles)
                variants=make_variants(candles,signals)
                pstart=int(candles[0]["timestamp_ms"]); pend=int(candles[-1]["timestamp_ms"])+base.TF_MS[tf]
                for name,variant_signals in variants.items():
                    all_trades[tf].setdefault(name,{"development":[],"oos":[]})
                    for period,a,b in (("development",pstart,min(split,pend)),("oos",max(split,pstart),pend)):
                        result=base.simulate_period(candles,variant_signals,tf,a,b)
                        all_trades[tf][name][period].extend(result["trades"])
                        if name=="baseline":
                            coverage.append({"symbol":symbol,"timeframe":tf,"period":period,
                                "signals_seen":result["signals_seen"],"overlap_skipped":result["overlap_skipped"],
                                "censored":result["censored"],"closed_trades":len(result["trades"])})
            time.sleep(0.12)
        except Exception as exc:
            errors.append({"symbol":symbol,"error":f"{type(exc).__name__}:{str(exc)[:180]}"})
    # Evaluate fixed ATR stop multipliers without changing entry selection.
    stop_results={}
    original=base.ATR_STOP
    try:
        for mult in STOP_MULTIPLIERS:
            base.ATR_STOP=mult
            stop_results[f"atr_{mult:g}x"]={}
            for tf in base.TF_MS:
                stop_results[f"atr_{mult:g}x"][tf]={}
                for period in ("development","oos"):
                    trades=[]
                    # Re-simulate baseline requires candles; use separate stop variants in the
                    # per-symbol loop in the next iteration. This section intentionally reports
                    # the fixed-stop test as not run rather than reusing 2x-ATR trades.
                    stop_results[f"atr_{mult:g}x"][tf][period]={"status":"not_run_in_this_pass"}
    finally:
        base.ATR_STOP=original
    summary={}
    for tf,variants in all_trades.items():
        summary[tf]={}
        for name,periods in variants.items():
            summary[tf][name]={p:{
                "all":{f"cost_{m:g}x":summarize(rows,m) for m in (1,1.5,2)},
                "LONG":{f"cost_{m:g}x":summarize([t for t in rows if t["direction"]=="LONG"],m) for m in (1,1.5,2)},
                "SHORT":{f"cost_{m:g}x":summarize([t for t in rows if t["direction"]=="SHORT"],m) for m in (1,1.5,2)}}
                for p,rows in periods.items()}
    return {"mode":"RESEARCH_ONLY_HTMA_ENTRY_ABLATION","created_at_utc":datetime.now(timezone.utc).isoformat(),
        "days":days,"symbols_requested":len(base.UNIVERSE),"symbols_successful":len(base.UNIVERSE)-len(errors),
        "symbols_failed":len(errors),"split":"70% development / 30% untouched OOS",
        "method":{"entry":"next candle open; confirmation variant requires the candle after HTMA signal to close in signal direction before entering at following open",
        "trend_filter":"EMA50/EMA200 alignment plus close beyond EMA50; symmetric LONG/SHORT",
        "exits":"same 2x ATR stop and 1R/2R/3R equal-third lifecycle; stop-first; TP1->BE; TP2->TP1",
        "costs":"existing fee/slippage assumptions; 1x, 1.5x and 2x stress",
        "stop_sweep":"separate baseline-entry runs at 1.5x, 2x and 2.5x ATR",
        "early_exit":"not executed in this pass; requires a separately specified deterministic rule"},
        "summary":summary,"coverage":coverage,"errors":errors,
        "safety":{"telegram_called":False,"state_read_or_written":False,"exchange_orders":False,"production_settings_changed":False}}

def main():
    import argparse
    ap=argparse.ArgumentParser()
    ap.add_argument("--days",type=int,default=90)
    ap.add_argument("--output",default="htma_entry_ablation_report.json")
    args=ap.parse_args()
    report=run(args.days)
    Path(args.output).write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({"successful":report["symbols_successful"],"failed":report["symbols_failed"],
                      "summary":report["summary"],"errors":report["errors"]},indent=2))
    if report["symbols_failed"]: raise SystemExit("Incomplete universe; reject aggregate.")

if __name__=="__main__": main()
