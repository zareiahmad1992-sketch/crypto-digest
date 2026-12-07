#!/usr/bin/env python3
"""1H SMC/OB/SR + 15m Ichimoku/BOS + structural SL/Fibonacci targets.
Fixed 15-symbol XT USDT-M research only. Closed candles; no live orders.
"""
import argparse,bisect,csv,json,os
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
import technical_indicators as ti
from smc_structure_research import confirmed_pivots
from strategy_experiments import simulate_custom
from xt_fee_schedule import load_fee_schedule,fee_for_symbol
from xt_funding_history import fetch_funding_universe

COHORT=["btc_usdt","eth_usdt","bnb_usdt","sol_usdt","xrp_usdt",
"ada_usdt","doge_usdt","avax_usdt","link_usdt","ltc_usdt",
"bch_usdt","trx_usdt","sui_usdt","near_usdt","apt_usdt"]
IV=bt.IV
H1=3_600_000

def resample_1h(rows):
    buckets={}
    for r in rows:
        t=(r["time"]//H1)*H1
        buckets.setdefault(t,[]).append(r)
    out=[]
    for t,g in sorted(buckets.items()):
        g.sort(key=lambda x:x["time"])
        if len(g)!=4 or [x["time"] for x in g]!=[t+j*IV for j in range(4)]:continue
        out.append({"time":t,"open":g[0]["open"],"high":max(x["high"] for x in g),
          "low":min(x["low"] for x in g),"close":g[-1]["close"],"volume":sum(x["volume"] for x in g)})
    return out

def confirmed_lists(rows,i):
    highs,lows=confirmed_pivots(rows[:i+1],2,2)
    hs=sorted((p,v[0],v[1]) for p,v in highs.items() if p<=i)
    ls=sorted((p,v[0],v[1]) for p,v in lows.items() if p<=i)
    return hs,ls

def h1_state(h1,i):
    if i<80:return None
    hist=h1[:i+1];cl=[x["close"] for x in hist]
    ichi=ti.ichimoku([x["high"] for x in hist],[x["low"] for x in hist],cl)
    e20=ti.ema(cl,20);e50=ti.ema(cl,50)
    hs,ls=confirmed_lists(hist,len(hist)-1)
    if not ichi or len(hs)<2 or len(ls)<2 or not e20 or not e50:return None
    hp0,hp1=hs[-2],hs[-1];lp0,lp1=ls[-2],ls[-1]
    bull=(cl[-1]>ichi["cloud_top"] and ichi["tenkan"]>ichi["kijun"] and e20>e50
          and hp1[2]>hp0[2] and lp1[2]>lp0[2] and hp1[1]>hp0[1] and lp1[1]>lp0[1])
    bear=(cl[-1]<ichi["cloud_bottom"] and ichi["tenkan"]<ichi["kijun"] and e20<e50
          and hp1[2]<hp0[2] and lp1[2]<lp0[2] and hp1[1]>hp0[1] and lp1[1]>lp0[1])
    if not bull and not bear:return None
    side="LONG" if bull else "SHORT"
    zones=ti.detect_order_blocks(hist,lookback=40,impulse_atr=1.5)
    ztype="bullish" if bull else "bearish"
    zones=[z for z in zones if z["type"]==ztype and z["index"]<len(hist)-1
      and not any((x["close"]<z["low"] if ztype=="bullish" else x["close"]>z["high"])
                  for x in hist[z["index"]+1:])]
    if not zones:return None
    ob=zones[-1]
    # ATR from hourly true ranges; fallback to mean range.
    tr=[]
    for j in range(max(1,len(hist)-20),len(hist)):
        x=hist[j];p=hist[j-1]["close"]
        tr.append(max(x["high"]-x["low"],abs(x["high"]-p),abs(x["low"]-p)))
    atr1=sum(tr)/len(tr) if tr else 0
    if atr1<=0:return None
    support=lp1[2];resistance=hp1[2]
    if side=="LONG":
        anchors=[x for x in ls if x[1]<hp1[1]]
        if not anchors:return None
        fib_low=anchors[-1][2];fib_high=hp1[2]
        sl=min(support,ob["low"])-0.15*atr1
        zone_ob=(ob["low"],ob["high"])
        zone_sr=(support-0.15*atr1,support+0.15*atr1)
    else:
        anchors=[x for x in hs if x[1]<lp1[1]]
        if not anchors:return None
        fib_high=anchors[-1][2];fib_low=lp1[2]
        sl=max(resistance,ob["high"])+0.15*atr1
        zone_ob=(ob["low"],ob["high"])
        zone_sr=(resistance-0.15*atr1,resistance+0.15*atr1)
    if fib_high<=fib_low:return None
    return {"side":side,"ob":ob,"support":support,"resistance":resistance,
      "sl":sl,"fib_low":fib_low,"fib_high":fib_high,"atr1":atr1,
      "zone_ob":zone_ob,"zone_sr":zone_sr,"ichi":ichi["close_vs_cloud"],
      "trendline":"HH_HL" if side=="LONG" else "LH_LL"}

def ichimoku_bos_15m(rows,i,side):
    hist=rows[:i+1]
    if len(hist)<60:return False,None,None
    ichi=ti.ichimoku([x["high"] for x in hist],[x["low"] for x in hist],[x["close"] for x in hist])
    if not ichi:return False,None,None
    hs,ls=confirmed_lists(hist,len(hist)-1)
    if not hs or not ls:return False,ichi,None
    c=hist[-1];prev=hist[-2]
    if side=="LONG":
        level=hs[-1][2]
        ok=(c["close"]>ichi["cloud_top"] and ichi["tenkan"]>ichi["kijun"]
            and c["close"]>c["open"] and c["close"]>level and prev["close"]<=level)
        return ok,ichi,level
    level=ls[-1][2]
    ok=(c["close"]<ichi["cloud_bottom"] and ichi["tenkan"]<ichi["kijun"]
        and c["close"]<c["open"] and c["close"]<level and prev["close"]>=level)
    return ok,ichi,level

def zone_touched(rows,i,state,lookback=4):
    side=state["side"]
    for j in range(max(0,i-lookback+1),i+1):
        c=rows[j]
        for name,(lo,hi) in (("OB",state["zone_ob"]),("SR",state["zone_sr"])):
            if c["low"]<=hi and c["high"]>=lo:
                return True,name,j
    return False,None,None

def run(days=360,out="reports/htf1h_smc15m_research.json",csv_path="reports/htf1h_smc15m_trades.csv"):
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end=fa.now_ms();start=end-max(180,days)*86_400_000
    def load(sym):return sym,bt.fetch_klines_range(sym,start-200*IV,end)
    with ThreadPoolExecutor(max_workers=4) as ex:downloaded=dict(ex.map(load,COHORT))
    available={s:r for s,r in downloaded.items() if len(r)>=500}
    if "btc_usdt" not in available:raise SystemExit("BTC history insufficient")
    fees,fee_diag=load_fee_schedule(fa,available.keys())
    funding,funding_diag=fetch_funding_universe(fa,available.keys(),start,end)
    raw=[];counts={"h1_trend":0,"zone_touch":0,"15m_confirmation":0,"rr_pass":0}
    rejects={"bad_stop":0,"stop_too_wide":0,"stop_too_tight":0,"fib_targets":0,"rr":0}
    per_symbol={s:0 for s in available}
    for sym,rows in available.items():
        h1=resample_1h(rows);ends=[x["time"]+H1 for x in h1]
        for i in range(240,len(rows)-1):
            decision=rows[i]["time"]+IV
            if decision<start:continue
            hi=bisect.bisect_right(ends,decision)-1
            if hi<80:continue
            st=h1_state(h1,hi)
            if not st:continue
            counts["h1_trend"]+=1
            touched,zone_name,zone_i=zone_touched(rows,i,st,4)
            if not touched:continue
            counts["zone_touch"]+=1
            ok,ichi15,bos=ichimoku_bos_15m(rows,i,st["side"])
            if not ok:continue
            counts["15m_confirmation"]+=1
            entrybar=rows[i+1];entry=entrybar["open"];side=st["side"];sign=1 if side=="LONG" else -1
            stop=float(st["sl"])
            distance=(entry-stop) if side=="LONG" else (stop-entry)
            if distance<=0:rejects["bad_stop"]+=1;continue
            stop_pct=distance/entry
            if stop_pct>0.08:rejects["stop_too_wide"]+=1;continue
            if stop_pct<0.0025:rejects["stop_too_tight"]+=1;continue
            span=st["fib_high"]-st["fib_low"]
            if side=="LONG":
                targets=[st["fib_low"]+span*x for x in (1.0,1.272,1.618)]
            else:
                targets=[st["fib_high"]-span*x for x in (1.0,1.272,1.618)]
            if any(sign*(p-entry)<=0 for p in targets) or any(sign*(targets[k+1]-targets[k])<=0 for k in range(2)):
                rejects["fib_targets"]+=1;continue
            fee=fee_for_symbol(sym,fees,fa.TAKER_FEE)
            cost=(2*fee+2*fa.SLIPPAGE_RESERVE)*entry
            net_rr=(abs(targets[0]-entry)-cost)/distance
            if net_rr<1.2:rejects["rr"]+=1;continue
            counts["rr_pass"]+=1;per_symbol[sym]+=1
            candidate={"symbol":sym,"side":side,"trigger_ms":decision,"entry_ms":entrybar["time"],
              "entry":entry,"atr_15m":distance/1.5,"entry_type":"1H_OB_SR_15M_ICHIMOKU_BOS",
              "structural_stop":stop,"fib_prices":targets}
            fd=funding_diag["per_symbol"].get(sym,{})
            trade=simulate_custom(candidate,rows,fee,stop_atr_mult=1.5,
              tp1_r=1,tp2_r=2,tp3_r=3,tp_count=3,tp1_fraction=0.5,
              exit_policy="be_after_tp1",max_hold_hours=48,
              funding_records=funding.get(sym,[]),
              funding_coverage_complete=fd.get("coverage_complete",False),
              min_stop_pct=0.0025,structural_stop_price=stop,target_prices=targets)
            if not trade:continue
            # Excursion measured in initial structural risk units, through the exit candle.
            path=[x for x in rows if candidate["entry_ms"]<=x["time"]<=trade["close_ms"]]
            if path:
                trade["mfe_r"]=max(sign*(x["high"]-entry)/distance for x in path)
                trade["mae_r"]=min(sign*(x["low"]-entry)/distance for x in path)
            trade.update({"initial_stop_price":stop,"fib_tp1":targets[0],"fib_tp2":targets[1],
              "fib_tp3":targets[2],"ob_low_1h":st["ob"]["low"],"ob_high_1h":st["ob"]["high"],
              "support_1h":st["support"],"resistance_1h":st["resistance"],
              "trend_structure_1h":st["trendline"],"ichimoku_1h":st["ichi"],
              "ichimoku_15m":ichi15["close_vs_cloud"],"bos_level_15m":bos,
              "zone_touched":zone_name,"zone_touch_bar_ms":rows[zone_i]["time"],
              "net_rr_to_tp1_before_management":round(net_rr,4)})
            raw.append(trade)
    selected=bt.non_overlapping(raw)
    split=start+int((end-start)*0.6)
    train=[t for t in selected if t["entry_ms"]<split]
    oos=[t for t in selected if t["entry_ms"]>=split]
    capped=bt.portfolio_filter(oos,available,max_positions=fa.MAX_FULL_RISK_POSITIONS)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M",
      "period_days":days,"frozen_cohort":COHORT,"symbols_downloaded":len(available),
      "symbols_missing":[s for s in COHORT if s not in available],
      "fee_schedule":fee_diag,"funding_history":funding_diag,
      "signals_and_filters":counts,"rejections":rejects,"signals_by_symbol":per_symbol,
      "raw_trades":len(raw),"all":bt.metrics(selected),"train":bt.metrics(train),
      "oos":bt.metrics(oos),"oos_corr_capped":bt.metrics(capped),
      "cost_sensitivity":bt.cost_sensitivity(oos),
      "mae_mfe_oos":bt.excursion_summary(oos),
      "definitions":{"1h_trend":"Only fully closed 1H candles; Ichimoku cloud + Tenkan/Kijun + EMA20/50 + two confirmed HH/HL or LH/LL swing sequences.",
       "1h_order_block":"Latest aligned last-opposite-candle body before 1.5x-average-range displacement; treated as a mechanical OB proxy.",
       "1h_support_resistance":"Latest confirmed 2-left/2-right swing low/high; 0.15 hourly ATR tolerance.",
       "zone_wait":"At least one of the last four closed 15m candles overlaps the 1H OB or support/resistance band.",
       "15m_confirmation":"Closed 15m candle outside Ichimoku cloud, Tenkan/Kijun aligned, directional body and close crosses the latest confirmed 15m swing (BOS).",
       "entry":"Next 15m candle open after the confirmed BOS candle.",
       "stop":"Beyond the more conservative 1H OB/swing boundary by 0.15 hourly ATR.",
       "targets":"1.000, 1.272 and 1.618 extensions of the latest confirmed 1H impulse; 50/25/25 scale-out; move stop to fee-adjusted break-even after TP1.",
       "rr_filter":"TP1 net of estimated round-trip taker fee and slippage must be at least 1.2R before entry.",
       "risk_filters":"Structural stop distance 0.25%-8% of entry; max hold 48h; conservative stop-first OHLC path.",
       "split":"Chronological 60/40 train/OOS split; not an untouched holdout."},
      "limitations":["Research-only; no live alerts or order execution changed.",
       "15m data is resampled to 1H only from complete four-candle groups; incomplete candles excluded.",
       "Order blocks are algorithmic proxies, not actual order-flow or resting institutional orders.",
       "Trendline direction is represented by confirmed HH/HL or LH/LL pivots, not discretionary drawings.",
       "Current XT listings create survivorship bias; delisted historical contracts are not reconstructed.",
       "Historical spread/depth and actual fills unavailable; modeled taker fees, slippage reserve and historical funding used.",
       "Retrospective results are exploratory and cannot authorize automatic/live execution."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    fields=sorted({k for t in raw for k in t})
    with open(csv_path,"w",newline="",encoding="utf-8") as f:
      w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(raw)
    print(json.dumps({"report":out,"signals":counts,"rejections":rejects,"raw":len(raw),
      "train":report["train"],"oos":report["oos"],"capped":report["oos_corr_capped"]},ensure_ascii=False,indent=2))

if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=360)
 p.add_argument("--out",default="reports/htf1h_smc15m_research.json")
 p.add_argument("--csv",default="reports/htf1h_smc15m_trades.csv")
 a=p.parse_args();run(a.days,a.out,a.csv)
