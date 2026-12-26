#!/usr/bin/env python3
"""Read-only BOSWaves filter ablation: breakout, S/R room, range and trend structure.

The BOSWaves Supertrend Extensions core is imported unchanged. Signals are confirmed
15m flips; entries are next-bar opens; exits use the existing flip stop and TP1.
No Telegram delivery, exchange orders, or production state is touched.
"""
from __future__ import annotations
import itertools, json, math, os, time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import supertrend_extensions as bos

DAYS = int(os.getenv("BOSWAVES_RESEARCH_DAYS", "90"))
LIMIT = int(os.getenv("BOSWAVES_RESEARCH_SYMBOLS", "40"))
INTERVAL = "15m"
STEP = bos.INTERVAL_MS[INTERVAL]
HORIZON = 96
FEE_SIDE = 0.0006
SLIP_SIDE = 0.0003
FILTERS = ("breakout", "sr_room", "range", "trend_structure")


def fetch_history(symbol: str, start_ms: int, end_ms: int) -> list[dict]:
    found = {}
    # Align boundaries to XT candle opens. XT can omit an end-boundary candle
    # when adjacent windows merely touch, so overlap one candle and deduplicate.
    cursor = (start_ms // STEP) * STEP
    end_aligned = (end_ms // STEP) * STEP
    while cursor < end_aligned:
        stop = min(end_aligned, cursor + 1499 * STEP)
        payload = bos._get_json(bos.KLINE, {
            "symbol": symbol, "interval": INTERVAL,
            "startTime": cursor, "endTime": stop, "limit": 1500,
        })
        for row in bos._rows(payload):
            try:
                ts = bos._timestamp_ms(row["t"])
                c = {"timestamp_ms": ts, "open": float(row["o"]), "high": float(row["h"]),
                     "low": float(row["l"]), "close": float(row["c"]),
                     "volume": float(row.get("a") or 0)}
                vals = [c[k] for k in ("open","high","low","close","volume")]
                if (cursor <= ts <= stop and ts % STEP == 0 and
                    all(math.isfinite(x) for x in vals) and c["low"] > 0 and
                    c["high"] >= max(c["open"],c["close"]) and
                    c["low"] <= min(c["open"],c["close"])):
                    found[ts] = c
            except (KeyError, TypeError, ValueError):
                continue
        if stop >= end_aligned: break
        cursor = stop - STEP
    return [found[k] for k in sorted(found) if found[k]["timestamp_ms"] + STEP <= end_aligned]


def adx_series(rows: list[dict], period: int = 14) -> list[float | None]:
    n=len(rows); out=[None]*n
    if n < period*2+1: return out
    trs=[]; plus=[]; minus=[]
    for i in range(1,n):
        cur,prev=rows[i],rows[i-1]
        up=cur["high"]-prev["high"]; down=prev["low"]-cur["low"]
        trs.append(max(cur["high"]-cur["low"],abs(cur["high"]-prev["close"]),abs(cur["low"]-prev["close"])))
        plus.append(up if up>down and up>0 else 0.0)
        minus.append(down if down>up and down>0 else 0.0)
    def wilder(values):
        v=sum(values[:period])/period; result=[None]*(period-1)+[v]
        for x in values[period:]:
            v=(v*(period-1)+x)/period; result.append(v)
        return result
    atr=wilder(trs); p=wilder(plus); m=wilder(minus); dx=[]
    for i in range(len(trs)):
        if atr[i] is None or atr[i] <= 0: dx.append(None); continue
        pdi=100*p[i]/atr[i]; mdi=100*m[i]/atr[i]
        dx.append(100*abs(pdi-mdi)/(pdi+mdi) if pdi+mdi else 0.0)
    seed=[dx[j] for j in range(period-1,2*period-1) if dx[j] is not None]
    if len(seed)<period: return out
    adx=sum(seed)/period
    out[2*period-1]=adx
    for j in range(2*period-1,len(dx)):
        if dx[j] is None: continue
        adx=(adx*(period-1)+dx[j])/period
        out[j+1]=adx
    return out


def confirmed_pivots(rows: list[dict], i: int, lookback: int = 180):
    # A 3-left/3-right pivot is usable only after all three right bars closed.
    highs=[]; lows=[]
    end=i-3
    start=max(3, end-lookback)
    for j in range(start,end+1):
        w=rows[j-3:j+4]
        if len(w)!=7: continue
        hs=[x["high"] for x in w]; ls=[x["low"] for x in w]
        if rows[j]["high"]==max(hs) and hs.count(rows[j]["high"])==1: highs.append((j,rows[j]["high"]))
        if rows[j]["low"]==min(ls) and ls.count(rows[j]["low"])==1: lows.append((j,rows[j]["low"]))
    return highs,lows


def features_at(rows, i, side, atr, adx):
    c=rows[i]; direction=side
    prior=rows[max(0,i-20):i]
    breakout=False
    if len(prior)>=20:
        breakout=(c["close"]>max(x["high"] for x in prior)) if direction==1 else (c["close"]<min(x["low"] for x in prior))
    highs,lows=confirmed_pivots(rows,i)
    # Trend structure: last two confirmed swing highs AND lows move in signal direction.
    trend=False
    if len(highs)>=2 and len(lows)>=2:
        trend=(highs[-1][1]>highs[-2][1] and lows[-1][1]>lows[-2][1]) if direction==1 else (highs[-1][1]<highs[-2][1] and lows[-1][1]<lows[-2][1])
    # Room to the nearest opposing confirmed pivot must be at least 1R.
    sr_room=True
    # Stop is attached by caller; approximate R from ATR when computing feature gate.
    if direction==1:
        obstacles=[p for _,p in highs if p>c["close"]]
        nearest=min(obstacles) if obstacles else None
    else:
        obstacles=[p for _,p in lows if p<c["close"]]
        nearest=max(obstacles) if obstacles else None
    return {"breakout":breakout, "range":(adx is not None and adx>=18.0),
            "trend_structure":trend, "nearest_obstacle":nearest, "atr":atr}


def lifecycle_stop_after_target(side, entry, current_stop, target_prices, target_index):
    """Stop activated from the candle after a target milestone, matching live tracker."""
    candidate=float(entry) if int(target_index)==1 else float(target_prices[int(target_index)-2])
    return max(float(current_stop),candidate) if side==1 else min(float(current_stop),candidate)


def make_trades(symbol, rows):
    """Approximate the live lifecycle on 15m OHLC.

    Entry is the confirmed flip candle close (same as the live tracker), not the
    next candle open. TP1..TP4 are milestones; after TP1 the stop moves to entry
    on the next candle, after TP2 to TP1, etc. The live tracker monitors 5m bars;
    this 15m replay is explicitly a conservative-resolution proxy, not an exact
    reproduction of 5m intrabar ordering.
    """
    if len(rows)<500: return [], {"symbol":symbol,"status":"insufficient_history","candles":len(rows)}
    calc=bos.calculate(rows)
    by_ts={x["timestamp_ms"]:i for i,x in enumerate(rows)}
    atrs=bos._wilder_atr(rows,14); adxs=adx_series(rows)
    flips=calc["flips"]
    flip_indices=[(by_ts[x["timestamp_ms"]],x) for x in flips if x["timestamp_ms"] in by_ts]
    trades=[]
    for n,(i,flip) in enumerate(flip_indices):
        side=1 if flip["direction"]=="bullish" else -1
        entry=float(flip["flip_price"])
        initial_stop=flip.get("stop_line")
        targets=flip.get("targets") or []
        if initial_stop is None or len(targets)<4: continue
        initial_stop=float(initial_stop)
        risk=(entry-initial_stop)*side
        target_prices=[float(t["price"]) for t in targets[:4]]
        if risk<=0 or any((p-entry)*side<=0 for p in target_prices): continue
        f=features_at(rows,i,side,atrs[i],adxs[i])
        obstacle=f.pop("nearest_obstacle")
        f["sr_room"]=(obstacle is None or ((obstacle-entry)*side/risk)>=1.0)
        f.pop("atr",None)
        next_flip_i=flip_indices[n+1][0] if n+1<len(flip_indices) else len(rows)
        end_i=min(next_flip_i,len(rows)-1)
        active_stop=initial_stop
        hit_targets=set()
        outcome="open"
        exit_price=float(rows[end_i]["close"])
        exit_index=end_i
        # The reversal candle closes the old lifecycle at its close, before its
        # range is evaluated for old-trade TP/SL touches (matching tracker order).
        monitor_end=end_i if next_flip_i<len(rows) else len(rows)
        for j in range(i+1,monitor_end):
            bar=rows[j]
            stop_hit=(bar["low"]<=active_stop) if side==1 else (bar["high"]>=active_stop)
            if stop_hit:
                exit_price=float(active_stop); outcome="SL" if not hit_targets else "SL_after_TP"
                exit_index=j; break
            touched=[k for k,p in enumerate(target_prices,1) if k not in hit_targets and
                     ((bar["high"]>=p) if side==1 else (bar["low"]<=p))]
            for k in touched:
                hit_targets.add(k)
                # stop update takes effect on the NEXT candle, as in the live tracker.
                active_stop=lifecycle_stop_after_target(side,entry,active_stop,target_prices,k)
                if k==4:
                    exit_price=target_prices[3]; outcome="TP4"; exit_index=j; break
            if outcome=="TP4": break
        else:
            if next_flip_i<len(rows):
                exit_price=float(rows[next_flip_i]["close"])
                outcome="reversal"; exit_index=next_flip_i
            else:
                outcome="open"
                exit_price=float(rows[-1]["close"])
                exit_index=len(rows)-1
        gross=(exit_price-entry)*side/risk
        cost_base=(entry+exit_price)*(FEE_SIDE+SLIP_SIDE)/risk
        trades.append({"symbol":symbol,"timestamp_ms":flip["timestamp_ms"],"side":flip["direction"],
                       "entry":entry,"exit":exit_price,"risk":risk,"gross_r":gross,
                       "cost_r":cost_base,"outcome":outcome,"closed":outcome!="open",
                       "exit_index":exit_index,"tp_hits":sorted(hit_targets),**f})
    return trades, {"symbol":symbol,"status":"ok","candles":len(rows),"flips":len(calc["flips"]),
                    "trades":len(trades),"closed_trades":sum(t["closed"] for t in trades),
                    "open_at_end":sum(not t["closed"] for t in trades)}


def metrics(items, cost_mult=1.0):
    if not items: return {"n":0,"expectancy_r":None,"pf":None,"win_rate_pct":None,"net_r":0}
    vals=[x["gross_r"]-x["cost_r"]*cost_mult for x in items]
    wins=sum(v for v in vals if v>0); losses=-sum(v for v in vals if v<0)
    return {"n":len(vals),"expectancy_r":round(sum(vals)/len(vals),4),
            "net_r":round(sum(vals),3),"pf":round(wins/losses,3) if losses else None,
            "win_rate_pct":round(100*sum(v>0 for v in vals)/len(vals),2)}


def summarize(trades, split_ms):
    variants={"BASELINE":()}
    for r in range(1,len(FILTERS)+1):
        for combo in itertools.combinations(FILTERS,r):
            variants["+".join(combo)]=combo
    output={}
    for name,gates in variants.items():
        selected=[t for t in trades if t.get("closed",True) and all(t[k] for k in gates)]
        train=[t for t in selected if t["timestamp_ms"]<split_ms]
        test=[t for t in selected if t["timestamp_ms"]>=split_ms]
        output[name]={"train":{str(m):metrics(train,m) for m in (1,1.5,2)},
                      "oos":{str(m):metrics(test,m) for m in (1,1.5,2)}}
    return output


def main():
    end=int(datetime.now(timezone.utc).timestamp()*1000)
    start=end-DAYS*86400000; split=start+int((end-start)*0.70)
    universe=bos.select_top_performers(limit=LIMIT,min_turnover_usdt=250000)
    all_trades=[]; coverage=[]
    for n,item in enumerate(universe,1):
        symbol=item["symbol"]
        try:
            rows=fetch_history(symbol,start,end)
            # Drop symbols with gaps rather than allowing indicators/trades to bridge missing data.
            gaps=sum(1 for a,b in zip(rows,rows[1:]) if b["timestamp_ms"]-a["timestamp_ms"]!=STEP)
            if gaps:
                coverage.append({"symbol":symbol,"status":"excluded_data_gaps","candles":len(rows),"gaps":gaps})
                continue
            trades,meta=make_trades(symbol,rows); coverage.append(meta); all_trades.extend(trades)
            print(f"[{n}/{len(universe)}] {symbol}: {len(rows)} candles, {len(trades)} trades")
        except Exception as exc:
            coverage.append({"symbol":symbol,"status":"fetch_or_calc_error","error":str(exc)[:240]})
            print(f"[ERROR] {symbol}: {exc}")
    results=summarize(all_trades,split)
    # Training-only candidate selection: OOS is never used to choose the winning filter.
    eligible=[]
    for name,data in results.items():
        if name=="BASELINE": continue
        m=data["train"]["1.5"]
        if m["n"]>=30 and m["expectancy_r"] is not None and m["expectancy_r"]>0 and m["pf"] is not None and m["pf"]>=1.10:
            eligible.append((m["expectancy_r"],name))
    chosen=max(eligible)[1] if eligible else None
    report={"method":"BOSWaves core unchanged; entry at confirmed flip close; TP1-TP4 lifecycle with next-candle stop advancement; 15m OHLC proxy for live 5m monitor; stop-first ambiguity; reversal close; open trades excluded from closed-trade metrics",
            "data":{"days_requested":DAYS,"start_ms":start,"end_ms":end,"train_end_ms":split,
                    "symbols_selected":len(universe),"symbols_with_trades":len({x["symbol"] for x in all_trades}),
                    "total_trades":len(all_trades),"closed_trades":sum(t.get("closed",True) for t in all_trades),\n                    "open_at_end":sum(not t.get("closed",True) for t in all_trades),\n                    "fee_per_side":FEE_SIDE,"slippage_per_side":SLIP_SIDE},
            "filters":{"breakout":"close beyond prior 20-bar high/low","sr_room":"nearest confirmed opposing 3x3 pivot at least 1R away",
                       "range":"ADX(14) >= 18","trend_structure":"two latest confirmed swing highs and lows advance in signal direction"},
            "training_selected_candidate":chosen,"coverage":coverage,"variants":results,
            "decision_rule":"No production promotion from this run alone; candidate must retain OOS PF>1 at 2x costs, OOS n>=30, positive OOS expectancy, and pass a fresh forward/paper validation."}
    Path("artifacts").mkdir(exist_ok=True)
    Path("artifacts/boswaves_filter_ablation.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps({"symbols":len(universe),"trades":len(all_trades),"selected_on_train":chosen,
                      "baseline_oos_1x":results["BASELINE"]["oos"]["1"],
                      "baseline_oos_1_5x":results["BASELINE"]["oos"]["1.5"],
                      "baseline_oos_2x":results["BASELINE"]["oos"]["2"],
                      "candidate_oos":results.get(chosen,{}).get("oos") if chosen else None,
                      "coverage_errors":sum(x["status"]!="ok" for x in coverage)},indent=2))
    if not all_trades: raise SystemExit("No valid trades; inspect coverage before interpreting filters.")

if __name__=="__main__": main()
