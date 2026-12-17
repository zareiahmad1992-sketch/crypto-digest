#!/usr/bin/env python3
"""Isolated HTMA 15m vs 5m confirmation and wider-stop comparison.
No production imports beyond indicator/data primitives; no Telegram or orders."""
import csv,gzip,json
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor,as_completed
import htma_historical_backtest as b

def simulate_variant(rows15,ma15,fa15,atr15,rows5,ma5,fa5,tick,start,end,stop_mult,confirm5):
    trades=[]; state=None; j=0
    # Signal candle is confirmed at its close. 5m confirmation must be a later
    # fully closed candle, never the 5m candle embedded in the signal 15m bar.
    for i,r15 in enumerate(rows15):
        close15=r15["time"]+b.TF["15m"]
        if close15<start or close15>=end or i<b.WARM or atr15[i] is None: continue
        up=ma15[i]>fa15[i] and ma15[i-1]<=fa15[i-1]
        dn=ma15[i]<fa15[i] and ma15[i-1]>=fa15[i-1]
        if not (up or dn): continue
        direction=1 if up else -1
        entry_time=close15
        if confirm5:
            found=False
            while j<len(rows5) and rows5[j]["time"]+b.TF["5m"]<=close15: j+=1
            k=j
            while k<len(rows5) and rows5[k]["time"]+b.TF["5m"]<end:
                # Wait at most 3 5m candles (15 minutes) for alignment.
                if rows5[k]["time"]+b.TF["5m"]>close15 and ma5[k] is not None:
                    aligned=(ma5[k]>fa5[k]) if direction==1 else (ma5[k]<fa5[k])
                    if aligned:
                        entry_time=rows5[k]["time"]+b.TF["5m"]
                        entry=b.rtick(rows5[k]["close"],tick); found=True; break
                if rows5[k]["time"]+b.TF["5m"]>close15+15*b.TF["5m"]: break
                k+=1
            if not found: continue
        else:
            entry=b.rtick(r15["close"],tick)
        risk_dist=atr15[i]*b.STOP_ATR*stop_mult/2.0
        if risk_dist<=0: continue
        sl=b.rtick(entry-risk_dist if direction==1 else entry+risk_dist,tick)
        risk=abs(entry-sl)
        if risk<=0: continue
        targets=[b.rtick(entry+direction*risk*x,tick) for x in (1,2,3)]
        # Evaluate all variants on the same 5m exit stream for fair comparison.
        state={"symbol":r15["symbol"],"dir":direction,"signal_close":close15,
          "entry_time":entry_time,"entry":entry,"risk":risk,"sl":sl,
          "tp1":targets[0],"tp2":targets[1],"tp3":targets[2],
          "tp1_hit":False,"tp2_hit":False,"exit_reason":"OPEN","terminal_r":None}
        k=0
        while k<len(rows5) and rows5[k]["time"]+b.TF["5m"]<=entry_time: k+=1
        for x in range(k,len(rows5)):
            bar=rows5[x]; bar_close=bar["time"]+b.TF["5m"]
            if bar_close>=end: break
            long=direction==1
            if not state["tp1_hit"] and (bar["high"]>=state["tp1"] if long else bar["low"]<=state["tp1"]): state["tp1_hit"]=True
            if not state["tp2_hit"] and (bar["high"]>=state["tp2"] if long else bar["low"]<=state["tp2"]): state["tp2_hit"]=True
            hit3=bar["high"]>=state["tp3"] if long else bar["low"]<=state["tp3"]
            hit_sl=bar["close"]<sl if long else bar["close"]>sl
            if hit3 or hit_sl:
                px=state["tp3"] if hit3 else bar["close"]
                state.update(exit_reason="TP3" if hit3 else "SL_CLOSE",
                  exit_time=bar_close,exit_price=px,
                  terminal_r=direction*(px-entry)/risk)
                break
        trades.append(state)
    return trades

def metrics(trades):
    closed=[x for x in trades if x["terminal_r"] is not None]
    rs=[x["terminal_r"] for x in closed]; wins=[x for x in rs if x>0]; losses=[x for x in rs if x<0]
    return {"entries":len(trades),"closed":len(closed),"open":len(trades)-len(closed),
      "positive_R_pct":round(100*len(wins)/len(rs),2) if rs else None,
      "avg_terminal_R":round(sum(rs)/len(rs),5) if rs else None,
      "profit_factor":round(sum(wins)/abs(sum(losses)),5) if losses else None,
      "net_terminal_R":round(sum(rs),5),
      "tp1_touches":sum(x["tp1_hit"] for x in trades),
      "tp2_touches":sum(x["tp2_hit"] for x in trades),
      "tp3_exits":sum(x["exit_reason"]=="TP3" for x in closed),
      "sl_close_exits":sum(x["exit_reason"]=="SL_CLOSE" for x in closed),
      "long":sum(x["dir"]==1 for x in trades),"short":sum(x["dir"]==-1 for x in trades)}

def main():
    now=int(datetime.now(timezone.utc).timestamp()*1000); end=now-now%b.TF["15m"]
    start=end-90*86400000; start-=start%b.TF["4h"]; split=start+60*86400000
    fetch_start=start-80*b.TF["4h"]; tick=b.ticks(); data={}; errors=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs={pool.submit(b.fetch,s,tf,fetch_start,end):(s,tf) for s in b.SYMBOLS for tf in ("5m","15m")}
        for f in as_completed(jobs):
            key=jobs[f]
            try: data[key]=f.result()[0]
            except Exception as e: errors.append({"symbol":key[0],"tf":key[1],"error":type(e).__name__,"detail":str(e)[:120]})
    variants={"A_15m_current_2xATR":(2.0,False),"B_15m_plus_5m_confirmation_2xATR":(2.0,True),
      "C_15m_wider_3xATR":(3.0,False),"D_5m_confirmation_plus_3xATR":(3.0,True)}
    results={v:{} for v in variants}; coverage=[]
    with gzip.open("htma_5m_15m_comparison_ohlcv.csv.gz","wt",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(["symbol","tf","time_ms","open","high","low","close","volume"])
        for (s,tf),rs in sorted(data.items()):
            for r in rs:w.writerow([s,tf,r["time"],r["open"],r["high"],r["low"],r["close"],r["volume"]])
    for s in b.SYMBOLS:
        r15=data.get((s,"15m"),[]);r5=data.get((s,"5m"),[])
        if not r15 or not r5:coverage.append({"symbol":s,"ok":False});continue
        m15,f15=b.engine(r15);a15=b.atr_pine(r15);m5,f5=b.engine(r5)
        coverage.append({"symbol":s,"ok":True,"15m_candles":sum(start<=x["time"]<end for x in r15),
          "5m_candles":sum(start<=x["time"]<end for x in r5)})
        for period,a,z in (("development_60d",start,split),("out_of_sample_30d",split,end)):
            for name,(mult,confirm) in variants.items():
                results[name].setdefault(period,[]).extend(simulate_variant(r15,m15,f15,a15,r5,m5,f5,tick.get(s),a,z,mult,confirm))
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"symbols":b.SYMBOLS,
      "lookback_days":90,"evaluation":{"start_ms":start,"split_ms":split,"end_ms_exclusive":end},
      "method":{"signal":"unchanged HTMA crossover on closed 15m candle","5m_confirmation":"wait for a later fully closed 5m candle, max 15 minutes, whose HTMA direction agrees; enter at that 5m close",
       "stop":"2x ATR(14) baseline; wider stop is 1.5x baseline = 3x ATR(14), with position size scaled down to keep dollar risk constant",
       "exits":"All variants evaluated on the same 5m OHLC stream; close-based SL and intrabar TP1/TP2/TP3 touches",
       "risk":"Terminal R normalized by each variant's own stop distance; constant account risk requires size inversely proportional to stop distance"},
      "data":{"series_fetched":len(data),"series_expected":len(b.SYMBOLS)*2,"symbols_with_both":sum(x["ok"] for x in coverage),"errors":errors,"coverage":coverage},
      "results":{name:{period:metrics(trades) for period,trades in periods.items()} for name,periods in results.items()},
      "limitations":["Research-only: no production changes, Telegram messages or exchange orders.",
       "TP1/TP2 partial close quantities are unspecified; terminal R describes the remaining position only.",
       "Fees, slippage and funding are excluded; 5m execution may be more sensitive to them.",
       "The HTMA engine is evaluated independently on each timeframe; this is a research proxy, not a verified TradingView alert replica.",
       "Wider stop keeps dollar risk constant by reducing position size to 2/3; no account-level sizing constraints modeled.",
       "If TP3 and SL both occur in the same 5m candle, TP3 precedence follows the original research simulator."]}
    with open("htma_5m_stop_comparison.json","w") as f:json.dump(report,f,indent=2)
    lines=["# HTMA 15m / 5m Confirmation and Stop Comparison","",f"- Generated UTC: {report['generated_at']}",
      "- 29 symbols; 60-day development + 30-day out-of-sample.","",
      "| Variant | Period | Entries | Closed | Positive R % | Avg R | PF | Net R | TP1 | TP2 | TP3 | SL |",
      "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name,periods in report["results"].items():
      for period,m in periods.items():lines.append(f"| {name} | {period} | {m['entries']} | {m['closed']} | {m['positive_R_pct']} | {m['avg_terminal_R']} | {m['profit_factor']} | {m['net_terminal_R']} | {m['tp1_touches']} | {m['tp2_touches']} | {m['tp3_exits']} | {m['sl_close_exits']} |")
    lines += ["","## Method and limitations"]+["- "+v for v in report["limitations"]]
    open("htma_5m_stop_comparison.md","w").write("\n".join(lines)+"\n")
    print("[DONE] HTMA 5m confirmation / wider stop comparison complete")
if __name__=="__main__":main()
