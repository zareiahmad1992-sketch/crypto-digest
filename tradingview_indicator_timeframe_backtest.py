#!/usr/bin/env python3
"""Isolated TradingView indicator comparison: Squeeze Momentum, SuperTrend, MACD.
Research-only. Uses closed XT 5m candles, aggregates complete 15m/1h bars,
and enters on the next bar open. No live strategy or Telegram path is touched.
"""
import argparse, json, os, time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
import strategy_experiments as se
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe

MS = 60_000
DAY = 86_400_000
INTERVALS = {5: 5*MS, 15: 15*MS, 60: 60*MS}

def resample(rows, minutes):
    width = minutes * MS
    needed = minutes // 5
    buckets = {}
    for r in rows:
        t = (r["time"] // width) * width
        buckets.setdefault(t, []).append(r)
    out=[]
    for t,g in sorted(buckets.items()):
        g.sort(key=lambda x:x["time"])
        if len(g)!=needed or [x["time"] for x in g] != [t+j*5*MS for j in range(needed)]:
            continue
        out.append({"time":t,"open":g[0]["open"],"high":max(x["high"] for x in g),
                    "low":min(x["low"] for x in g),"close":g[-1]["close"],
                    "volume":sum(x["volume"] for x in g)})
    return out

def fetch_5m(symbol, start_ms, end_ms):
    interval=5*MS; cursor=int(start_ms); found={}
    while cursor < end_ms:
        stop=min(end_ms,cursor+1500*interval)
        payload=fa.http_get_json(
            f"{fa.XT_API_BASE}/future/market/v1/public/q/kline",
            {"symbol":symbol,"interval":"5m","startTime":cursor,"endTime":stop,"limit":1500},
            retries=3,timeout=25)
        batch=bt.parse_klines(payload)
        for r in batch:
            if cursor <= r["time"] < stop: found[r["time"]]=r
        cursor=stop
        time.sleep(0.03)
    return [found[k] for k in sorted(found) if found[k]["time"]+interval<=end_ms]

def ema_series(values, period):
    out=[None]*len(values)
    if len(values)<period:return out
    v=sum(values[:period])/period; out[period-1]=v; a=2/(period+1)
    for i in range(period,len(values)):
        v=values[i]*a+v*(1-a);out[i]=v
    return out

def atr_series(rows, period=14):
    out=[None]*len(rows); tr=[None]*len(rows)
    for i in range(1,len(rows)):
        p=rows[i-1]["close"]; c=rows[i]
        tr[i]=max(c["high"]-c["low"],abs(c["high"]-p),abs(c["low"]-p))
    if len(rows)<=period:return out
    v=sum(x for x in tr[1:period+1])/period;out[period]=v
    for i in range(period+1,len(rows)):
        v=(v*(period-1)+tr[i])/period;out[i]=v
    return out

def squeeze_signals(rows):
    """LazyBear-style 20/20 squeeze, KC multiplier 1.5 as in original source,
    momentum = 20-bar regression endpoint of close - average(Donchian mid,SMA)."""
    n=len(rows); c=[x["close"] for x in rows]; a=atr_series(rows,20)
    squeeze=[False]*n; mom=[None]*n
    for i in range(19,n):
        w=rows[i-19:i+1]; mid=sum(c[i-19:i+1])/20
        sd=(sum((x-mid)**2 for x in c[i-19:i+1])/20)**0.5
        kc_mid=mid; av=a[i]
        if av is not None:
            squeeze[i]=(mid-1.5*sd > kc_mid-1.5*av and mid+1.5*sd < kc_mid+1.5*av)
        hh=max(x["high"] for x in w); ll=min(x["low"] for x in w)
        basis=(hh+ll)/2
        raw=c[i]-(basis+mid)/2
        # Build the same raw series for the regression window.
        vals=[]
        for j in range(i-19,i+1):
            ww=rows[j-19:j+1]
            if len(ww)<20: break
            sma=sum(x["close"] for x in ww)/20
            don=(max(x["high"] for x in ww)+min(x["low"] for x in ww))/2
            vals.append(rows[j]["close"]-(don+sma)/2)
        if len(vals)==20:
            xm=9.5; ym=sum(vals)/20
            slope=sum((k-xm)*(v-ym) for k,v in enumerate(vals))/sum((k-xm)**2 for k in range(20))
            mom[i]=ym+slope*9.5
    signals={}
    for i in range(1,n-1):
        if squeeze[i-1] and not squeeze[i] and mom[i] is not None and mom[i-1] is not None:
            if mom[i]>0 and mom[i]>mom[i-1]: signals[i]="LONG"
            elif mom[i]<0 and mom[i]<mom[i-1]: signals[i]="SHORT"
    return signals

def supertrend_signals(rows, period=10, multiplier=3.0):
    n=len(rows); a=atr_series(rows,period); upper=[None]*n; lower=[None]*n
    direction=[0]*n; signals={}
    for i in range(n):
        if a[i] is None: continue
        mid=(rows[i]["high"]+rows[i]["low"])/2
        bu=mid+multiplier*a[i]; bl=mid-multiplier*a[i]
        if i==0 or upper[i-1] is None:
            upper[i]=bu;lower[i]=bl;direction[i]=-1;continue
        pc=rows[i-1]["close"]
        upper[i]=bu if bu<upper[i-1] or pc>upper[i-1] else upper[i-1]
        lower[i]=bl if bl>lower[i-1] or pc<lower[i-1] else lower[i-1]
        prev=direction[i-1]
        if prev<0: direction[i]=1 if rows[i]["close"]>upper[i] else -1
        else: direction[i]=-1 if rows[i]["close"]<lower[i] else 1
        if direction[i]!=prev and i<n-1:
            signals[i]="LONG" if direction[i]>0 else "SHORT"
    return signals

def macd_signals(rows, fast=12, slow=26, signal=9):
    c=[x["close"] for x in rows]; ef=ema_series(c,fast); es=ema_series(c,slow)
    line=[None if ef[i] is None or es[i] is None else ef[i]-es[i] for i in range(len(c))]
    valid=[x for x in line if x is not None]; sv=ema_series(valid,signal)
    sig=[None]*len(c);k=0
    for i,x in enumerate(line):
        if x is not None: sig[i]=sv[k];k+=1
    out={}
    for i in range(1,len(c)-1):
        if line[i-1] is None or sig[i-1] is None or line[i] is None or sig[i] is None:continue
        if line[i-1]<=sig[i-1] and line[i]>sig[i]:out[i]="LONG"
        elif line[i-1]>=sig[i-1] and line[i]<sig[i]:out[i]="SHORT"
    return out

def trade_metrics(trades):
    return bt.metrics(trades)

def run(days=90, symbols_count=29, out="reports/tradingview_indicator_timeframes.json",
        csv_path="reports/tradingview_indicator_trades.csv"):
    fa.CAPITAL_USD=float(os.getenv("ACCOUNT_EQUITY_USD","200"))
    end=fa.now_ms(); start=end-days*DAY
    # Eight days of warm-up; all three indicators use only closed candles.
    data_start=start-8*DAY
    symbols=fa.get_liquid_symbols(symbols_count)
    if len(symbols)>symbols_count:symbols=symbols[:symbols_count]
    if "btc_usdt" not in symbols and symbols:
        symbols[-1]="btc_usdt"
    with ThreadPoolExecutor(max_workers=4) as ex:
        loaded=list(ex.map(lambda s:(s,fetch_5m(s,data_start,end)),symbols))
    data=dict(loaded)
    fee_map,fee_diag=load_fee_schedule(fa,data.keys())
    funding,funding_diag=fetch_funding_universe(fa,data.keys(),start,end)
    outputs={};all_trade_rows=[]
    builders={"SqueezeMomentum_LazyBear":squeeze_signals,
              "SuperTrend_10_3":supertrend_signals,
              "MACD_12_26_9":macd_signals}
    for minutes in (5,15,60):
        for name,builder in builders.items():
            trades=[];symbol_stats={};bars_by_symbol={}
            for sym,raw in data.items():
                rows=raw if minutes==5 else resample(raw,minutes)
                bars_by_symbol[sym]=rows
                if len(rows)<250:continue
                sigs=builder(rows)
                sym_trades=[]
                for i,side in sigs.items():
                    trigger_ms=rows[i]["time"]+minutes*MS
                    if trigger_ms<start or trigger_ms>=end or i+1>=len(rows):continue
                    history=rows[max(0,i-100):i+1]
                    av=se.atr(history,14)
                    if not av or av<=0:continue
                    candidate={"symbol":sym,"side":side,"trigger_ms":trigger_ms,
                               "entry_ms":rows[i+1]["time"],"entry":rows[i+1]["open"],
                               "atr_15m":av,"entry_type":name}
                    old_iv=bt.IV
                    bt.IV=INTERVALS[minutes]
                    try:
                        fd=funding_diag.get("per_symbol",{}).get(sym,{})
                        t=se.simulate_custom(candidate,rows,fee_for_symbol(sym,fee_map,fa.TAKER_FEE),
                            stop_atr_mult=1.5,tp1_r=1,tp2_r=2,tp3_r=3,tp1_fraction=0.5,
                            move_be=True,max_hold_hours=48,
                            funding_records=funding.get(sym,[]),
                            funding_coverage_complete=fd.get("coverage_complete",False))
                    finally: bt.IV=old_iv
                    if t:
                        t["indicator"]=name;t["timeframe_minutes"]=minutes
                        sym_trades.append(t)
                sym_trades=bt.non_overlapping(sym_trades)
                trades.extend(sym_trades)
                symbol_stats[sym]=trade_metrics([x for x in sym_trades if x["entry_ms"]>=start+int((end-start)*0.6)])
            trades=bt.non_overlapping(trades)
            split=start+int((end-start)*0.6)
            train=[t for t in trades if t["entry_ms"]<split]
            oos=[t for t in trades if t["entry_ms"]>=split]
            sensitivity=bt.cost_sensitivity(oos)
            outputs[f"{name}__{minutes}m"]={
                "indicator":name,"timeframe_minutes":minutes,"signals_traded":len(trades),
                "all":trade_metrics(trades),"train":trade_metrics(train),
                "oos":trade_metrics(oos),"oos_cost_sensitivity":sensitivity,
                "oos_symbol_breakdown":symbol_stats,
                "gate_1_5x_and_2x":all(sensitivity[k]["n"]>=30 and sensitivity[k]["expectancy_r"]>0 and sensitivity[k]["profit_factor"]>=1.20 for k in ("1.5x","2.0x"))
            }
            all_trade_rows.extend(trades)
    ranked=sorted(outputs.items(),key=lambda kv:(kv[1]["gate_1_5x_and_2x"],kv[1]["oos_cost_sensitivity"]["1.5x"]["expectancy_r"],kv[1]["oos"]["n"]),reverse=True)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M public futures",
      "requested_days":days,"symbols_requested":symbols_count,"symbols_downloaded":len(data),
      "symbols":list(data),"bar_counts_5m":{s:len(v) for s,v in data.items()},
      "timeframes_minutes":[5,15,60],"indicators":list(builders),"fee_schedule":fee_diag,
      "funding_history":funding_diag,"chronological_split":"60% train / 40% OOS",
      "signal_rules":{"SqueezeMomentum_LazyBear":"BB/KC squeeze release; 20-bar regression momentum confirms direction; original-source 1.5 KC multiplier behaviour.",
        "SuperTrend_10_3":"ATR(10), multiplier 3; enter on confirmed direction flip.",
        "MACD_12_26_9":"MACD line/signal line confirmed crossover."},
      "common_execution":"Closed-candle signal, next candle open entry; ATR(14)*1.5 stop; TP 1R/2R/3R with 50/25/25 scale-out; break-even after TP1; stop-first; 48h max hold; XT taker fees + slippage reserve + historical funding only when coverage is complete.",
      "cost_stress":"1.0x, 1.5x, 2.0x costs; identical exit model across indicators/timeframes.",
      "acceptance_gate":"At least 30 OOS trades, positive net expectancy and PF >= 1.20 at both 1.5x and 2.0x costs; later untouched holdout still required.",
      "ranked":[{"variant":k,**v} for k,v in ranked],"variants":outputs,
      "limitations":["Current liquid-symbol universe may introduce survivorship bias.",
        "TradingView community script implementations are approximated from documented formulas; the exact original published Pine source/version should be checked before any production port.",
        "A backtest is research evidence, not proof of future profitability. No strategy, production code, Telegram message, or live order is modified."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w") as f:json.dump(report,f,indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".",exist_ok=True)
    import csv
    fields=sorted({k for t in all_trade_rows for k in t})
    with open(csv_path,"w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(all_trade_rows)
    print(json.dumps({"symbols_downloaded":len(data),"ranked":[{"variant":k,"oos":v["oos"],"1.5x":v["oos_cost_sensitivity"]["1.5x"],"2.0x":v["oos_cost_sensitivity"]["2.0x"],"gate":v["gate_1_5x_and_2x"]} for k,v in ranked]},indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=90);p.add_argument("--symbols",type=int,default=29)
    p.add_argument("--out",default="reports/tradingview_indicator_timeframes.json");p.add_argument("--csv",default="reports/tradingview_indicator_trades.csv")
    a=p.parse_args();run(a.days,a.symbols,a.out,a.csv)
