#!/usr/bin/env python3
"""Research-only Pine v6 reproduction of MarkitTick HTMA defaults on XT USDT-M."""
import csv, gzip, json, math, os, threading, time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import requests

API="https://fapi.xt.com"
DAYS=int(os.getenv("HTMA_LOOKBACK_DAYS","90"))
SYMBOLS=["btc_usdt","eth_usdt","bnb_usdt","xrp_usdt","sol_usdt","ada_usdt","doge_usdt","trx_usdt","link_usdt","avax_usdt","ltc_usdt","bch_usdt","dot_usdt","uni_usdt","aave_usdt","etc_usdt","xlm_usdt","hbar_usdt","atom_usdt","near_usdt","apt_usdt","arb_usdt","op_usdt","inj_usdt","sui_usdt","fil_usdt","icp_usdt","render_usdt","stx_usdt"]
TF={"5m":300000,"15m":900000,"1h":3600000,"4h":14400000}
FAST,SLOW,ATR_LEN,STOP_ATR,WARM=0.5,0.05,14,2.0,50
LOCK=threading.Lock(); LAST=0.0

def get_json(path,params):
    global LAST
    for attempt in range(6):
        with LOCK:
            wait=0.11-(time.monotonic()-LAST)
            if wait>0: time.sleep(wait)
            LAST=time.monotonic()
        try:
            r=requests.get(API+path,params=params,timeout=30)
            if r.status_code==429:
                time.sleep(min(2**attempt,20)); continue
            r.raise_for_status(); p=r.json()
            if not isinstance(p,dict) or p.get("returnCode")!=0: raise RuntimeError("XT nonzero returnCode")
            return p.get("result")
        except (requests.RequestException,ValueError,RuntimeError):
            if attempt==5: raise
            time.sleep(min(.5*(attempt+1),5))
    raise RuntimeError("XT retries exhausted")

def ms(v):
    v=int(v); return v*1000 if v<10**11 else v

def fetch(symbol,tf,start,end):
    step=TF[tf]; cur=start-start%step; finish=end-end%step; span=1499*step
    found={}; pages=0
    while cur<finish:
        stop=min(finish,cur+span)
        result=get_json("/future/market/v1/public/q/kline",{"symbol":symbol,"interval":tf,"startTime":cur,"endTime":stop,"limit":1500})
        if not isinstance(result,list): raise RuntimeError("invalid kline result")
        pages+=1
        for x in result:
            try:
                t=ms(x["t"]); o,h,l,c=(float(x[k]) for k in ("o","h","l","c")); v=float(x.get("a",x.get("v",0)) or 0)
                if cur<=t<stop and t%step==0 and all(math.isfinite(z) for z in (o,h,l,c,v)) and l>0 and h>=max(o,c) and l<=min(o,c):
                    found[t]={"time":t,"open":o,"high":h,"low":l,"close":c,"volume":v,"symbol":symbol}
            except (KeyError,TypeError,ValueError): pass
        cur=stop
    return [found[k] for k in sorted(found)],{"pages":pages,"candles":len(found)}

def ticks():
    result=get_json("/future/market/v3/public/symbol/list",{})
    out={}
    if isinstance(result,list):
        items=result
    elif isinstance(result,dict):
        items=[]
        for key,value in result.items():
            if isinstance(value,dict):
                item=dict(value); item.setdefault("symbol",key); items.append(item)
            elif isinstance(value,list):
                items.extend(value)
    else:
        items=[]
    for x in items:
        try:
            symbol=str(x["symbol"]).lower()
            tick=float(x.get("minStepPrice") or 0)
            if tick<=0:
                precision=int(x["pricePrecision"])
                tick=10.0**(-precision)
            if tick>0 and math.isfinite(tick):
                out[symbol]=tick
        except (KeyError,TypeError,ValueError,OverflowError):
            pass
    return out

def rtick(v,tick):
    if not tick or tick<=0: return float(v)
    q=Decimal(str(tick))
    return float((Decimal(str(v))/q).quantize(Decimal("1"),rounding=ROUND_HALF_UP)*q)

def nz(a,i,default=0.0):
    return default if i<0 or a[i] is None else a[i]

def atr_pine(rows,n=14):
    out=[None]*len(rows); seed=[]; cur=None; prev=None
    for i,r in enumerate(rows):
        h,l,c=r["high"],r["low"],r["close"]
        tr=h-l if prev is None else max(h-l,abs(h-prev),abs(l-prev)); prev=c
        if cur is None:
            seed.append(tr)
            if len(seed)==n: cur=sum(seed)/n; out[i]=cur
        else: cur=(cur*(n-1)+tr)/n; out[i]=cur
    return out

def engine(rows):
    n=len(rows); px=[(r["high"]+r["low"])/2 for r in rows]
    sm=[0.0]*n; dt=[0.0]*n; q1=[0.0]*n; i1=[0.0]*n
    i2=[0.0]*n; q2=[0.0]*n; re=[0.0]*n; im=[0.0]*n
    ph=[0.0]*n; per=[0.0]*n; ma=[0.0]*n; fa=[0.0]*n
    for i in range(n):
        cf=.075*nz(per,i-1)+.54
        sm[i]=(4*px[i]+3*nz(px,i-1)+2*nz(px,i-2)+nz(px,i-3))/10
        dt[i]=(.0962*sm[i]+.5769*nz(sm,i-2)-.5769*nz(sm,i-4)-.0962*nz(sm,i-6))*cf
        q1[i]=(.0962*dt[i]+.5769*nz(dt,i-2)-.5769*nz(dt,i-4)-.0962*nz(dt,i-6))*cf
        i1[i]=nz(dt,i-3)
        ji=(.0962*i1[i]+.5769*nz(i1,i-2)-.5769*nz(i1,i-4)-.0962*nz(i1,i-6))*cf
        jq=(.0962*q1[i]+.5769*nz(q1,i-2)-.5769*nz(q1,i-4)-.0962*nz(q1,i-6))*cf
        i2[i]=.2*(i1[i]-jq)+.8*nz(i2,i-1)
        q2[i]=.2*(q1[i]+ji)+.8*nz(q2,i-1)
        re0=i2[i]*nz(i2,i-1)+q2[i]*nz(q2,i-1)
        im0=i2[i]*nz(q2,i-1)-q2[i]*nz(i2,i-1)
        re[i]=.2*re0+.8*nz(re,i-1); im[i]=.2*im0+.8*nz(im,i-1)
        p1=nz(per,i-1)
        raw=360/math.degrees(math.atan(im[i]/re[i])) if im[i]!=0 and re[i]!=0 else p1
        cl=max(min(raw,1.5*p1),.67*p1)
        per[i]=.2*max(min(cl,50),6)+.8*p1
        ph[i]=math.degrees(math.atan(q1[i]/i1[i])) if i1[i]!=0 else nz(ph,i-1)
        dp=max(nz(ph,i-1)-ph[i],1.0); alpha=max(FAST/dp,SLOW)
        ma[i]=alpha*px[i]+(1-alpha)*nz(ma,i-1,px[i])
        fa[i]=.5*alpha*ma[i]+(1-.5*alpha)*nz(fa,i-1,px[i])
    return ma,fa

def simulate(rows,ma,fa,atr,tick,start,end,step):
    trades=[]; state=None; counts=defaultdict(int)
    si=next((i for i,r in enumerate(rows) if r["time"]+step>=start),len(rows))
    ei=next((i for i,r in enumerate(rows) if r["time"]+step>=end),len(rows))
    for i in range(max(si,1),ei):
        if i<WARM or atr[i] is None: continue
        r=rows[i]; up=ma[i]>fa[i] and ma[i-1]<=fa[i-1]; dn=ma[i]<fa[i] and ma[i-1]>=fa[i-1]
        closed=False
        if state and i>state["signal_i"]:
            long=state["dir"]==1
            if not state["tp1"] and (r["high"]>=state["tp1_px"] if long else r["low"]<=state["tp1_px"]):
                state["tp1"]=True; counts["tp1"]+=1
            if not state["tp2"] and (r["high"]>=state["tp2_px"] if long else r["low"]<=state["tp2_px"]):
                state["tp2"]=True; counts["tp2"]+=1
            tp3=r["high"]>=state["tp3_px"] if long else r["low"]<=state["tp3_px"]
            sl=r["close"]<state["sl"] if long else r["close"]>state["sl"]
            if tp3 or sl:
                reason="TP3" if tp3 else "SL_CLOSE"; price=state["tp3_px"] if tp3 else r["close"]
                state.update(exit_reason=reason,exit_price=price,exit_time=r["time"]+step,
                             terminal_r=state["dir"]*(price-state["entry"])/state["risk"])
                trades.append(state); counts[reason]+=1; state=None; closed=True
        open_l=bool(state and state["dir"]==1); open_s=bool(state and state["dir"]==-1)
        entry=rtick(r["close"],tick); rd=atr[i]*STOP_ATR
        sl_l=rtick(entry-rd,tick); sl_s=rtick(entry+rd,tick)
        rl,rs=abs(entry-sl_l),abs(sl_s-entry)
        t1l,t2l,t3l=[rtick(entry+rl*k,tick) for k in (1,2,3)]
        t1s,t2s,t3s=[rtick(entry-rs*k,tick) for k in (1,2,3)]
        ok_l=sl_l>0 and rl>(tick or 0) and t3l>entry
        ok_s=sl_s>0 and rs>(tick or 0) and t3s>0 and t3s<entry
        nl=up and not open_l and not (closed and trades[-1]["dir"]==1) and ok_l
        ns=dn and not open_s and not (closed and trades[-1]["dir"]==-1) and ok_s
        reverse=(nl and open_s) or (ns and open_l)
        if reverse and state:
            p=r["close"]; old=state
            old.update(exit_reason="REVERSE",exit_price=p,exit_time=r["time"]+step,
                       terminal_r=old["dir"]*(p-old["entry"])/old["risk"])
            trades.append(old); counts["REVERSE"]+=1; state=None
        if nl or ns:
            d=1 if nl else -1; sl=sl_l if nl else sl_s; risk=rl if nl else rs
            t1,t2,t3=(t1l,t2l,t3l) if nl else (t1s,t2s,t3s)
            if risk>0 and sl>0:
                state={"symbol":r["symbol"],"dir":d,"entry_time":r["time"]+step,"entry":entry,
                       "risk":risk,"atr":atr[i],"sl":sl,"tp1_px":t1,"tp2_px":t2,"tp3_px":t3,
                       "signal_i":i,"tp1":False,"tp2":False,"exit_reason":"OPEN_AT_WINDOW_END",
                       "terminal_r":None}
                counts["entries"]+=1; counts["long" if nl else "short"]+=1
    if state:
        counts["open"]+=1; trades.append(state)
    return trades,counts

def summary(trades):
    closed=[x for x in trades if x["terminal_r"] is not None]
    rs=[x["terminal_r"] for x in closed]; wins=[x for x in rs if x>0]; losses=[x for x in rs if x<0]
    return {"entries":len(trades),"closed":len(closed),"open_at_window_end":len(trades)-len(closed),
            "long":sum(x["dir"]==1 for x in trades),"short":sum(x["dir"]==-1 for x in trades),
            "tp1_touches":sum(x["tp1"] for x in trades),"tp2_touches":sum(x["tp2"] for x in trades),
            "tp3_exits":sum(x["exit_reason"]=="TP3" for x in trades),
            "stop_close_exits":sum(x["exit_reason"]=="SL_CLOSE" for x in trades),
            "reverse_exits":sum(x["exit_reason"]=="REVERSE" for x in trades),
            "positive_terminal_r_pct":round(100*len(wins)/len(rs),2) if rs else None,
            "avg_terminal_r":round(sum(rs)/len(rs),5) if rs else None,
            "profit_factor_terminal_r":round(sum(wins)/abs(sum(losses)),5) if losses else None,
            "terminal_r_total":round(sum(rs),5),
            "caveat":"TP1/TP2 partial quantities are unspecified; terminal R is for remaining position only, before fees/slippage/funding."}

def main():
    now=int(datetime.now(timezone.utc).timestamp()*1000)
    end=now-now%min(TF.values()); start=end-DAYS*86400000; start-=start%TF["4h"]
    split=start+60*86400000; fetch_start=start-80*TF["4h"]
    tick=ticks(); data={}; pages={}; errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(fetch,s,tf,fetch_start,end):(s,tf) for s in SYMBOLS for tf in TF}
        for f in as_completed(jobs):
            s,tf=jobs[f]
            try:
                data[(s,tf)],pages[f"{s}:{tf}"]=f.result()
                print(f"[DATA] {s} {tf}: {len(data[(s,tf)])} candles")
            except Exception as e:
                errors.append({"symbol":s,"timeframe":tf,"error":type(e).__name__,"detail":str(e)[:160]})
                print(f"[ERROR] {s} {tf}: {type(e).__name__}")
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"source":"XT USDT-M public futures kline",
            "lookback_days":DAYS,"symbols":SYMBOLS,"evaluation":{"start_ms":start,"split_ms":split,"end_ms_exclusive":end},
            "pine_defaults":{"fast_limit":FAST,"slow_limit":SLOW,"HTF_filter":False,"ADX_filter":False,
             "smoothing":"None","ATR_length":ATR_LEN,"stop_ATR":STOP_ATR,"targets_R":[1,2,3],
             "signal":"closed-bar HTMA/Signal crossover; entry at signal close",
             "stop":"bar-close beyond SL","targets":"intrabar touch; TP3 closes remaining position",
             "reverse":"opposite confirmed cross closes at close and opens opposite side"},
            "data":{"series_fetched":len(data),"series_expected":len(SYMBOLS)*len(TF),"fetch_errors":errors,
                    "pages":pages,"tick_sizes_found":len(tick)},
            "timeframes":{},"trades":{},"limitations":[
             "5m, 15m, 1h and 4h are fetched independently from XT; no timeframe is synthesized.",
             "Pine TP1/TP2 partial-close sizes are unspecified; actual total PnL cannot be inferred.",
             "Terminal R covers only the remaining position closed at TP3, SL close, or reversal.",
             "Fees, slippage, funding and actual fill mechanics are excluded.",
             "When TP3 and SL are both touched in one OHLC candle, TP3 takes precedence as in the Pine execution order.",
             "Default HTF and ADX filters are disabled; no optimization or live integration is performed."]}
    with gzip.open("htma_raw_ohlcv.csv.gz","wt",newline="",encoding="utf-8") as f:
        w=csv.writer(f); w.writerow(["symbol","timeframe","time_ms","open","high","low","close","volume"])
        for (s,tf),rows in sorted(data.items()):
            for r in rows: w.writerow([s,tf,r["time"],r["open"],r["high"],r["low"],r["close"],r["volume"]])
    for tf,step in TF.items():
        per_trades={}; cov=[]
        for s in SYMBOLS:
            rows=data.get((s,tf),[])
            if not rows:
                cov.append({"symbol":s,"status":"no_data","candles":0}); continue
            ma,fa=engine(rows); av=atr_pine(rows)
            expected=(end-start)//step; actual=sum(start<=r["time"]<end for r in rows)
            cov.append({"symbol":s,"status":"ok","candles_in_eval":actual,"expected":expected,
                        "coverage_pct":round(100*actual/expected,2) if expected else None,
                        "missing":max(0,expected-actual),"tick_size":tick.get(s)})
            for period,a,b in (("development_60d",start,split),("out_of_sample_30d",split,end)):
                tr,_=simulate(rows,ma,fa,av,tick.get(s),a,b,step)
                for x in tr: x["period"]=period
                per_trades.setdefault(period,[]).extend(tr)
        report["timeframes"][tf]={"coverage":cov,"results":{p:summary(t) for p,t in per_trades.items()}}
        report["trades"][tf]=per_trades
    with open("htma_markittick_report.json","w",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2)
    lines=["# HTMA MarkitTick — XT Historical Backtest","",
      f"- Generated UTC: {report['generated_at']}",f"- Symbols: {len(SYMBOLS)}; window: {DAYS} days",
      "- Pine v6 defaults reproduced; no parameter tuning.","",
      "| TF | Period | Entries | Closed | Positive R % | Avg R | PF | TP1 | TP2 | TP3 | SL | Reverse |",
      "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for tf in TF:
        for p,m in report["timeframes"][tf]["results"].items():
            lines.append(f"| {tf} | {p} | {m['entries']} | {m['closed']} | {m['positive_terminal_r_pct']} | {m['avg_terminal_r']} | {m['profit_factor_terminal_r']} | {m['tp1_touches']} | {m['tp2_touches']} | {m['tp3_exits']} | {m['stop_close_exits']} | {m['reverse_exits']} |")
    lines += ["","## Coverage","",
      "| TF | Symbols with data | Requested |","|---|---:|---:|"]
    for tf in TF:
        good=sum(x["status"]=="ok" for x in report["timeframes"][tf]["coverage"])
        lines.append(f"| {tf} | {good} | {len(SYMBOLS)} |")
    lines += ["","## Important interpretation limits","",
      "- TP1/TP2 partial-close quantities are not specified in the source. Terminal R measures only the remaining position.",
      "- Fees, slippage and funding are excluded; these are gross research results, not net trading returns.",
      "- 5m candles are independently fetched from XT, not derived from 15m.",
      "- No orders, Telegram messages, production strategy edits or parameter optimization."]
    with open("htma_markittick_report.md","w",encoding="utf-8") as f: f.write("\n".join(lines)+"\n")
    print("[DONE] HTMA report and raw candle archive written")

if __name__=="__main__": main()
