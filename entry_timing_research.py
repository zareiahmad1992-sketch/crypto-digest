#!/usr/bin/env python3
"""Paired entry-timing experiment: next-open, one 15m bar delayed, and pullback limit.
Uses identical frozen 15-symbol universe, A-profile signals, stops/targets, funding and cost model.
"""
import argparse,csv,json,os
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
import futures_alerts as fa
import backtest_xt as bt
from xt_fee_schedule import load_fee_schedule,fee_for_symbol
from xt_funding_history import fetch_funding_universe

COHORT=["btc_usdt","eth_usdt","bnb_usdt","sol_usdt","xrp_usdt",
"ada_usdt","doge_usdt","avax_usdt","link_usdt","ltc_usdt",
"bch_usdt","trx_usdt","sui_usdt","near_usdt","apt_usdt"]

def pullback_fill(candidate,rows,wait_bars=4,offset_atr=0.25):
    """Return a conservative limit fill; ambiguous fill-candles are rejected."""
    start=next((i for i,r in enumerate(rows) if r["time"]==candidate["entry_ms"]),None)
    if start is None or start+wait_bars>=len(rows): return None,"no_forward_bars"
    side=candidate["side"]; sign=1 if side=="LONG" else -1
    initial=float(candidate["entry"]); stop=float(candidate["sl"])
    stopdist=abs(initial-stop); atr=stopdist/1.5
    limit=initial-sign*offset_atr*atr
    for i in range(start,min(len(rows),start+wait_bars)):
        c=rows[i]
        touched=(c["low"]<=limit) if side=="LONG" else (c["high"]>=limit)
        if not touched: continue
        # If SL or any target also trades in this OHLC bar, ordering is unknowable.
        stop_hit=(c["low"]<=stop) if side=="LONG" else (c["high"]>=stop)
        target_hit=any((c["high"]>=candidate[k]) if side=="LONG" else (c["low"]<=candidate[k])
                       for k in ("tp1","tp2","tp3"))
        if stop_hit or target_hit: return None,"ambiguous_touch_bar"
        fill=min(limit,c["open"]) if side=="LONG" else max(limit,c["open"])
        if (side=="LONG" and fill<=stop) or (side=="SHORT" and fill>=stop):
            return None,"invalid_fill"
        return {**candidate,"entry":fill,"entry_ms":c["time"],
                "management_start_ms":c["time"]+bt.IV,"entry_type":"PULLBACK_LIMIT_0.25ATR",
                "limit_price":limit,"fill_bar_ms":c["time"]},"filled"
    return None,"unfilled"

def summarize_variant(rows,start_ms,end_ms,candles):
    selected=bt.non_overlapping(rows)
    split=start_ms+int((end_ms-start_ms)*0.6)
    train=[t for t in selected if t["entry_ms"]<split]
    oos=[t for t in selected if t["entry_ms"]>=split]
    capped=bt.portfolio_filter(oos,candles,max_positions=fa.MAX_FULL_RISK_POSITIONS)
    return {"all":bt.metrics(selected),"train":bt.metrics(train),"oos":bt.metrics(oos),
            "oos_corr_capped":bt.metrics(capped),"oos_cost_sensitivity":bt.cost_sensitivity(oos)}

def run(days=180,out="reports/entry_timing_research.json",csv_path="reports/entry_timing_trades.csv"):
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end_ms=fa.now_ms();start_ms=end_ms-max(90,days)*86_400_000
    def load(s): return s,bt.fetch_klines_range(s,start_ms-120*bt.IV,end_ms)
    with ThreadPoolExecutor(max_workers=4) as pool: candles=dict(pool.map(load,COHORT))
    candles={s:r for s,r in candles.items() if len(r)>=500}
    if "btc_usdt" not in candles: raise SystemExit("BTC history insufficient")
    btc=candles["btc_usdt"]; candidates=[]
    for sym,rows in candles.items():
        for c in bt.candidate_signals(sym,rows,btc):
            f=c.get("features",{})
            score=int(f.get("confluence_score",0))
            confirmations=int(f.get("confirmation_count",0))
            available=int(f.get("available_confirmation_count",0))
            ratio=confirmations/max(1,available)
            if c["trigger_ms"]>=start_ms and not c["soft_rejects"] and score>=bt.PROFILES["A"]["score"] and ratio>=bt.PROFILES["A"]["ratio"]:
                candidates.append(c)
    fees,fee_diag=load_fee_schedule(fa,candles.keys())
    funding,funding_diag=fetch_funding_universe(fa,candles.keys(),start_ms,end_ms)
    variants={"next_open":[],"one_bar_delayed":[],"pullback_limit_025atr":[]}
    counts={"signals":len(candidates),"delayed_valid":0,"limit_filled":0,
            "limit_unfilled":0,"limit_ambiguous":0,"limit_invalid":0}
    for c in candidates:
        sym=c["symbol"];rows=candles[sym];fee=fee_for_symbol(sym,fees,fa.TAKER_FEE)
        fd=funding_diag["per_symbol"].get(sym,{})
        kwargs={"funding_records":funding.get(sym,[]),
                "funding_coverage_complete":fd.get("coverage_complete",False)}
        base=bt.simulate(c,rows,fee,**kwargs)
        if base: base["variant"]="next_open";variants["next_open"].append(base)
        # Delay exactly one full 15m candle after the normal next-open entry.
        ix=next((i for i,r in enumerate(rows) if r["time"]==c["entry_ms"]),None)
        if ix is not None and ix+1<len(rows):
            d={**c,"entry_ms":rows[ix+1]["time"],"entry":rows[ix+1]["open"],"entry_type":"ONE_BAR_DELAY"}
            sign=1 if d["side"]=="LONG" else -1
            if (sign*(d["entry"]-d["sl"]))>0 and all(sign*(t-d["entry"])>0 for t in (d["tp1"],d["tp2"],d["tp3"])):
                counts["delayed_valid"]+=1
                tr=bt.simulate(d,rows,fee,**kwargs)
                if tr: tr["variant"]="one_bar_delayed";variants["one_bar_delayed"].append(tr)
        lim,status=pullback_fill(c,rows)
        if status=="filled":
            counts["limit_filled"]+=1
            tr=bt.simulate(lim,rows,fee,**kwargs)
            if tr: tr["variant"]="pullback_limit_025atr";variants["pullback_limit_025atr"].append(tr)
        elif status=="unfilled": counts["limit_unfilled"]+=1
        elif status=="ambiguous_touch_bar": counts["limit_ambiguous"]+=1
        else: counts["limit_invalid"]+=1
    results={k:summarize_variant(v,start_ms,end_ms,candles) for k,v in variants.items()}
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"period_days":days,
      "frozen_cohort":COHORT,"symbols_downloaded":len(candles),
      "symbols_missing":[s for s in COHORT if s not in candles],
      "fee_schedule":fee_diag,"funding_history":funding_diag,"counts":counts,
      "limit_fill_rate_pct":round(100*counts["limit_filled"]/max(1,counts["signals"]),2),
      "variants":results,
      "mae_mfe_oos":{k:bt.excursion_summary([t for t in v if t["entry_ms"]>=start_ms+int((end_ms-start_ms)*0.6)])
                     for k,v in variants.items()},
      "definitions":{"next_open":"baseline current entry at next 15m open",
       "one_bar_delayed":"enter at open of the following 15m candle; invalid stop/target geometry excluded",
       "pullback_limit":"resting limit 0.25 ATR better than next-open price, expires after four 15m candles",
       "fill_accounting":"unfilled and ambiguous OHLC fill candles counted separately; if fill candle also touches SL or any TP, reject as ambiguous; after a valid intrabar fill, manage from next candle to avoid assuming unknown intrabar path",
       "all_variants":"same signal, initial SL/TP levels, 48h max hold, conservative SL-first, fees, slippage reserve and historical funding"},
      "limitations":["Research-only; no live logic changed.","Retrospective 60/40 split, not an untouched holdout.",
       "Pullback limit is a fixed 0.25 ATR experiment, not optimized to these outcomes.",
       "Current XT listing creates survivorship bias; no historical delisted-symbol reconstruction.",
       "Actual historical L2 spread/depth and fill queue position unavailable."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2)
    all_rows=[]
    for name,rows in variants.items():
        for t in rows:all_rows.append({"variant":name,**t})
    fields=sorted({k for t in all_rows for k in t})
    with open(csv_path,"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=["variant"]+fields);w.writeheader();w.writerows(all_rows)
    print(json.dumps({"counts":counts,"results":results,"report":out},ensure_ascii=False,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=180)
    p.add_argument("--out",default="reports/entry_timing_research.json")
    p.add_argument("--csv",default="reports/entry_timing_trades.csv")
    a=p.parse_args();run(a.days,a.out,a.csv)
