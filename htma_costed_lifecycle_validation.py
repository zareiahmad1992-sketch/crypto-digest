#!/usr/bin/env python3
"""Research-only costed HTMA lifecycle validation; never sends alerts or orders."""
import json, os, time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from bisect import bisect_right
import requests
import htma_historical_backtest as b

FUNDING_URL=f"{b.API}/future/market/v1/public/q/funding-rate-record"
FEE_URL=f"{b.API}/future/market/v3/public/symbol/list"
ALLOC=(1/3,1/3,1/3); TARGET_R=(1.,2.,3.)
FALLBACK_TAKER_FEE=float(os.getenv("HTMA_TAKER_FEE_FALLBACK","0.0006"))
SLIPPAGE_BPS=[0,2,5]

def get_json(url,params=None):
    for n in range(5):
        try:
            r=requests.get(url,params=params,timeout=25); r.raise_for_status(); d=r.json()
            if not isinstance(d,dict) or d.get("returnCode") not in (0,"0",None): raise RuntimeError("XT API nonzero returnCode")
            return d
        except Exception:
            if n==4: raise
            time.sleep(min(2**n,8))

def fee_rates(symbols):
    d=get_json(FEE_URL); out={}; stack=[d.get("result")]
    while stack:
        x=stack.pop()
        if isinstance(x,list): stack.extend(x)
        elif isinstance(x,dict):
            sym=x.get("symbol") or x.get("s")
            val=next((x.get(k) for k in ("takerFee","taker_fee","takerFeeRate","taker_fee_rate") if x.get(k) not in (None,"")),None)
            try:
                v=float(val)
                if sym and 0<v<=.02: out[str(sym).lower()]=v
            except (TypeError,ValueError): pass
            stack.extend(v for v in x.values() if isinstance(v,(dict,list)))
    fees={s:max(FALLBACK_TAKER_FEE,out.get(s,FALLBACK_TAKER_FEE)) for s in symbols}
    return fees,{"symbols_with_exchange_fee":sum(s in out for s in symbols),"fallback_symbols":[s for s in symbols if s not in out],"fallback_taker_fee":FALLBACK_TAKER_FEE}

def parse_funding(payload):
    res=payload.get("result") if isinstance(payload,dict) else None
    if not isinstance(res,dict): return [],False,False
    rows=[]
    for x in res.get("items") or []:
        try:
            ts=int(x["createdTime"]); ts=ts*1000 if ts<100_000_000_000 else ts
            rate=float(x["fundingRate"]); rid=int(x["id"])
            if -0.05<=rate<=0.05: rows.append({"id":rid,"time":ts,"rate":rate})
        except (KeyError,TypeError,ValueError): pass
    def flag(v): return str(v).lower() in ("true","1","yes")
    return rows,flag(res.get("hasPrev")),flag(res.get("hasNext"))

def fetch_funding(symbol,start,end,max_pages=100):
    first=get_json(FUNDING_URL,{"symbol":symbol,"limit":100})
    rows,prev,nxt=parse_funding(first); byid={x["id"]:x for x in rows}; traces=[]
    for direction,active in (("PREV",prev),("NEXT",nxt)):
        times=[x["time"] for x in byid.values()]
        if times and min(times)<=start and max(times)>=end: break
        if not active or not rows: continue
        cursor=rows[0]["id"] if direction=="PREV" else rows[-1]["id"]; seen={cursor}
        for _ in range(max_pages):
            times=[x["time"] for x in byid.values()]
            if times and min(times)<=start and max(times)>=end: break
            page=get_json(FUNDING_URL,{"symbol":symbol,"direction":direction,"id":cursor,"limit":100})
            new,p,n=parse_funding(page); before=len(byid); byid.update({x["id"]:x for x in new})
            if len(byid)==before or not new: traces.append({"direction":direction,"stalled":True}); break
            cur=new[0]["id"] if direction=="PREV" else new[-1]["id"]
            if cur in seen: traces.append({"direction":direction,"stalled":True}); break
            seen.add(cur); cursor=cur; active=p if direction=="PREV" else n
            if not active: break
        times=[x["time"] for x in byid.values()]
        reached=bool(times and min(times)<=start and max(times)>=end)
        traces.append({"direction":direction,"has_more":bool(active and not reached)})
    ordered=sorted((x for x in byid.values() if start<=x["time"]<=end),key=lambda x:x["time"])
    lo=min((x["time"] for x in byid.values()),default=None); hi=max((x["time"] for x in byid.values()),default=None)
    complete=bool(byid and lo<=start and hi>=end and not any(x.get("stalled") or x.get("has_more") for x in traces))
    return ordered,{"records":len(ordered),"coverage_start_ms":lo,"coverage_end_ms":hi,"complete":complete,"page_trace":traces}

def funding_cost_r(events,entry_ms,close_ms,side,entry_price,stop_distance):
    if stop_distance<=0:return 0.0
    direction=1.0 if side=="LONG" else -1.0
    return sum(direction*x["rate"]*entry_price/stop_distance for x in events if entry_ms<x["time"]<=close_ms)

def simulate(rows15,rows5,symbol,tick,fees,funding,start,end,confirm5,slip_bps,indicators=None):
    if indicators is None:
        m15,f15=b.engine(rows15); atr15=b.atr_pine(rows15); m5,f5=b.engine(rows5)
    else:
        (m15,f15),atr15,(m5,f5)=indicators
    close5=[r["time"]+b.TF["5m"] for r in rows5]
    bar5={close5[i]:r for i,r in enumerate(rows5)}; signals=[]
    for i,r in enumerate(rows15):
        close_ts=r["time"]+b.TF["15m"]
        if close_ts<start or close_ts>=end or i<b.WARM or atr15[i] is None:continue
        up=m15[i]>f15[i] and m15[i-1]<=f15[i-1]; dn=m15[i]<f15[i] and m15[i-1]>=f15[i-1]
        if not(up or dn):continue
        direction=1 if up else -1; entry_ts=close_ts; entry=b.rtick(r["close"],tick)
        if confirm5:
            found=False
            first=bisect_right(close5,close_ts)
            for idx in range(first,min(first+3,len(rows5))):
                ts=close5[idx]
                if ts>close_ts+3*b.TF["5m"]: break
                if (m5[idx]>f5[idx]) if direction==1 else (m5[idx]<f5[idx]):
                    entry_ts=ts; entry=b.rtick(rows5[idx]["close"],tick); found=True; break
            if not found:continue
        risk=atr15[i]*b.STOP_ATR; sl=b.rtick(entry-direction*risk,tick); risk=abs(entry-sl)
        if risk<=0:continue
        signals.append({"ts":close_ts,"entry_ts":entry_ts,"direction":direction,"entry":entry,"risk":risk,"sl":sl,"targets":[b.rtick(entry+direction*risk*x,tick) for x in (1,2,3)]})
    sig_by_ts={}
    for s in signals:sig_by_ts.setdefault(s["ts"],[]).append(s)
    bars=sorted((ts,r) for ts,r in bar5.items() if start<=ts<end)
    pos=None; trades=[]; sig_iter=iter(sorted(sig_by_ts.items())); pending=next(sig_iter,None)
    funding=sorted(funding,key=lambda x:x["time"]); fidx=0
    def close_position(ts,price,reason):
        nonlocal pos
        if pos is None:return
        remain=pos["remaining"]; gross=pos["realized_gross"]+remain*pos["direction"]*(price-pos["entry"])/pos["risk"]
        rate=fees[symbol]+slip_bps/10000
        entry_cost=pos["entry"]*rate/pos["risk"]
        exit_cost=sum(q*px*rate/pos["risk"] for q,px in pos["exit_legs"])+remain*price*rate/pos["risk"]
        net=gross-entry_cost-exit_cost-pos["funding_cost_r"]
        trades.append({"direction":"LONG" if pos["direction"]==1 else "SHORT","entry_ts":pos["entry_ts"],"exit_ts":ts,"exit_reason":reason,"gross_r":gross,"fee_slippage_r":entry_cost+exit_cost,"funding_r":pos["funding_cost_r"],"net_r":net,"tp1":pos["milestones"][0],"tp2":pos["milestones"][1],"tp3":reason=="TP3"})
        pos=None
    for ts,bar in bars:
        if pos and ts>pos["entry_ts"]:
            while fidx<len(funding) and funding[fidx]["time"]<=ts:
                ev=funding[fidx]
                if ev["time"]>pos["entry_ts"]:pos["funding_cost_r"]+=pos["direction"]*ev["rate"]*pos["entry"]*pos["remaining"]/pos["risk"]
                fidx+=1
            d=pos["direction"]; stop=pos["stop"]; i=pos["next"]
            stop_hit=bar["low"]<=stop if d==1 else bar["high"]>=stop
            if stop_hit:
                fill=min(stop,bar["open"]) if d==1 else max(stop,bar["open"]); close_position(ts,fill,"SL")
            elif pos:
                while pos and pos["next"]<3 and (bar["high"]>=pos["targets"][pos["next"]] if d==1 else bar["low"]<=pos["targets"][pos["next"]]):
                    i=pos["next"]; px=pos["targets"][i]; q=ALLOC[i]
                    pos["realized_gross"]+=q*TARGET_R[i]; pos["remaining"]=max(0,pos["remaining"]-q); pos["exit_legs"].append((q,px)); pos["milestones"][i]=True; pos["next"]+=1
                    if i==0:pos["stop"]=pos["entry"]
                    elif i==1:pos["stop"]=pos["targets"][0]
                    else:close_position(ts,px,"TP3")
        while pending and pending[0]==ts:
            _,ss=pending
            for s in ss:
                d=s["direction"]
                if pos and pos["direction"]!=d:close_position(ts,bar["close"],"REVERSE")
                if pos is None:
                    if s["entry_ts"]==ts:
                        pos={"direction":d,"entry":s["entry"],"entry_ts":s["entry_ts"],"risk":s["risk"],"stop":s["sl"],"targets":s["targets"],"next":0,"remaining":1.,"realized_gross":0.,"exit_legs":[],"milestones":[False,False,False],"funding_cost_r":0.}
                    elif confirm5:sig_by_ts.setdefault(s["entry_ts"],[]).append({"confirmation":s})
            pending=next(sig_iter,None)
        for s in sig_by_ts.get(ts,[]):
            if "confirmation" in s and pos is None:
                q=s["confirmation"]; d=q["direction"]
                pos={"direction":d,"entry":q["entry"],"entry_ts":q["entry_ts"],"risk":q["risk"],"stop":q["sl"],"targets":q["targets"],"next":0,"remaining":1.,"realized_gross":0.,"exit_legs":[],"milestones":[False,False,False],"funding_cost_r":0.}
    if pos:
        trades.append({"direction":"LONG" if pos["direction"]==1 else "SHORT","entry_ts":pos["entry_ts"],"exit_ts":None,"exit_reason":"OPEN_AT_WINDOW_END","gross_r":None,"fee_slippage_r":None,"funding_r":pos["funding_cost_r"],"net_r":None,"tp1":pos["milestones"][0],"tp2":pos["milestones"][1],"tp3":False})
    return trades

def summarize(trades):
    closed=[x for x in trades if x["net_r"] is not None]; opened=[x for x in trades if x["net_r"] is None]
    net=[x["net_r"] for x in closed]; gross=[x["gross_r"] for x in closed]; wins=sum(x for x in net if x>0); losses=-sum(x for x in net if x<0)
    by_direction={}
    for direction in ("LONG","SHORT"):
        part=[x for x in closed if x["direction"]==direction]; vals=[x["net_r"] for x in part]
        pos=sum(x for x in vals if x>0); neg=-sum(x for x in vals if x<0)
        by_direction[direction]={"closed":len(part),"net_r":round(sum(vals),4),"avg_net_r":round(sum(vals)/len(vals),5) if vals else None,"pf":round(pos/neg,4) if neg else None}
    return {"trades":len(trades),"closed":len(closed),"open_at_window_end":len(opened),"positive_net_pct":round(100*sum(x>0 for x in net)/len(net),2) if net else None,"gross_r":round(sum(gross),4),"net_r":round(sum(net),4),"avg_net_r":round(sum(net)/len(net),5) if net else None,"pf":round(wins/losses,4) if losses else None,"tp1":sum(x["tp1"] for x in trades),"tp2":sum(x["tp2"] for x in trades),"tp3":sum(x["tp3"] for x in closed),"long":sum(x["direction"]=="LONG" for x in trades),"short":sum(x["direction"]=="SHORT" for x in trades),"by_direction":by_direction}

def main():
    now=int(datetime.now(timezone.utc).timestamp()*1000); end=now-now%b.TF["15m"]; start=end-90*86400000; start-=start%b.TF["4h"]; split=start+60*86400000; fetch_start=start-80*b.TF["4h"]
    symbols=b.SYMBOLS; ticks=b.ticks()
    try: fees,fee_diag=fee_rates(symbols)
    except Exception as exc:
        fees={s:FALLBACK_TAKER_FEE for s in symbols}
        fee_diag={"symbols_with_exchange_fee":0,"fallback_symbols":list(symbols),"fallback_taker_fee":FALLBACK_TAKER_FEE,"fetch_error":f"{type(exc).__name__}: {str(exc)[:160]}"}
    data={}; errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(b.fetch,s,tf,fetch_start,end):(s,tf) for s in symbols for tf in ("5m","15m")}
        for f in as_completed(jobs):
            key=jobs[f]
            try:data[key]=f.result()[0]
            except Exception as e:errors.append({"symbol":key[0],"tf":key[1],"error":str(e)[:160]})
    funding={}; fdiag={}
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(fetch_funding,s,start,end):s for s in symbols}
        for f in as_completed(jobs):
            s=jobs[f]
            try:funding[s],fdiag[s]=f.result()
            except Exception as e:funding[s]=[];fdiag[s]={"complete":False,"error":str(e)[:160]}
    variants={}; per_symbol={}; coverage=[]
    for s in symbols:
        r15=data.get((s,"15m"),[]); r5=data.get((s,"5m"),[])
        if not r15 or not r5:coverage.append({"symbol":s,"ok":False});continue
        coverage.append({"symbol":s,"ok":True,"15m":len(r15),"5m":len(r5)})
        indicators=(b.engine(r15),b.atr_pine(r15),b.engine(r5))
        for name,conf in (("15m_baseline",False),("15m_plus_5m_confirmation",True)):
            for slip in SLIPPAGE_BPS:
                # Simulate continuously across the full 90d so positions carry across the OOS boundary.
                all_funding=[x for x in funding[s] if start<=x["time"]<=end]
                all_trades=simulate(r15,r5,s,ticks.get(s),fees,all_funding,start,end,conf,slip,indicators)
                for period,cut in (("development_60d",split),("out_of_sample_30d",split)):
                    cohort=[t for t in all_trades if (t["entry_ts"]<cut if period=="development_60d" else t["entry_ts"]>=cut)]
                    key=f"{name}|{period}|slip_{slip}bps"; variants.setdefault(key,[]).extend(cohort)
                    per_symbol.setdefault(s,{})[key]=summarize(cohort)
    results={k:summarize(v) for k,v in variants.items()}
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"symbols":symbols,"window_days":90,"split_days":{"development":60,"oos":30},"results":results,"per_symbol_results":per_symbol,"data":{"series":len(data),"expected":len(symbols)*2,"candle_errors":errors,"coverage":coverage,"funding_complete_symbols":sum(x.get("complete",False) for x in fdiag.values()),"funding_diagnostics":fdiag,"fee_diagnostics":fee_diag},"method":{"one_position_per_symbol":True,"position_lifecycle":"Production htma_lifecycle.py semantics: 1/3 at each TP; after TP1 stop to BE; after TP2 stop to TP1; stop has priority over target on same candle; opposite confirmed 15m signal closes current position at close.","fees":"Per-symbol XT taker metadata where exposed, otherwise conservative fallback 0.06%; entry and exit charged on actual tranche notionals.","slippage":"Sensitivity at 0, 2, 5 bps adverse each side.","funding":"Historical XT funding events; positive rate costs LONG and benefits SHORT, sign reversed for SHORT. Incomplete history remains visible and invalidates full-cost conclusion.","entry":"Baseline at 15m confirmed close; confirmation version waits up to 15m for later closed 5m HTMA alignment.","stop":"Production baseline 2x ATR14; no wider-stop sweep."},"limitations":["Research only; no production files, Telegram, or orders changed.","XT funding endpoint may not cover full 90-day requested window; incomplete coverage must be treated as unresolved, not zero funding.","If fees absent from public contract metadata, fallback 0.06% taker fee is used and disclosed.","Slippage is a sensitivity assumption, not measured historical fill data.","Historical candle OHLC cannot reconstruct queue position or intrabar execution; stop-first tie handling is conservative.","The account-wide maximum of eight simultaneous positions and cross-symbol priority rules are not modeled; only one open position per symbol is enforced."]}
    with open("htma_costed_lifecycle_validation.json","w") as f:json.dump(report,f,indent=2)
    lines=["# HTMA Costed Lifecycle Validation","",f"Generated UTC: {report['generated_at']}","","| Variant | Period | Slippage | Entries | Closed | Open | Net R | Avg net R | PF | Positive % | TP1 | TP2 | TP3 | LONG | SHORT |","|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for k,m in results.items():
        name,period,slip=k.split("|");lines.append(f"| {name} | {period} | {slip} | {m['trades']} | {m['closed']} | {m['open_at_window_end']} | {m['net_r']} | {m['avg_net_r']} | {m['pf']} | {m.get('positive_net_pct')} | {m['tp1']} | {m['tp2']} | {m['tp3']} | {m['long']} | {m['short']} |")
    lines+=["","## Data quality","",f"- Candle series: {len(data)}/{len(symbols)*2}; candle errors: {len(errors)}",f"- Funding complete: {report['data']['funding_complete_symbols']}/{len(symbols)}",f"- Fees from exchange metadata: {fee_diag['symbols_with_exchange_fee']}/{len(symbols)}; fallback applied to {len(fee_diag['fallback_symbols'])} symbols.","","## Method",""]+["- "+v for v in report["method"].values()]+["","## Limitations",""]+["- "+v for v in report["limitations"]]
    open("htma_costed_lifecycle_validation.md","w").write("\n".join(lines)+"\n")
    print("[DONE] costed lifecycle validation complete")
if __name__=="__main__":main()
