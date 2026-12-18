#!/usr/bin/env python3
"""Isolated 1h combination study. No production or Telegram integration."""
import argparse, csv, json, os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import futures_alerts as fa
import backtest_xt as bt
import strategy_experiments as se
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
from tradingview_indicator_timeframe_backtest import (
    fetch_5m, resample, squeeze_signals, supertrend_signals,
    ema_series, atr_series, MS, DAY
)

def supertrend_direction(rows, period=10, multiplier=3.0):
    atr=atr_series(rows,period); upper=[None]*len(rows); lower=[None]*len(rows); d=[0]*len(rows)
    for i,r in enumerate(rows):
        if atr[i] is None: continue
        mid=(r["high"]+r["low"])/2; bu=mid+multiplier*atr[i]; bl=mid-multiplier*atr[i]
        if i==0 or upper[i-1] is None:
            upper[i]=bu; lower[i]=bl; d[i]=-1; continue
        pc=rows[i-1]["close"]
        upper[i]=bu if bu<upper[i-1] or pc>upper[i-1] else upper[i-1]
        lower[i]=bl if bl>lower[i-1] or pc<lower[i-1] else lower[i-1]
        d[i]=(1 if r["close"]>upper[i] else -1) if d[i-1]<0 else (-1 if r["close"]<lower[i] else 1)
    return d

def macd_momentum_direction(rows):
    c=[r["close"] for r in rows]; fast=ema_series(c,12); slow=ema_series(c,26)
    line=[None if fast[i] is None or slow[i] is None else fast[i]-slow[i] for i in range(len(c))]
    vals=[x for x in line if x is not None]; sigv=ema_series(vals,9); sig=[None]*len(c); k=0
    for i,x in enumerate(line):
        if x is not None: sig[i]=sigv[k]; k+=1
    out=[0]*len(c)
    for i in range(1,len(c)):
        if line[i] is None or sig[i] is None or line[i-1] is None or sig[i-1] is None: continue
        hist=line[i]-sig[i]; prev=line[i-1]-sig[i-1]
        if hist>0 and hist>prev: out[i]=1
        elif hist<0 and hist<prev: out[i]=-1
    return out

def metrics(trades):
    return bt.metrics(trades)

def run(days=90, symbols_count=29):
    fa.CAPITAL_USD=float(os.getenv("ACCOUNT_EQUITY_USD","200"))
    end=fa.now_ms(); start=end-days*DAY; data_start=start-8*DAY
    symbols=fa.get_liquid_symbols(symbols_count)
    symbols=symbols[:symbols_count]
    if "btc_usdt" not in symbols and symbols: symbols[-1]="btc_usdt"
    with ThreadPoolExecutor(max_workers=4) as ex:
        loaded=list(ex.map(lambda s:(s,fetch_5m(s,data_start,end)),symbols))
    data=dict(loaded)
    fees,fee_diag=load_fee_schedule(fa,data.keys())
    funding,funding_diag=fetch_funding_universe(fa,data.keys(),start,end)
    names={
      "SQZ+ST":"Squeeze release direction + SuperTrend 10,3 state agrees",
      "SQZ+MACD":"Squeeze release direction + MACD histogram sign and slope agree",
      "SQZ+ST+MACD":"Squeeze release direction + both SuperTrend and MACD agree"
    }
    all_results={}; all_rows=[]; split=start+int((end-start)*0.6)
    for name,desc in names.items():
        trades=[]
        for sym,raw in data.items():
            rows=resample(raw,60)
            if len(rows)<250: continue
            sq=squeeze_signals(rows); st=supertrend_direction(rows); md=macd_momentum_direction(rows)
            sym_trades=[]
            for i,side in sq.items():
                sign=1 if side=="LONG" else -1
                if name in ("SQZ+ST","SQZ+ST+MACD") and st[i]!=sign: continue
                if name in ("SQZ+MACD","SQZ+ST+MACD") and md[i]!=sign: continue
                trigger=rows[i]["time"]+60*MS
                if trigger<start or trigger>=end or i+1>=len(rows): continue
                atr=se.atr(rows[max(0,i-100):i+1],14)
                if not atr or atr<=0: continue
                candidate={"symbol":sym,"side":side,"trigger_ms":trigger,
                           "entry_ms":rows[i+1]["time"],"entry":rows[i+1]["open"],
                           "atr_15m":atr,"entry_type":name}
                fd=funding_diag.get("per_symbol",{}).get(sym,{})
                t=se.simulate_custom(candidate,rows,fee_for_symbol(sym,fees,fa.TAKER_FEE),
                    stop_atr_mult=1.5,tp1_r=1,tp2_r=2,tp3_r=3,tp1_fraction=0.5,
                    move_be=True,max_hold_hours=48,funding_records=funding.get(sym,[]),
                    funding_coverage_complete=fd.get("coverage_complete",False))
                if t:
                    t["indicator"]=name; t["timeframe_minutes"]=60; sym_trades.append(t)
            trades.extend(bt.non_overlapping(sym_trades))
        trades=bt.non_overlapping(trades)
        train=[t for t in trades if t["entry_ms"]<split]
        oos=[t for t in trades if t["entry_ms"]>=split]
        stress=bt.cost_sensitivity(oos)
        gate=all(stress[k]["n"]>=30 and stress[k]["expectancy_r"]>0 and stress[k]["profit_factor"]>=1.20 for k in ("1.5x","2.0x"))
        all_results[name]={"description":desc,"total":metrics(trades),"train":metrics(train),
            "oos":metrics(oos),"oos_cost_sensitivity":stress,"acceptance_gate":gate}
        all_rows.extend(trades)
    ranked=sorted(all_results.items(),key=lambda kv:(kv[1]["acceptance_gate"],kv[1]["oos_cost_sensitivity"]["1.5x"]["expectancy_r"]),reverse=True)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"symbols_requested":symbols_count,
      "symbols_downloaded":len(data),"symbols":list(data),"bar_counts_5m":{s:len(v) for s,v in data.items()},
      "timeframe_minutes":60,"requested_days":days,"chronological_split":"60% train / 40% OOS",
      "common_execution":"Closed 1h signal; next 1h open entry; ATR(14)*1.5 stop; TP1/2/3 at 1R/2R/3R with 50/25/25 scale-out; BE after TP1; stop-first; 48h max hold; XT taker fees, slippage reserve, funding when coverage complete.",
      "combination_definitions":names,"fee_schedule":fee_diag,"funding_history":funding_diag,
      "acceptance_gate":"At least 30 OOS trades, positive net expectancy and PF >=1.20 at both 1.5x and 2.0x costs. Holdout still required.",
      "ranked":[{"variant":k,**v} for k,v in ranked],"variants":all_results,
      "limitations":["Squeeze Momentum implementation follows the previous study approximation, not exact Pine source verification.",
      "Universe survivorship bias and no portfolio concurrency/capital allocation cap.",
      "No production strategy, Telegram, or live trading changes."]}
    os.makedirs("reports",exist_ok=True)
    with open("reports/indicator_combinations_1h.json","w") as f: json.dump(report,f,indent=2)
    fields=sorted({k for t in all_rows for k in t})
    with open("reports/indicator_combinations_1h_trades.csv","w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(all_rows)
    print(json.dumps({"symbols":len(data),"ranked":[{"variant":k,"oos":v["oos"],
      "1.5x":v["oos_cost_sensitivity"]["1.5x"],"2x":v["oos_cost_sensitivity"]["2.0x"],
      "gate":v["acceptance_gate"]} for k,v in ranked]},indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--days",type=int,default=90); p.add_argument("--symbols",type=int,default=29)
    a=p.parse_args(); run(a.days,a.symbols)
