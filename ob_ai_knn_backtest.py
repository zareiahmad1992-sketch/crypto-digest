#!/usr/bin/env python3
"""Research-only independent Order Block and AI Trend Navigator [K-Neighbor] backtests.
No live signal, Telegram, or order-execution paths are modified.
AI defaults follow the published Pine inputs: hl2/SMA(5), Price Action/RMA(5),
K=3, window=max(K,30), smoothing=50. OB is an explicit mechanical BOS + last
opposite candle definition; it is NOT claimed to be a byte-for-byte port of a
protected TradingView script.
"""
import argparse, csv, json, os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import futures_alerts as fa
import backtest_xt as bt
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from strategy_experiments import simulate_custom, atr

IV = bt.IV

def sma(x, n):
    out=[None]*len(x)
    for i in range(n-1,len(x)):
        w=x[i-n+1:i+1]
        if all(v is not None for v in w): out[i]=sum(w)/n
    return out

def wma(x,n):
    out=[None]*len(x); den=n*(n+1)/2
    for i in range(n-1,len(x)):
        w=x[i-n+1:i+1]
        if all(v is not None for v in w): out[i]=sum(v*(j+1) for j,v in enumerate(w))/den
    return out

def rma(x,n):
    # Pine ta.rma seeds from the first n non-na observations, not the first
    # n array slots. KNN/true-range series intentionally contain leading None.
    out=[None]*len(x); seed=[]
    prev=None
    for i,v in enumerate(x):
        if v is None: continue
        if prev is None:
            seed.append(v)
            if len(seed)<n: continue
            prev=sum(seed)/n
        else:
            prev=(prev*(n-1)+v)/n
        out[i]=prev
    return out

def ema(x,n):
    out=[None]*len(x); alpha=2/(n+1); prev=None
    for i,v in enumerate(x):
        if v is None: continue
        prev=v if prev is None else alpha*v+(1-alpha)*prev
        out[i]=prev
    return out

def hma(x,n):
    half=max(1,n//2); root=max(1,int(n**0.5))
    a,b=wma(x,half),wma(x,n)
    diff=[(2*a[i]-b[i]) if a[i] is not None and b[i] is not None else None for i in range(len(x))]
    return wma(diff,root)

def rolling_vwap(rows, n):
    out=[None]*len(rows)
    for i in range(n-1,len(rows)):
        w=rows[i-n+1:i+1]; vol=sum(r["volume"] for r in w)
        if vol: out[i]=sum(((r["high"]+r["low"]+r["close"])/3)*r["volume"] for r in w)/vol
    return out

def calc_atr(rows,n=14):
    tr=[None]*len(rows)
    for i in range(1,len(rows)):
        p,c=rows[i-1],rows[i]
        tr[i]=max(c["high"]-c["low"],abs(c["high"]-p["close"]),abs(c["low"]-p["close"]))
    return rma(tr,n)

def indicator_series(rows, k=3, smooth=50):
    close=[r["close"] for r in rows]; hl2=[(r["high"]+r["low"])/2 for r in rows]
    value=sma(hl2,5); target=rma(close,5); window=max(k,30)
    knn=[None]*len(rows)
    for i in range(window+5,len(rows)):
        pairs=[]
        for j in range(1,window+1):
            ix=i-j
            if value[ix] is not None and target[i] is not None:
                pairs.append((abs(target[i]-value[ix]),value[ix]))
        pairs.sort(key=lambda z:z[0])
        if len(pairs)>=k: knn[i]=sum(v for _,v in pairs[:k])/k
    classifier=wma(knn,5)
    average=rma(knn,smooth)
    # Pine prediction loop: compare current price with the preceding 10 values;
    # retain the direction of each successively closer historical match.
    price=[(knn[i]+close[i])/2 if knn[i] is not None else None for i in range(len(rows))]
    c=rma([knn[i-1] if i>0 else None for i in range(len(rows))],smooth)
    o=rma(knn,smooth)
    pred=[None]*len(rows)
    for i in range(10,len(rows)):
        if price[i] is None: continue
        best=float("inf"); pos=neg=0
        for j in range(1,11):
            if price[i-j] is None or c[i-j] is None or o[i-j] is None: continue
            d=abs(price[i-j]-price[i])
            if d<best:
                best=d
                if c[i-j]<o[i-j]: pos+=1
                elif c[i-j]>o[i-j]: neg+=1
        pred[i]=1 if pos>neg else -1
    prediction=wma(pred,3)
    return classifier,average,prediction,calc_atr(rows)

def ai_signals(rows):
    line,avg,pred,atrs=indicator_series(rows); out=[]
    for i in range(2,len(rows)-1):
        if None in (line[i],line[i-1],avg[i],avg[i-1],pred[i]): continue
        # TradingView alert conditions: classifier/average cross and classifier slope switch.
        long=(line[i]>avg[i] and line[i-1]<=avg[i-1]) or (line[i]>line[i-1] and line[i-1]<=line[i-2]) or (pred[i]>0.5 and (pred[i-1] is None or pred[i-1]<=0.5))
        short=(line[i]<avg[i] and line[i-1]>=avg[i-1]) or (line[i]<line[i-1] and line[i-1]>=line[i-2]) or (pred[i]<-0.5 and (pred[i-1] is None or pred[i-1]>=-0.5))
        if long != short:
            out.append((i,"LONG" if long else "SHORT",atrs[i],pred[i]))
    return out

def confirmed_pivots(rows,left=2,right=2):
    hi={};lo={}
    for p in range(left,len(rows)-right):
        w=rows[p-left:p+right+1]
        if rows[p]["high"]==max(x["high"] for x in w): hi[p+right]=(p,rows[p]["high"])
        if rows[p]["low"]==min(x["low"] for x in w): lo[p+right]=(p,rows[p]["low"])
    return hi,lo

def order_block_signals(rows):
    highs,lows=confirmed_pivots(rows); last_hi=last_lo=None; bias=0; out=[]
    for i in range(len(rows)-1):
        if i in highs:last_hi=highs[i][1]
        if i in lows:last_lo=lows[i][1]
        if last_hi is None or last_lo is None:continue
        side=None
        if rows[i]["close"]>last_hi and bias<=0: side="LONG"; bias=1
        elif rows[i]["close"]<last_lo and bias>=0: side="SHORT"; bias=-1
        if not side:continue
        # Last opposite candle body in 12 bars, with full wick as invalidation.
        for j in range(i-1,max(-1,i-13),-1):
            c=rows[j]
            if (side=="LONG" and c["close"]<c["open"]) or (side=="SHORT" and c["close"]>c["open"]):
                lo=min(c["open"],c["close"]); hi=max(c["open"],c["close"])
                if lo<=rows[i]["close"]<=hi:
                    entry=rows[i+1]["open"]
                    # OB risk is the exact entry-to-block-wick distance. Reject
                    # gaps that place the next-bar entry beyond invalidation.
                    risk=(entry-c["low"]) if side=="LONG" else (c["high"]-entry)
                    if risk>0:
                        out.append((i,side,risk))
                break
    return out

def main(days=90,symbols_count=30):
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end=fa.now_ms(); start=end-max(days,60)*86400000
    symbols=fa.get_liquid_symbols(symbols_count)
    if "btc_usdt" not in symbols:symbols=["btc_usdt"]+symbols[:-1]
    def load(s):return s,bt.fetch_klines_range(s,start-120*IV,end)
    with ThreadPoolExecutor(max_workers=4) as pool: data=dict(pool.map(load,symbols))
    fees,fee_diag=load_fee_schedule(fa,data.keys())
    funding,funding_diag=__import__("xt_funding_history").fetch_funding_universe(fa,data.keys(),start,end)
    results={}; trades_csv=[]
    for mode in ("AI_TREND_NAVIGATOR","ORDER_BLOCKS","OB_PLUS_AI"):
        trades=[]
        for sym,rows in data.items():
            if len(rows)<500:continue
            ai=ai_signals(rows); ob=order_block_signals(rows)
            ai_map={i:(side,a,p) for i,side,a,p in ai}
            ob_map={i:(side,a) for i,side,a in ob}
            if mode=="AI_TREND_NAVIGATOR": candidates=[(i,s,a,p) for i,s,a,p in ai]
            elif mode=="ORDER_BLOCKS": candidates=[(i,s,a,None) for i,s,a in ob]
            else:
                candidates=[(i,s,a,p) for i,s,a,p in ai if i in ob_map and ob_map[i][0]==s]
            for i,side,a,p in candidates:
                entrybar=rows[i+1]; entry=entrybar["open"]
                if not a or a<=0:continue
                fee=fee_for_symbol(sym,fees,fa.TAKER_FEE)
                fd=funding_diag["per_symbol"].get(sym,{})
                candidate={"symbol":sym,"side":side,"trigger_ms":rows[i]["time"]+IV,"entry_ms":entrybar["time"],"entry":entry,"atr_15m":a,"entry_type":mode,"adx_1h":None}
                # AI uses a 1.5x ATR stop; OB/combined use the measured
                # block-wick risk distance directly (not 1.5x that distance).
                stop_mult=1.0 if mode in ("ORDER_BLOCKS","OB_PLUS_AI") else 1.5
                t=simulate_custom(candidate,rows,fee,stop_atr_mult=stop_mult,tp1_r=1,tp2_r=2,tp3_r=3,tp1_fraction=.5,move_be=True,max_hold_hours=48,funding_records=funding.get(sym,[]),funding_coverage_complete=fd.get("coverage_complete",False))
                if t:
                    t["knn_prediction"]=p
                    trades.append(t);trades_csv.append({"mode":mode,**t})
        selected=bt.non_overlapping(trades); split=start+int((end-start)*.6)
        train=[t for t in selected if t["entry_ms"]<split];oos=[t for t in selected if t["entry_ms"]>=split]
        capped=bt.portfolio_filter(oos,data,max_positions=fa.MAX_FULL_RISK_POSITIONS)
        results[mode]={"all":bt.metrics(selected),"train":bt.metrics(train),"oos":bt.metrics(oos),"oos_portfolio_capped":bt.metrics(capped),"oos_qualified":len(capped)>=30 and bt.metrics(capped)["expectancy_r"]>0 and bt.metrics(capped)["profit_factor"]>1.0}
    os.makedirs("reports",exist_ok=True)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M","period_days":days,"symbols_requested":symbols_count,"symbols_downloaded":len(data),"fee_schedule":fee_diag,"funding_history":funding_diag,"results":results,"trade_rows_by_mode":{m:sum(1 for t in trades_csv if t["mode"]==m) for m in ("AI_TREND_NAVIGATOR","ORDER_BLOCKS","OB_PLUS_AI")},"definitions":{"AI":"Published AI Trend Navigator KNN default settings: hl2 SMA5, Price Action RMA5, K=3, window=30, smoothing=50; closed-bar signals from classifier/average crosses, classifier slope switches and prediction changes.","OB":"Mechanical BOS on confirmed 2-left/2-right pivots; last opposite candle body within 12 bars; close-in-zone requirement; next 15m open entry. This is an explicit proxy, not a claim of exact TradingView source parity.","combo":"Same-bar direction agreement between OB structure event and AI signal."},"limitations":["Research-only; no live or Telegram behavior changed.","15m candles; only closed signal bars and next-bar-open entries.","1R/2R/3R partial exits, stop-first intrabar handling, BE after TP1; XT fees and available timestamped funding; slippage reserve via shared simulator.","Order Blocks script is protected/third-party; OB definition is mechanically specified and may differ from its exact Pine implementation.","KNN port uses published default settings; chart-platform VWAP variants are not enabled in this run."]}
    with open("reports/ob_ai_knn_backtest.json","w") as f:json.dump(report,f,indent=2)
    with open("reports/ob_ai_knn_trades.csv","w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=sorted({k for t in trades_csv for k in t}));w.writeheader();w.writerows(trades_csv)
    print(json.dumps(report,indent=2))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=90);p.add_argument("--symbols",type=int,default=30);a=p.parse_args();main(a.days,a.symbols)

# CI trigger: run the isolated research workflow on this branch.
