#!/usr/bin/env python3
"""Independent staged XT research: 1h regime -> 15m entry -> fixed ATR exits.
Research only. Does not change or call the live signal/order path.
"""
import argparse, csv, json, os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import futures_alerts as fa
import backtest_xt as bt
from strategy_experiments import atr, simulate_custom

IV=bt.IV
CANDLES={}


def ema_series(values, period):
    if len(values)<period: return [None]*len(values)
    out=[None]*len(values); v=sum(values[:period])/period; out[period-1]=v
    alpha=2/(period+1)
    for i in range(period,len(values)):
        v=values[i]*alpha+v*(1-alpha); out[i]=v
    return out


def adx_di(rows, period=14):
    n=len(rows); adx=[None]*n; pdi=[None]*n; mdi=[None]*n
    if n<period*2+2:return adx,pdi,mdi
    tr=[]; pd=[]; md=[]
    for p,c in zip(rows,rows[1:]):
        up=c["high"]-p["high"]; down=p["low"]-c["low"]
        tr.append(max(c["high"]-c["low"],abs(c["high"]-p["close"]),abs(c["low"]-p["close"])))
        pd.append(up if up>down and up>0 else 0); md.append(down if down>up and down>0 else 0)
    st=sum(tr[:period]); sp=sum(pd[:period]); sm=sum(md[:period]); dx=[]
    for j in range(period-1,len(tr)):
        if j>=period:
            st=st-st/period+tr[j]; sp=sp-sp/period+pd[j]; sm=sm-sm/period+md[j]
        idx=j+1
        pi=100*sp/st if st else 0; mi=100*sm/st if st else 0
        pdi[idx]=pi; mdi[idx]=mi
        dx.append((100*abs(pi-mi)/(pi+mi)) if pi+mi else 0)
    if len(dx)<period:return adx,pdi,mdi
    val=sum(dx[:period])/period; start=period*2-1; adx[start]=val
    for k,x in enumerate(dx[period:],start+1):
        val=(val*(period-1)+x)/period
        if k<n:adx[k]=val
    return adx,pdi,mdi


def ichimoku(rows):
    n=len(rows); out=[None]*n
    def mid(i,period):
        part=rows[i-period+1:i+1]
        return (max(x["high"] for x in part)+min(x["low"] for x in part))/2
    for i in range(51,n):
        ten=mid(i,9); kij=mid(i,26); a=(ten+kij)/2; b=mid(i,52)
        out[i]={"tenkan":ten,"kijun":kij,"span_a":a,"span_b":b,
                "bull":rows[i]["close"]>max(a,b) and ten>kij,
                "bear":rows[i]["close"]<min(a,b) and ten<kij}
    return out


def supertrend(rows, period=10, mult=3.0):
    n=len(rows); direction=[None]*n
    if n<period+2:return direction
    tr=[]
    for i in range(1,n):
        p,c=rows[i-1],rows[i]
        tr.append(max(c["high"]-c["low"],abs(c["high"]-p["close"]),abs(c["low"]-p["close"])))
    av=sum(tr[:period])/period
    upper=lower=None; trend=0
    for i in range(period,n):
        if i>period:av=(av*(period-1)+tr[i-1])/period
        mid=(rows[i]["high"]+rows[i]["low"])/2
        bu=mid+mult*av; bl=mid-mult*av
        upper=bu if upper is None or bu<upper or rows[i-1]["close"]>upper else upper
        lower=bl if lower is None or bl>lower or rows[i-1]["close"]<lower else lower
        if trend>=0 and rows[i]["close"]<lower:trend=-1
        elif trend<=0 and rows[i]["close"]>upper:trend=1
        elif trend==0:trend=1 if rows[i]["close"]>=mid else -1
        direction[i]=trend
    return direction


def regimes(hourly):
    closes=[x["close"] for x in hourly]
    e20,e50=ema_series(closes,20),ema_series(closes,50)
    adxv,pdi,mdi=adx_di(hourly)
    ichi=ichimoku(hourly); st=supertrend(hourly)
    result=[]
    for i in range(len(hourly)):
        ema="BULL" if e20[i] is not None and e20[i]>e50[i] else "BEAR" if e20[i] is not None and e20[i]<e50[i] else "NEUTRAL"
        di="BULL" if pdi[i] is not None and pdi[i]>mdi[i] else "BEAR" if mdi[i] is not None else "UNKNOWN"
        adxreg=di if adxv[i] is not None and adxv[i]>=20 else "NEUTRAL"
        ir="BULL" if ichi[i] and ichi[i]["bull"] else "BEAR" if ichi[i] and ichi[i]["bear"] else "NEUTRAL"
        sr="BULL" if st[i]==1 else "BEAR" if st[i]==-1 else "UNKNOWN"
        result.append({"EMA20_50":ema,"ADX20_DI":adxreg,"ICHIMOKU":ir,"SUPERTREND":sr,
                       "adx":adxv[i]})
    return result


def entry_votes(rows):
    closes=[x["close"] for x in rows]; e20=ema_series(closes,20)
    votes=[{} for _ in rows]
    for i in range(60,len(rows)-1):
        c=rows[i]; prev=rows[i-1]
        # Pullback: touch/reclaim EMA20 in direction of close-to-close momentum.
        votes[i]["PULLBACK_LONG"]=bool(e20[i] and c["low"]<=e20[i]*1.0025 and c["close"]>e20[i] and c["close"]>c["open"])
        votes[i]["PULLBACK_SHORT"]=bool(e20[i] and c["high"]>=e20[i]*0.9975 and c["close"]<e20[i] and c["close"]<c["open"])
        # Donchian uses only the preceding 20 completed candles.
        prior=rows[i-20:i]
        hi=max(x["high"] for x in prior); lo=min(x["low"] for x in prior)
        votes[i]["BREAKOUT_LONG"]=c["close"]>hi
        votes[i]["BREAKOUT_SHORT"]=c["close"]<lo
        # Relative volume compared with preceding 20 candles, excluding current.
        av=sum(x["volume"] for x in rows[i-20:i])/20
        votes[i]["VOLUME_LONG"]=av>0 and c["volume"]>=1.5*av and c["close"]>c["open"]
        votes[i]["VOLUME_SHORT"]=av>0 and c["volume"]>=1.5*av and c["close"]<c["open"]
    return votes


def run(days=90,symbols_count=50,out="reports/staged_signal_research.json",csv_path="reports/staged_signal_research.csv"):
    global CANDLES
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end=fa.now_ms(); start=end-days*86400000
    symbols=fa.get_liquid_symbols(symbols_count)
    if "btc_usdt" not in symbols:symbols=["btc_usdt"]+symbols[:-1]
    def load(s):return s,bt.fetch_klines_range(s,start-120*IV,end)
    with ThreadPoolExecutor(max_workers=4) as ex:CANDLES=dict(ex.map(load,symbols))
    fee_data=fa.http_get_json(f"{fa.XT_API_BASE}/future/market/v3/public/symbol/list",retries=1)
    fees={str(x.get("symbol","")).lower():float(x.get("takerFee") or fa.TAKER_FEE) for x in (fee_data.get("result") or []) if isinstance(x,dict)}
    hmap={s:bt.resample_1h(r) for s,r in CANDLES.items()}
    rmap={s:regimes(h) for s,h in hmap.items()}
    emap={s:entry_votes(r) for s,r in CANDLES.items()}
    regime_pairs=[("EMA20_50","ADX20_DI"),("ICHIMOKU","SUPERTREND"),("EMA20_50","SUPERTREND"),("ICHIMOKU","ADX20_DI")]
    entry_pairs=[("PULLBACK","VOLUME"),("BREAKOUT","VOLUME"),("PULLBACK","BREAKOUT")]
    results={}; rows_out=[]
    for rp in regime_pairs:
      for ep in entry_pairs:
        name=f"{rp[0]}+{rp[1]}__{ep[0]}+{ep[1]}"
        trades=[]; candidate_n=0; neutral_n=0
        for sym,kl in CANDLES.items():
          if len(kl)<500 or sym not in rmap or not kl:continue
          hr=hmap[sym]; rr=rmap[sym]; btc_h=hmap.get("btc_usdt",[]); btc_r=rmap.get("btc_usdt",[])
          hour_idx={x["time"]:i for i,x in enumerate(hr)}
          btc_idx={x["time"]:i for i,x in enumerate(btc_h)}
          ev=emap[sym]
          for i in range(100,len(kl)-1):
            decision=kl[i]["time"]+IV
            hour=(decision-1)//3600000*3600000
            si=hour_idx.get(hour); bi=btc_idx.get(hour)
            if si is None or bi is None:continue
            a,b=rr[si].get(rp[0]),rr[si].get(rp[1])
            ba,bb=btc_r[bi].get(rp[0]),btc_r[bi].get(rp[1])
            if not all(x in ("BULL","BEAR") for x in (a,b,ba,bb)):neutral_n+=1;continue
            if a!=b or ba!=bb or a!=ba:continue
            side="LONG" if a=="BULL" else "SHORT"
            v1=ev[i].get(ep[0]+"_"+side,False);v2=ev[i].get(ep[1]+"_"+side,False)
            if not(v1 and v2):continue
            candidate_n+=1
            entry=kl[i+1]["open"]; av=atr(kl[max(0,i-60):i+1])
            if not av or entry<=0:continue
            c={"symbol":sym,"side":side,"trigger_ms":decision,"entry_ms":kl[i+1]["time"],
               "entry":entry,"atr_15m":av,"adx_1h":rr[si].get("adx"),"entry_type":ep[0]+"+"+ep[1]}
            trade=simulate_custom(c,kl,max(fa.TAKER_FEE,fees.get(sym,fa.TAKER_FEE)),
                                  stop_atr_mult=1.5,tp1_r=1.0,tp2_r=2.0,tp3_r=3.0,
                                  max_hold_hours=48)
            if trade:trades.append(trade)
        trades=bt.non_overlapping(trades)
        split=start+int((end-start)*.6)
        train=[x for x in trades if x["entry_ms"]<split]
        oos=[x for x in trades if x["entry_ms"]>=split]
        capped=bt.portfolio_filter(oos,CANDLES,max_positions=fa.MAX_FULL_RISK_POSITIONS)
        stats={"all":bt.metrics(trades),"train":bt.metrics(train),"oos":bt.metrics(oos),
               "oos_corr_capped":bt.metrics(capped)}
        results[name]={"regime_pair":rp,"entry_pair":ep,"candidate_count":candidate_n,
                       "neutral_or_unavailable_checks":neutral_n,"stats":stats}
        for t in trades:rows_out.append({"variant":name,**t})
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M public futures",
      "period_days":days,"symbols_requested":symbols_count,"symbols_downloaded":len(CANDLES),
      "regime_pairs_tested":len(regime_pairs),"entry_pairs_tested":len(entry_pairs),
      "exit_model":"ATR 1.5 stop; TP1 1R, TP2 2R, TP3 3R; 50/25/25; BE after TP1; stop-first intrabar; 48h max hold",
      "variants":results,"limitations":[
       "Independent of the live candidate generator; all eligible 15m bars are evaluated.",
       "Only closed 1h candles are used for regime confirmation; 15m entry is next-bar open.",
       "Fixed exit model across all variants to isolate regime and entry stages.",
       "Costs include XT taker fee, configured slippage reserve and funding reserve; historical fill/slippage/funding unavailable.",
       "Current XT symbol universe introduces survivorship bias; use archived point-in-time universe for stronger validation.",
       "Four regime pairs and three entry pairs are exploratory; require untouched further period and multiple-testing correction before live adoption."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w") as f:json.dump(report,f,indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".",exist_ok=True)
    fields=sorted({k for x in rows_out for k in x})
    with open(csv_path,"w",newline="") as f:
      w=csv.DictWriter(f,fieldnames=["variant"]+fields);w.writeheader();w.writerows(rows_out)
    ranked=sorted(results.items(),key=lambda kv:kv[1]["stats"]["oos_corr_capped"]["expectancy_r"],reverse=True)
    print(json.dumps({"symbols":len(CANDLES),"ranked":[{"variant":n,**v["stats"]} for n,v in ranked],
                      "report":out,"trades_csv":csv_path},indent=2))


if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=90);p.add_argument("--symbols",type=int,default=50)
 p.add_argument("--out",default="reports/staged_signal_research.json");p.add_argument("--csv",default="reports/staged_signal_research.csv")
 a=p.parse_args();run(a.days,a.symbols,a.out,a.csv)
