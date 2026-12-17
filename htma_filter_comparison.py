#!/usr/bin/env python3
"""Isolated research: compare HTMA baseline, ADX(14)>=20, 4h alignment, and both.
Never sends Telegram messages or places orders."""
import csv,gzip,json
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor,as_completed
import htma_historical_backtest as b

def adx_wilder(rows,n=14):
    size=len(rows); out=[None]*size
    if size<2*n: return out
    tr=[0.0]*size; pdm=[0.0]*size; mdm=[0.0]*size
    for i in range(1,size):
        up=rows[i]["high"]-rows[i-1]["high"]; down=rows[i-1]["low"]-rows[i]["low"]
        pdm[i]=up if up>down and up>0 else 0.0
        mdm[i]=down if down>up and down>0 else 0.0
        tr[i]=max(rows[i]["high"]-rows[i]["low"],abs(rows[i]["high"]-rows[i-1]["close"]),abs(rows[i]["low"]-rows[i-1]["close"]))
    ts=sum(tr[1:n+1]); ps=sum(pdm[1:n+1]); ms=sum(mdm[1:n+1]); dx=[None]*size
    for i in range(n,size):
        if i>n:
            ts=ts-ts/n+tr[i]; ps=ps-ps/n+pdm[i]; ms=ms-ms/n+mdm[i]
        pdi=100*ps/ts if ts else 0; mdi=100*ms/ts if ts else 0
        dx[i]=100*abs(pdi-mdi)/(pdi+mdi) if pdi+mdi else 0
    first=2*n-1
    seed=[x for x in dx[n:first+1] if x is not None]
    if len(seed)==n:
        cur=sum(seed)/n; out[first]=cur
        for i in range(first+1,size):
            cur=(cur*(n-1)+dx[i])/n; out[i]=cur
    return out

def htf_gate(ltf,htf,ma,fa,ltf_ms,htf_ms):
    out=[0]*len(ltf); j=-1
    for i,row in enumerate(ltf):
        close=row["time"]+ltf_ms
        while j+1<len(htf) and htf[j+1]["time"]+htf_ms<=close: j+=1
        if j>=0:
            out[i]=1 if ma[j]>fa[j] else (-1 if ma[j]<fa[j] else 0)
    return out

def simulate(rows,ma,fa,atr,tick,start,end,step,gate=None):
    trades=[]; state=None
    si=next((i for i,r in enumerate(rows) if r["time"]+step>=start),len(rows))
    ei=next((i for i,r in enumerate(rows) if r["time"]+step>=end),len(rows))
    for i in range(max(si,1),ei):
        if i<b.WARM or atr[i] is None: continue
        r=rows[i]; up=ma[i]>fa[i] and ma[i-1]<=fa[i-1]; dn=ma[i]<fa[i] and ma[i-1]>=fa[i-1]; closed=False
        if state and i>state["signal_i"]:
            long=state["dir"]==1
            if not state["tp1"] and (r["high"]>=state["t1"] if long else r["low"]<=state["t1"]): state["tp1"]=True
            if not state["tp2"] and (r["high"]>=state["t2"] if long else r["low"]<=state["t2"]): state["tp2"]=True
            tp3=r["high"]>=state["t3"] if long else r["low"]<=state["t3"]
            sl=r["close"]<state["sl"] if long else r["close"]>state["sl"]
            if tp3 or sl:
                px=state["t3"] if tp3 else r["close"]
                state.update(exit_reason="TP3" if tp3 else "SL_CLOSE",terminal_r=state["dir"]*(px-state["entry"])/state["risk"])
                trades.append(state); state=None; closed=True
        ol=bool(state and state["dir"]==1); os=bool(state and state["dir"]==-1)
        entry=b.rtick(r["close"],tick); dist=atr[i]*b.STOP_ATR
        sl_l=b.rtick(entry-dist,tick); sl_s=b.rtick(entry+dist,tick); rl=abs(entry-sl_l); rs=abs(sl_s-entry)
        t1l,t2l,t3l=[b.rtick(entry+rl*k,tick) for k in (1,2,3)]
        t1s,t2s,t3s=[b.rtick(entry-rs*k,tick) for k in (1,2,3)]
        allow_l=gate is None or gate[i] in (1,2); allow_s=gate is None or gate[i] in (-1,2,-2)
        nl=up and allow_l and not ol and not(closed and trades[-1]["dir"]==1) and sl_l>0 and rl>(tick or 0) and t3l>entry
        ns=dn and allow_s and not os and not(closed and trades[-1]["dir"]==-1) and sl_s>0 and rs>(tick or 0) and 0<t3s<entry
        if (nl and os) or (ns and ol):
            old=state; old.update(exit_reason="REVERSE",terminal_r=old["dir"]*(r["close"]-old["entry"])/old["risk"]); trades.append(old); state=None
        if nl or ns:
            d=1 if nl else -1; risk=rl if nl else rs; sl=sl_l if nl else sl_s
            t1,t2,t3=(t1l,t2l,t3l) if nl else (t1s,t2s,t3s)
            state={"symbol":r["symbol"],"dir":d,"entry_time":r["time"]+step,"entry":entry,"risk":risk,"sl":sl,
                   "t1":t1,"t2":t2,"t3":t3,"signal_i":i,"tp1":False,"tp2":False,"terminal_r":None,"exit_reason":"OPEN"}
    if state: trades.append(state)
    return trades

def metrics(trades):
    return b.summary(trades)

def main():
    now=int(datetime.now(timezone.utc).timestamp()*1000); end=now-now%b.TF["1h"]
    start=end-b.DAYS*86400000; start-=start%b.TF["4h"]; split=start+60*86400000; fetch_start=start-80*b.TF["4h"]
    ticks=b.ticks(); data={}; errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        fs={pool.submit(b.fetch,s,tf,fetch_start,end):(s,tf) for s in b.SYMBOLS for tf in ("1h","4h")}
        for f in as_completed(fs):
            key=fs[f]
            try: data[key]=f.result()[0]
            except Exception as e: errors.append({"symbol":key[0],"tf":key[1],"error":type(e).__name__,"detail":str(e)[:120]})
    names=("baseline","adx14_min20","htf4h_alignment","adx14_plus_htf4h"); alltr={x:{"development_60d":[],"out_of_sample_30d":[]} for x in names}; coverage=[]
    with gzip.open("htma_filter_comparison_ohlcv.csv.gz","wt",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["symbol","tf","time","open","high","low","close","volume"])
        for (s,tf),rs in sorted(data.items()):
            for r in rs: w.writerow([s,tf,r["time"],r["open"],r["high"],r["low"],r["close"],r["volume"]])
    for s in b.SYMBOLS:
        rows=data.get((s,"1h"),[]); hrs=data.get((s,"4h"),[])
        if not rows or not hrs: coverage.append({"symbol":s,"ok":False}); continue
        ma,fa=b.engine(rows); atr=b.atr_pine(rows); hm,hf=b.engine(hrs); adx=adx_wilder(rows,14)
        hg=htf_gate(rows,hrs,hm,hf,b.TF["1h"],b.TF["4h"])
        ag=[2 if x is not None and x>=20 else 0 for x in adx]
        cg=[2 if ag[i] and hg[i]==1 else (-2 if ag[i] and hg[i]==-1 else 0) for i in range(len(rows))]
        gates={"baseline":None,"adx14_min20":ag,"htf4h_alignment":hg,"adx14_plus_htf4h":cg}
        coverage.append({"symbol":s,"ok":True,"candles_1h":sum(start<=x["time"]<end for x in rows),"candles_4h":sum(start<=x["time"]<end for x in hrs)})
        for period,a,z in (("development_60d",start,split),("out_of_sample_30d",split,end)):
            for name,g in gates.items(): alltr[name][period].extend(simulate(rows,ma,fa,atr,ticks.get(s),a,z,b.TF["1h"],g))
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"symbols":b.SYMBOLS,"lookback_days":b.DAYS,
      "timeframe":"1h","filters":{"baseline":"unchanged Pine HTMA defaults","adx14_min20":"Wilder ADX(14) >= 20 at confirmed 1h close",
      "htf4h_alignment":"long only if latest fully closed 4h HTMA bullish; short only if bearish",
      "adx14_plus_htf4h":"both conditions required"},"data":{"series_fetched":len(data),"expected":len(b.SYMBOLS)*2,"errors":errors,"symbols_with_both_tf":sum(x["ok"] for x in coverage),"coverage":coverage},
      "results":{name:{period:metrics(trades) for period,trades in periods.items()} for name,periods in alltr.items()},
      "limitations":["Research-only; no Telegram messages, live signals, or exchange orders.","HTF data is aligned only when the 4h candle close is <= the 1h signal close; no lookahead.","Base HTMA, ATR(14), 2x ATR stop, target ladder and exit rules are unchanged.","TP1/TP2 partial quantities are unspecified; terminal R describes remaining position only.","Fees, slippage and funding excluded; gross results are not net live performance."]}
    with open("htma_filter_comparison.json","w") as f: json.dump(report,f,indent=2)
    lines=["# HTMA 1H ADX / 4H Filter Comparison","",f"- Generated UTC: {report['generated_at']}",f"- Symbols: {len(b.SYMBOLS)}; lookback: {b.DAYS} days","","| Variant | Period | Entries | Closed | Positive R % | Avg R | PF | TP3 | SL-close | Reverse |","|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name,periods in report["results"].items():
        for period,m in periods.items(): lines.append(f"| {name} | {period} | {m['entries']} | {m['closed']} | {m['positive_terminal_r_pct']} | {m['avg_terminal_r']} | {m['profit_factor_terminal_r']} | {m['tp3_exits']} | {m['stop_close_exits']} | {m['reverse_exits']} |")
    lines += ["","## Interpretation limits"]+["- "+x for x in report["limitations"]]
    open("htma_filter_comparison.md","w").write("\n".join(lines)+"\n")
    print("[DONE] HTMA ADX/4H comparison complete")
if __name__=="__main__": main()
