#!/usr/bin/env python3
"""Research-only 5m indicator confirmation for 1h HTMA signals. Never sends Telegram."""
from __future__ import annotations
import json, math, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from htma_lifecycle import UNIVERSE
from htma_markittick import KLINE, INTERVAL_MS, _get_json, calculate, parse_candles, fetch_contract_symbols, normalize_contract_symbol
from htma_oos_replay import parse_page, fetch_range, validate_history, iso, new_position, advance, grouped

STEP_1H=INTERVAL_MS["1h"]; STEP_5M=INTERVAL_MS["5m"]
DAYS=180; BARS_1H=DAYS*24; BARS_5M=DAYS*288; LIMIT=1500
FEE=.0005; SLIP=.0003; EQUITY=200.; RISK=.01
VARIANTS={
 "baseline_1h_only": "none",
 "ma_ema_alignment": "trend",
 "trend_plus_macd": "macd",
 "trend_macd_plus_sar": "sar",
 "trend_macd_no_extremes": "no_extremes",
 "full_confirmation_with_breakout": "full",
}

def fetch_5m(symbol,start,end):
    merged={}; cursor=start
    while cursor<=end:
        page_end=min(end,cursor+(LIMIT-1)*STEP_5M)
        payload=_get_json(KLINE,{"symbol":symbol,"interval":"5m","startTime":cursor,"endTime":page_end+STEP_5M,"limit":LIMIT},timeout=12)
        rows=[x for x in parse_page(payload,symbol) if cursor<=int(x["timestamp_ms"])<=page_end]
        if not rows: break
        for row in rows: merged[int(row["timestamp_ms"])]=row
        last=max(int(x["timestamp_ms"]) for x in rows)
        if last<cursor: raise RuntimeError(f"{symbol}: 5m pagination did not advance")
        cursor=last+STEP_5M; time.sleep(.025)
    return [merged[k] for k in sorted(merged)]

def validate_5m(symbol,rows,start,end):
    ts=[int(x["timestamp_ms"]) for x in rows]
    expected=(end-start)//STEP_5M+1
    gaps=sum(1 for a,b in zip(ts,ts[1:]) if b-a!=STEP_5M)
    return {"symbol":symbol,"bars":len(rows),"expected_bars":expected,
            "valid":bool(rows) and len(rows)==expected and ts[0]==start and ts[-1]==end and gaps==0,
            "gap_count":gaps,"first_utc":iso(ts[0]) if ts else None,"last_utc":iso(ts[-1]) if ts else None}

def ema(values,period):
    out=[]; alpha=2/(period+1); prev=None
    for v in values:
        prev=float(v) if prev is None else alpha*float(v)+(1-alpha)*prev
        out.append(prev)
    return out

def rolling_mean_std(values,period):
    means=[None]*len(values); stds=[None]*len(values); total=total2=0.
    for i,v in enumerate(values):
        total+=v; total2+=v*v
        if i>=period:
            old=values[i-period]; total-=old; total2-=old*old
        if i>=period-1:
            m=total/period; means[i]=m
            stds[i]=math.sqrt(max(0.,total2/period-m*m))
    return means,stds

def psar(rows,step=.02,maximum=.2):
    n=len(rows); out=[None]*n
    if n<2:return out
    up=rows[1]["close"]>=rows[0]["close"]
    out[0]=rows[0]["low"] if up else rows[0]["high"]
    ep=rows[0]["high"] if up else rows[0]["low"]; af=step
    for i in range(1,n):
        prev=out[i-1]
        sar=prev+af*(ep-prev)
        if up:
            sar=min(sar,rows[i-1]["low"],rows[i-2]["low"] if i>1 else rows[i-1]["low"])
            if rows[i]["low"]<sar:
                up=False; sar=ep; ep=rows[i]["low"]; af=step
            elif rows[i]["high"]>ep:
                ep=rows[i]["high"]; af=min(maximum,af+step)
        else:
            sar=max(sar,rows[i-1]["high"],rows[i-2]["high"] if i>1 else rows[i-1]["high"])
            if rows[i]["high"]>sar:
                up=True; sar=ep; ep=rows[i]["high"]; af=step
            elif rows[i]["low"]<ep:
                ep=rows[i]["low"]; af=min(maximum,af+step)
        out[i]=sar
    return out

def build_features(rows):
    close=[float(x["close"]) for x in rows]
    high=[float(x["high"]) for x in rows]; low=[float(x["low"]) for x in rows]
    sma7,_=rolling_mean_std(close,7); sma25,_=rolling_mean_std(close,25)
    e7=ema(close,7); e25=ema(close,25)
    e12=ema(close,12); e26=ema(close,26)
    macd=[a-b for a,b in zip(e12,e26)]; ms=ema(macd,9)
    bbm,bbs=rolling_mean_std(close,20)
    sar=psar(rows)
    k=[]; d=[]; j=[]; pk=pd=50.
    for i in range(len(rows)):
        if i<8: rsv=50.
        else:
            hh=max(high[i-8:i+1]); ll=min(low[i-8:i+1])
            rsv=50. if hh==ll else (close[i]-ll)/(hh-ll)*100
        pk=(2*pk+rsv)/3; pd=(2*pd+pk)/3
        k.append(pk); d.append(pd); j.append(3*pk-2*pd)
    resistance=[None]*len(rows); support=[None]*len(rows)
    for i in range(12,len(rows)):
        resistance[i]=max(high[i-12:i]); support[i]=min(low[i-12:i])
    features=[]
    for i in range(len(rows)):
        features.append({
          "close":close[i],"ma_up":sma7[i] is not None and sma25[i] is not None and sma7[i]>sma25[i],
          "ma_down":sma7[i] is not None and sma25[i] is not None and sma7[i]<sma25[i],
          "ema_up":e7[i]>e25[i],"ema_down":e7[i]<e25[i],
          "macd_up":macd[i]>ms[i] and macd[i]>0,"macd_down":macd[i]<ms[i] and macd[i]<0,
          "sar_up":sar[i] is not None and close[i]>sar[i],
          "sar_down":sar[i] is not None and close[i]<sar[i],
          "j":j[i],"bb_upper":None if bbm[i] is None else bbm[i]+2*bbs[i],
          "bb_lower":None if bbm[i] is None else bbm[i]-2*bbs[i],
          "resistance":resistance[i],"support":support[i]})
    return features

def feature_at_signal(rows,features,signal_open_ms):
    # HTMA timestamp is the 1h candle OPEN. Only use 5m candles fully closed by its close.
    close_ms=int(signal_open_ms)+STEP_1H
    lo=0; hi=len(rows)
    while lo<hi:
        mid=(lo+hi)//2
        if int(rows[mid]["timestamp_ms"])+STEP_5M<=close_ms: lo=mid+1
        else: hi=mid
    idx=lo-1
    if idx<30:return None
    if int(rows[idx]["timestamp_ms"])+STEP_5M>close_ms:return None
    return features[idx]

def passes(f,d,mode):
    if mode=="none":return True
    bull=d=="LONG"
    if not ((f["ma_up"] and f["ema_up"]) if bull else (f["ma_down"] and f["ema_down"])):return False
    if mode=="trend":return True
    if not (f["macd_up"] if bull else f["macd_down"]):return False
    if mode=="macd":return True
    if mode=="sar":
        return f["sar_up"] if bull else f["sar_down"]
    if mode in ("no_extremes","full"):
        if bull and (f["j"]>=95 or (f["bb_upper"] is not None and f["close"]>=f["bb_upper"])):return False
        if not bull and (f["j"]<=5 or (f["bb_lower"] is not None and f["close"]<=f["bb_lower"])):return False
        if mode=="no_extremes":return True
        if bull:return f["resistance"] is not None and f["close"]>f["resistance"]
        return f["support"] is not None and f["close"]<f["support"]
    raise ValueError("unknown filter mode")

def simulate(rows,signals,features5,rows5,start,end,symbol,mode,cost_rate):
    smap={int(s["timestamp_ms"]):s for s in signals}; active=None; closed=[]; rejected={"LONG":0,"SHORT":0}; no_feature=0
    for i in range(start,end):
        c=rows[i]
        if active is not None and i>active["entry_i"]:
            done,t=advance(active,c,cost_rate,rows[max(0,i-20):i])
            if done:closed.append(t);active=None
        sig=smap.get(int(c["timestamp_ms"]))
        if sig is None or active is not None:continue
        f=feature_at_signal(rows5,features5,int(sig["timestamp_ms"]))
        if f is None:no_feature+=1;rejected[sig["direction"]]+=1;continue
        if not passes(f,sig["direction"],mode):rejected[sig["direction"]]+=1;continue
        active=new_position(symbol,sig,i);active["entry_i"]=i
    return {"trades":closed,"open":int(active is not None),"rejected":rejected,"missing_5m_feature":no_feature}

def run_variant(history,history5,feature_cache,splits,mode,mult):
    rate=(FEE+SLIP)*mult; train=[];oos=[]; rejected={"LONG":0,"SHORT":0}; missing=0
    for sym,rows in history.items():
        signals=calculate(rows)["signals"]; k=splits[sym]
        a=simulate(rows,signals,feature_cache[sym],history5[sym],101,k,sym,mode,rate)
        b=simulate(rows,signals,feature_cache[sym],history5[sym],k,len(rows),sym,mode,rate)
        train+=a["trades"];oos+=b["trades"];missing+=a["missing_5m_feature"]+b["missing_5m_feature"]
        for d,n in b["rejected"].items():rejected[d]+=n
    return {"train":grouped(train),"out_of_sample":grouped(oos),"rejected_oos":rejected,"missing_5m_feature":missing}

def walk_forward(history,history5,feature_cache,mult):
    rate=(FEE+SLIP)*mult; out={}
    for name,mode in VARIANTS.items():
        all_tests=[]; folds=[]
        for fold in range(4):
            a=(60+30*fold)*24; b=(90+30*fold)*24
            trades=[]
            for sym,rows in history.items():
                sigs=calculate(rows)["signals"]
                r=simulate(rows,sigs,feature_cache[sym],history5[sym],a,b,sym,mode,rate)
                trades.extend(r["trades"])
            folds.append({"fold":fold+1,"test_start_index":a,"test_end_index_exclusive":b,"test":grouped(trades)})
            all_tests.extend(trades)
        out[name]={"folds":folds,"aggregate_test":grouped(all_tests)}
    return out

def main():
    out=Path("artifacts/htma_5m_confirmation");out.mkdir(parents=True,exist_ok=True)
    end1=(int(time.time()*1000)//STEP_1H)*STEP_1H-STEP_1H
    start1=end1-(BARS_1H-1)*STEP_1H
    end5=end1+STEP_1H-STEP_5M;start5=start1-30*STEP_5M
    available=fetch_contract_symbols(); history={};history5={};quality=[]
    def worker(sym):
        if normalize_contract_symbol(sym) not in available:return sym,None,None,{"symbol":sym,"valid":False,"reason":"inactive_contract"}
        a=fetch_range(sym,start1,end1)
        b=fetch_5m(sym,start5,end5)
        q1=validate_history(sym,a,start1,end1);q5=validate_5m(sym,b,start5,end5)
        return sym,a,b,{"symbol":sym,"valid":q1["valid"] and q5["valid"],"1h":q1,"5m":q5}
    done={}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures=[pool.submit(worker,s) for s in UNIVERSE]
        for f in as_completed(futures):
            sym,a,b,q=f.result();done[sym]=(a,b,q)
            print(f"[DATA] {sym}: 1h={q.get('1h',{}).get('valid')} 5m={q.get('5m',{}).get('valid')}",flush=True)
    for sym in UNIVERSE:
        a,b,q=done[sym];quality.append(q)
        if q["valid"]:history[sym]=a;history5[sym]=b
    if len(history)<30:raise RuntimeError(f"Only {len(history)}/{len(UNIVERSE)} symbols have complete dual-timeframe history; refusing conclusions")
    features={s:build_features(history5[s]) for s in history}
    boundary=start1+int(BARS_1H*.70)*STEP_1H
    splits={s:next(i for i,c in enumerate(rows) if int(c["timestamp_ms"])>=boundary) for s,rows in history.items()}
    results={}
    for mult in (1.,1.5,2.):
        results[f"cost_{mult:g}x"]={name:run_variant(history,history5,features,splits,mode,mult) for name,mode in VARIANTS.items()}
    wf={f"cost_{m:g}x":walk_forward(history,history5,features,m) for m in (1.,1.5,2.)}
    gates={}
    for name in VARIANTS:
        a=results["cost_1x"][name]["out_of_sample"]["all"]
        x=results["cost_1.5x"][name]["out_of_sample"]["all"]
        y=results["cost_2x"][name]["out_of_sample"]["all"]
        primary=a["trades"]>=30 and (a["expectancy_r"] or 0)>0 and (a["profit_factor"] or 0)>=1.2
        stress=(x["expectancy_r"] or 0)>0 and (y["expectancy_r"] or 0)>0
        gates[name]={"primary_pass":primary,"stress_pass":stress,"shadow_eligible":bool(primary and stress)}
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"symbols_requested":len(UNIVERSE),
      "symbols_valid":len(history),"timeframes":["1h HTMA signal","5m closed-candle confirmation"],
      "period_start_utc":iso(start1),"period_end_utc":iso(end1),"oos_boundary_utc":iso(boundary),
      "entry_exit":"1h HTMA entry at signal close; unchanged SL/TP lifecycle; 5m feature uses only candles closed by the 1h signal close",
      "confirmation_rules":{"trend":"MA7/MA25 and EMA7/EMA25 alignment","momentum":"MACD(12,26,9) line and signal with zero-line direction",
        "sar":"Parabolic SAR(0.02,0.20) direction","exhaustion":"block LONG at KDJ J>=95 or close>=upper Bollinger(20,2); block SHORT at J<=5 or close<=lower band",
        "breakout":"LONG close above prior 12x5m high; SHORT close below prior 12x5m low"},
      "variants":VARIANTS,"data_quality":quality,"results":results,"walk_forward":wf,"gates":gates,
      "limitations":["No funding model; 0.05% fee and 0.03% slippage per side, stressed 1.5x/2x.",
        "No live blacklist, Telegram, or position-state changes.","Full breakout filter is intentionally strict and is evaluated as a candidate, not presumed superior.",
        "1h HTMA entry, stop and target prices are unchanged."]}
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    lines=["# HTMA 1h + 5m confirmation — 180d OOS","",f"- Symbols: {len(history)}/{len(UNIVERSE)}",
      f"- Period: {report['period_start_utc']} → {report['period_end_utc']}",f"- OOS: {report['oos_boundary_utc']}","",
      "| Variant | Trades | WR | Net R | Exp R | PF | Max DD | Primary | Stress |","|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for name in VARIANTS:
        m=results["cost_1x"][name]["out_of_sample"]["all"];g=gates[name]
        lines.append(f"| {name} | {m['trades']} | {m['win_rate']} | {m['net_r']} | {m['expectancy_r']} | {m['profit_factor']} | {m['max_drawdown_r']} | {'PASS' if g['primary_pass'] else 'FAIL'} | {'PASS' if g['stress_pass'] else 'FAIL'} |")
    (out/"report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(json.dumps({"symbols_valid":len(history),"results":{n:results["cost_1x"][n]["out_of_sample"]["all"] for n in VARIANTS},"gates":gates},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
