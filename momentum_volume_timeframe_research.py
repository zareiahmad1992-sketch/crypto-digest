#!/usr/bin/env python3
"""Research-only MACD/RSI/OBV indicator and 15m-vs-30m timeframe matrix."""
import argparse, csv, json, os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import futures_alerts as fa
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
import backtest_xt as bt
from staged_signal_research import regimes, closed_hour_index
from strategy_experiments import atr, simulate_custom

def resample(rows, minutes):
    width=minutes*60000; buckets={}
    for r in rows: buckets.setdefault((r["time"]//width)*width,[]).append(r)
    out=[]
    for t,g in sorted(buckets.items()):
        g.sort(key=lambda x:x["time"])
        if len(g)!=minutes//15 or [x["time"] for x in g]!=[t+j*900000 for j in range(minutes//15)]: continue
        out.append({"time":t,"open":g[0]["open"],"high":max(x["high"] for x in g),
                    "low":min(x["low"] for x in g),"close":g[-1]["close"],
                    "volume":sum(x["volume"] for x in g)})
    return out

def ema(values, period):
    if len(values)<period:return [None]*len(values)
    out=[None]*len(values);v=sum(values[:period])/period;out[period-1]=v;a=2/(period+1)
    for i in range(period,len(values)):v=values[i]*a+v*(1-a);out[i]=v
    return out

def macd_hist(rows):
    c=[x["close"] for x in rows]; e12,e26=ema(c,12),ema(c,26)
    line=[None if a is None or b is None else a-b for a,b in zip(e12,e26)]
    valid=[x for x in line if x is not None]
    sig_valid=ema(valid,9); sig=[None]*len(rows);k=0
    for i,x in enumerate(line):
        if x is not None:
            sig[i]=sig_valid[k];k+=1
    return [None if a is None or b is None else a-b for a,b in zip(line,sig)]

def rsi_values(rows, period=14):
    c=[x["close"] for x in rows];out=[None]*len(rows)
    if len(c)<=period:return out
    gains=[max(0,c[i]-c[i-1]) for i in range(1,len(c))]
    losses=[max(0,c[i-1]-c[i]) for i in range(1,len(c))]
    ag=sum(gains[:period])/period;al=sum(losses[:period])/period
    def value(g,l):return 100 if l==0 and g>0 else 50 if l==0 else 100-100/(1+g/l)
    out[period]=value(ag,al)
    for i in range(period+1,len(c)):
        ag=(ag*(period-1)+gains[i-1])/period;al=(al*(period-1)+losses[i-1])/period
        out[i]=value(ag,al)
    return out

def obv_values(rows):
    out=[0.0]*len(rows)
    for i in range(1,len(rows)):
        sign=1 if rows[i]["close"]>rows[i-1]["close"] else -1 if rows[i]["close"]<rows[i-1]["close"] else 0
        out[i]=out[i-1]+sign*rows[i]["volume"]
    return out

def vote_features(rows):
    mh=macd_hist(rows);rv=rsi_values(rows);ob=obv_values(rows);out=[]
    for i in range(len(rows)):
        out.append({"MACD":None if mh[i] is None else (1 if mh[i]>0 else -1 if mh[i]<0 else 0),
                    "RSI":None if rv[i] is None else (1 if rv[i]>50 else -1 if rv[i]<50 else 0),
                    "OBV":None if i<20 else (1 if ob[i]>ob[i-20] else -1 if ob[i]<ob[i-20] else 0)})
    return out

def run(days=90,symbols_count=50,out="reports/momentum_volume_timeframes.json",csv_path="reports/momentum_volume_timeframes.csv"):
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end=fa.now_ms();start=end-days*86400000;data_start=start-140*3600000
    symbols=fa.get_liquid_symbols(symbols_count)
    if "btc_usdt" not in symbols:symbols=["btc_usdt"]+symbols[:-1]
    def load(s):return s,bt.fetch_klines_range(s,data_start,end)
    with ThreadPoolExecutor(max_workers=4) as ex:data=dict(ex.map(load,symbols))
    hmap={s:bt.resample_1h(v) for s,v in data.items()}
    rmap={s:regimes(v) for s,v in hmap.items()}
    frames={s:{15:v,30:resample(v,30)} for s,v in data.items()}
    votes={s:{tf:vote_features(rows) for tf,rows in frames[s].items()} for s in data}
    fee_map, fee_diagnostics = load_fee_schedule(fa, data.keys())
    funding_records, funding_diagnostics = fetch_funding_universe(fa, data.keys(), start, end)
    configs=[("EMA20_50","ADX20_DI",("MACD","OBV"),2),
             ("EMA20_50","ADX20_DI",("RSI","OBV"),2),
             ("EMA20_50","ADX20_DI",("MACD","RSI","OBV"),2),
             ("ICHIMOKU","SUPERTREND",("MACD","OBV"),2),
             ("ICHIMOKU","SUPERTREND",("RSI","OBV"),2),
             ("ICHIMOKU","SUPERTREND",("MACD","RSI","OBV"),2)]
    results={};trade_rows=[]
    for tf in (15,30):
      for reg1,reg2,indicators,min_votes in configs:
        name=f"{tf}m__{reg1}+{reg2}__{'_'.join(indicators)}"
        trades=[];candidates=0;neutral=0
        for sym,base in data.items():
            rows=frames[sym][tf];hr=hmap[sym];rr=rmap[sym];btc_h=hmap.get("btc_usdt",[]);btc_r=rmap.get("btc_usdt",[])
            if len(rows)<100 or len(hr)<80:continue
            hend=[x["time"]+3600000 for x in hr];bhend=[x["time"]+3600000 for x in btc_h]
            fv=votes[sym][tf]
            for i in range(60,len(rows)-1):
                decision=rows[i]["time"]+tf*60000
                si=closed_hour_index(hend,decision);bi=closed_hour_index(bhend,decision)
                if si<0 or bi<0:continue
                direction=rr[si].get(reg1);confirm=rr[si].get(reg2)
                btc_direction=btc_r[bi].get(reg1);btc_confirm=btc_r[bi].get(reg2)
                if direction not in ("BULL","BEAR") or direction!=confirm or btc_direction not in ("BULL","BEAR") or btc_direction!=btc_confirm:
                    neutral+=1;continue
                side=1 if direction=="BULL" else -1
                v=fv[i];available=[v[k] for k in indicators if v[k] is not None]
                if len(available)!=len(indicators):continue
                aligned=sum(1 for x in available if x==side)
                if aligned<min_votes:continue
                candidates+=1;entry=rows[i+1]["open"];a=atr(rows[max(0,i-60):i+1])
                if not a or entry<=0:continue
                c={"symbol":sym,"side":"LONG" if side==1 else "SHORT","trigger_ms":decision,
                   "entry_ms":rows[i+1]["time"],"entry":entry,"atr_15m":a,
                   "adx_1h":rr[si].get("adx"),"entry_type":"+".join(indicators)}
                funding_diag = funding_diagnostics["per_symbol"].get(sym, {})
                t=simulate_custom(c,rows,fee_for_symbol(sym,fee_map,fa.TAKER_FEE),
                    stop_atr_mult=1.5,tp1_r=1,tp2_r=2,tp3_r=3,max_hold_hours=48,
                    funding_records=funding_records.get(sym, []),
                    funding_coverage_complete=funding_diag.get("coverage_complete", False))
                if t:trades.append(t)
        trades=bt.non_overlapping(trades);split=start+int((end-start)*.6)
        train=[t for t in trades if t["entry_ms"]<split];oos=[t for t in trades if t["entry_ms"]>=split]
        capped=bt.portfolio_filter(oos,{s:frames[s][tf] for s in frames},max_positions=fa.MAX_FULL_RISK_POSITIONS)
        results[name]={"timeframe_minutes":tf,"regime":[reg1,reg2],"indicators":list(indicators),
            "min_aligned_votes":min_votes,"candidate_count":candidates,
            "all":bt.metrics(trades),"train":bt.metrics(train),"oos":bt.metrics(oos),
            "oos_corr_capped":bt.metrics(capped)}
        trade_rows.extend({"variant":name,**t} for t in trades)
    ranked=sorted(results.items(),key=lambda kv:kv[1]["oos_corr_capped"]["expectancy_r"],reverse=True)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M public futures",
      "period_days":days,"fee_schedule":fee_diagnostics,"funding_history":funding_diagnostics,"symbols_requested":symbols_count,"symbols_downloaded":len(data),
      "variant_count":len(results),"timeframes_minutes":[15,30],
      "cost_model":"XT taker fee (configured fallback when unavailable) + slippage reserve + timestamped historical funding when full requested-window coverage is proven, otherwise funding reserve; fixed across variants",
      "exit_model":"ATR1.5; TP1/2/3=1R/2R/3R; 50/25/25; BE after TP1; stop-first; 48h max hold",
      "split":"chronological 60% train / 40% OOS; OOS is exploratory, reserve a later untouched holdout before final selection",
      "variants":results,"ranked":[{"variant":n,**v} for n,v in ranked],
      "limitations":["30m bars are aggregated only from complete 15m bars; no 5m data is fetched.",
       "MACD, RSI and OBV are computed from closed entry-timeframe candles; enter next bar open.",
       "The two 1h regime filters must agree for the asset and independently for BTC; asset direction is not forced to equal BTC.",
       "Costs and exit rules are held constant across variants; timestamped funding history is used only with proven full-window coverage, while historical fills and L2 slippage are unavailable.",
       "Current liquid-symbol universe may introduce survivorship bias; multiple-testing correction and untouched holdout are still required."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w") as f:json.dump(report,f,indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".",exist_ok=True)
    fields=sorted({k for x in trade_rows for k in x})
    with open(csv_path,"w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=["variant"]+fields);w.writeheader();w.writerows(trade_rows)
    print(json.dumps({"ranked":report["ranked"],"report":out,"trades_csv":csv_path},indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=90);p.add_argument("--symbols",type=int,default=50)
    p.add_argument("--out",default="reports/momentum_volume_timeframes.json");p.add_argument("--csv",default="reports/momentum_volume_timeframes.csv")
    a=p.parse_args();run(a.days,a.symbols,a.out,a.csv)
