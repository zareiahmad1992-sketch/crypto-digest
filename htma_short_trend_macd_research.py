#!/usr/bin/env python3
"""Research-only SHORT validation for HTMA + bearish trend + MACD.

No Telegram imports, credentials, state writes, or exchange order execution.
Uses closed XT 1h candles; max 1,500 candles/symbol per run (explicitly reported).
"""
from __future__ import annotations
import argparse, json, math
from datetime import datetime, timezone
from pathlib import Path

from htma_markittick import (CORE_SYMBOLS, closed_candles, calculate, INTERVAL_MS, KLINE, _get_json, parse_candles)

TIMEFRAME = "1h"
LIMIT = 1500
FEE_RATE = 0.0005
SLIPPAGE_RATE = 0.0003
EMA_FAST, EMA_SLOW = 50, 200
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
ATR_STOP = 2.0


def fetch_historical_candles(symbol, timeframe=TIMEFRAME, days=180, page_size=LIMIT,
                            fetch_json=_get_json, now_ms=None):
    """Fetch a full date range in non-overlapping XT pages (API max 1,500/page)."""
    if timeframe not in INTERVAL_MS:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if int(days) < 1 or int(days) > 365:
        raise ValueError("days must be between 1 and 365")
    page_size = max(1, min(int(page_size), 1500))
    step = INTERVAL_MS[timeframe]
    end_ms = int(__import__("time").time() * 1000) if now_ms is None else int(now_ms)
    start_ms = end_ms - int(days) * 24 * 60 * 60 * 1000
    # XT rounds startTime to candle boundaries; align it explicitly to avoid
    # duplicate/omitted candles at page edges.
    cursor = ((start_ms + step - 1) // step) * step
    by_timestamp = {}
    while cursor <= end_ms:
        payload = fetch_json(KLINE, {"symbol": symbol, "interval": timeframe,
                                     "startTime": cursor, "endTime": end_ms,
                                     "limit": page_size})
        page = [c for c in parse_candles(payload, symbol)
                if cursor <= int(c["timestamp_ms"]) <= end_ms]
        if not page:
            break
        page.sort(key=lambda c: int(c["timestamp_ms"]))
        for candle in page:
            by_timestamp[int(candle["timestamp_ms"])] = candle
        last_timestamp = int(page[-1]["timestamp_ms"])
        if last_timestamp < cursor:
            raise RuntimeError("XT pagination did not advance beyond requested startTime")
        if len(page) < page_size or last_timestamp >= end_ms:
            break
        next_cursor = last_timestamp + step
        if next_cursor <= cursor:
            raise RuntimeError("XT pagination cursor failed to advance")
        cursor = next_cursor
    return [by_timestamp[t] for t in sorted(by_timestamp)]


def ema(values, period):
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1.0 - alpha) * out[-1])
    return out


def indicators(candles):
    closes = [float(c["close"]) for c in candles]
    ef, es = ema(closes, MACD_FAST), ema(closes, MACD_SLOW)
    macd = [a - b for a, b in zip(ef, es)]
    sig = ema(macd, MACD_SIGNAL)
    trend_fast, trend_slow = ema(closes, EMA_FAST), ema(closes, EMA_SLOW)
    return {
        "trend_bear": [trend_fast[i] < trend_slow[i] and closes[i] < trend_fast[i]
                       for i in range(len(closes))],
        "macd_bear": [macd[i] < sig[i] and macd[i] < 0 for i in range(len(closes))],
    }


def _cost_r(entry, exit_price, risk_distance, cost_multiplier=1.0):
    # Round-trip fee + slippage estimate on entry and exit notional.
    pct = (FEE_RATE + SLIPPAGE_RATE) * cost_multiplier
    return pct * (entry + exit_price) / max(risk_distance, 1e-12)


def simulate(candles, signals, start=0, end=None, cost_multiplier=1.0):
    """One position at a time; conservative stop-first handling on same candle."""
    end = len(candles) if end is None else min(end, len(candles))
    trades, i = [], max(1, start)
    while i < end - 1:
        signal = signals[i]
        if not signal:
            i += 1
            continue
        entry = float(candles[i]["close"])
        atr = float(signal["atr"])
        risk = atr * ATR_STOP
        if not math.isfinite(risk) or risk <= 0:
            i += 1
            continue
        stop = entry + risk
        targets = [entry-risk, entry-2*risk, entry-3*risk]
        remaining, realized, outcome = 1.0, 0.0, "open"
        hit = set()
        exit_i = i
        for j in range(i+1, end):
            c = candles[j]
            # For SHORT, a stop touched on a candle that also touches target is
            # conservatively assumed first.
            if float(c["high"]) >= stop:
                fill = max(float(c["open"]), stop)
                realized += remaining * ((entry-fill)/risk)
                remaining, outcome, exit_i = 0.0, "SL", j
                break
            for k, target in enumerate(targets):
                fraction = 1.0/3.0
                key = f"t{k+1}"
                if remaining > 1e-9 and float(c["low"]) <= target and key not in hit:
                    realized += fraction * ((entry-target)/risk)
                    remaining -= fraction
                    hit.add(key)
                    exit_i = j
            if remaining <= 1e-9:
                outcome = "TP3"
                break
        if remaining > 1e-9:
            # Close residual at final available candle close, do not mark it as a win by default.
            fill = float(candles[end-1]["close"])
            realized += remaining * ((entry-fill)/risk)
            outcome = "TIME"
            exit_i = end-1
        exit_price = float(candles[exit_i]["close"])
        gross = realized
        # Partial exits incur costs per exited fraction; approximate using weighted average.
        realized -= _cost_r(entry, exit_price, risk, cost_multiplier)
        trades.append({"entry_i": i, "exit_i": exit_i, "gross_r": gross,
                       "net_r": realized, "outcome": outcome})
        i = max(i+1, exit_i+1)
    return trades


def summarize(trades):
    rs = [float(t["net_r"]) for t in trades]
    wins = sum(x > 0 for x in rs)
    gross_profit = sum(x for x in rs if x > 0)
    gross_loss = -sum(x for x in rs if x < 0)
    equity, peak, max_dd = 0.0, 0.0, 0.0
    for x in rs:
        equity += x
        peak = max(peak, equity)
        max_dd = max(max_dd, peak-equity)
    return {"trades":len(rs), "win_rate":wins/len(rs) if rs else 0.0,
            "net_r":sum(rs), "expectancy_r":sum(rs)/len(rs) if rs else 0.0,
            "profit_factor":gross_profit/gross_loss if gross_loss else (999.0 if gross_profit else 0.0),
            "max_drawdown_r":max_dd}


def build_signal_arrays(candles):
    htma = calculate(candles)
    by_i = {int(s["timestamp_ms"]):s for s in htma["signals"] if s["direction"] == "SHORT"}
    filt = indicators(candles)
    baseline, candidate = [None]*len(candles), [None]*len(candles)
    for i,c in enumerate(candles):
        s = by_i.get(int(c["timestamp_ms"]))
        if s:
            baseline[i] = s
            if filt["trend_bear"][i] and filt["macd_bear"][i]:
                candidate[i] = s
    return baseline, candidate


def evaluate_symbol(symbol, candles):
    baseline, candidate = build_signal_arrays(candles)
    n=len(candles)
    # Chronological holdout: first 70% development, last 30% untouched OOS.
    split=max(1,int(n*0.70))
    result={"symbol":symbol,"candles":n,"oos_start_index":split}
    for label,signals in (("baseline_short",baseline),("trend_macd_short",candidate)):
        result[label]={}
        for mult in (1.0,1.5,2.0):
            result[label][f"cost_{mult:g}x"]={
                "development":summarize(simulate(candles,signals,0,split,mult)),
                "oos":summarize(simulate(candles,signals,split,n,mult)),
            }
        folds=[]
        for fold in range(4):
            a=split + (n-split)*fold//4
            b=split + (n-split)*(fold+1)//4
            if b-a < 5:
                continue
            folds.append(summarize(simulate(candles,signals,a,b,1.0)))
        result[label]["walk_forward_folds"]=folds
    return result


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--symbols",default=",".join(CORE_SYMBOLS))
    ap.add_argument("--days",type=int,default=180,help="Historical range in days (1-365)")
    ap.add_argument("--limit",type=int,default=LIMIT,help="XT API page size (maximum 1500)")
    ap.add_argument("--output",default="artifacts/htma_short_trend_macd_report.json")
    args=ap.parse_args()
    rows=[]
    for symbol in [x.strip().lower() for x in args.symbols.split(",") if x.strip()]:
        try:
            raw=fetch_historical_candles(symbol,TIMEFRAME,args.days,args.limit)
            candles=closed_candles(raw,TIMEFRAME)
            if len(candles)<350:
                rows.append({"symbol":symbol,"error":f"insufficient_closed_candles:{len(candles)}"})
                continue
            rows.append(evaluate_symbol(symbol,candles))
        except Exception as exc:
            rows.append({"symbol":symbol,"error":f"{type(exc).__name__}:{str(exc)[:180]}"})
    payload={"created_at":datetime.now(timezone.utc).isoformat(),"mode":"research_only",
             "timeframe":TIMEFRAME,"history_days":args.days,"page_size":min(args.limit,1500),
             "expected_candles_per_symbol":args.days*24,
             "universe":len(rows),"settings":{"trend":"EMA50<EMA200 and close<EMA50",
             "macd":"MACD(12,26,9)<signal and MACD<0","htma":"confirmed SHORT cross",
             "stop":"2x ATR(14)","targets":"1R/2R/3R equal thirds; conservative stop-first",
             "fees":FEE_RATE,"slippage":SLIPPAGE_RATE,
             "warning":"This is a reproducible proxy hypothesis; do not assume it exactly reproduces prior Trend+MACD research without matching its original parameter manifest."},
             "results":rows}
    path=Path(args.output); path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(payload,indent=2),encoding="utf-8")
    print(json.dumps({"output":str(path),"symbols":len(rows),
        "successful":sum("error" not in x for x in rows),
        "errors":sum("error" in x for x in rows)},indent=2))

if __name__=="__main__":
    main()
