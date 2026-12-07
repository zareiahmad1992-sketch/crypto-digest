#!/usr/bin/env python3
"""4h S/R + trendline + order-block, 15m Ichimoku confirmation, structural SL and Fib TP.
Research-only XT USDT-M backtest. Uses closed candles only and next-15m-open fills.
"""
import argparse, bisect, csv, json, os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
import technical_indicators as ti
from smc_structure_research import confirmed_pivots
from strategy_experiments import simulate_custom
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe

# Frozen before this experiment; established liquid XT contracts, not selected from outcomes.
COHORT = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "sol_usdt", "xrp_usdt",
    "ada_usdt", "doge_usdt", "avax_usdt", "link_usdt", "ltc_usdt",
    "bch_usdt", "trx_usdt", "sui_usdt", "near_usdt", "apt_usdt",
]

def resample_4h(rows):
    buckets = {}
    for r in rows:
        t = (r["time"] // 14_400_000) * 14_400_000
        buckets.setdefault(t, []).append(r)
    out = []
    for t, group in sorted(buckets.items()):
        group.sort(key=lambda x:x["time"])
        if len(group) != 16 or [x["time"] for x in group] != [t+j*bt.IV for j in range(16)]:
            continue
        out.append({"time":t,"open":group[0]["open"],"high":max(x["high"] for x in group),
                    "low":min(x["low"] for x in group),"close":group[-1]["close"],
                    "volume":sum(x["volume"] for x in group)})
    return out

def pivots_at(rows, i, left=2, right=2):
    # A pivot is only included after its right-hand confirmation candles have closed.
    highs, lows = confirmed_pivots(rows[:i+1], left, right)
    hs = sorted((p,v) for confirm,(p,v) in highs.items() if confirm <= i)
    ls = sorted((p,v) for confirm,(p,v) in lows.items() if confirm <= i)
    return hs, ls

def htf_state(h4, i):
    if i < 80:
        return None
    hist = h4[:i+1]
    closes=[x["close"] for x in hist]
    ichi=ti.ichimoku([x["high"] for x in hist],[x["low"] for x in hist],closes)
    e20=ti.ema(closes,20); e50=ti.ema(closes,50)
    highs,lows=pivots_at(hist,len(hist)-1)
    if not ichi or len(highs)<2 or len(lows)<2 or not e20 or not e50:
        return None
    h0,h1=highs[-2][1],highs[-1][1]
    l0,l1=lows[-2][1],lows[-1][1]
    bull = closes[-1] > ichi["cloud_top"] and ichi["tenkan"] > ichi["kijun"] and e20 > e50 and h1 > h0 and l1 > l0
    bear = closes[-1] < ichi["cloud_bottom"] and ichi["tenkan"] < ichi["kijun"] and e20 < e50 and h1 < h0 and l1 < l0
    if not bull and not bear:
        return None
    side="LONG" if bull else "SHORT"
    zones=ti.detect_order_blocks(hist,lookback=40,impulse_atr=1.5)
    obtype="bullish" if bull else "bearish"
    aligned=[z for z in zones if z["type"]==obtype and z["index"] < len(hist)-1]
    if not aligned:
        return None
    ob=aligned[-1]
    # Recent confirmed swing is structural support/resistance; OB edge is also an invalidation.
    swing_low=lows[-1][1]; swing_high=highs[-1][1]
    # Fib anchors use the most recent confirmed directional impulse.
    if side=="LONG":
        prior_lows=[x for x in lows if x[0] < highs[-1][0]]
        if not prior_lows: return None
        fib_low=prior_lows[-1][1]; fib_high=highs[-1][1]
        sl_level=min(swing_low,ob["low"])
    else:
        prior_highs=[x for x in highs if x[0] < lows[-1][0]]
        if not prior_highs: return None
        fib_high=prior_highs[-1][1]; fib_low=lows[-1][1]
        sl_level=max(swing_high,ob["high"])
    if fib_high <= fib_low: return None
    return {"side":side,"ob":ob,"support":swing_low,"resistance":swing_high,
            "sl_level":sl_level,"fib_low":fib_low,"fib_high":fib_high,
            "cloud":ichi["close_vs_cloud"],"tenkan":ichi["tenkan"],"kijun":ichi["kijun"]}

def confirmation_15m(rows, i, side):
    hist=rows[:i+1]
    if len(hist)<60: return False, None
    ichi=ti.ichimoku([x["high"] for x in hist],[x["low"] for x in hist],[x["close"] for x in hist])
    if not ichi: return False, None
    c=hist[-1]
    if side=="LONG":
        ok=(c["close"]>ichi["cloud_top"] and ichi["tenkan"]>ichi["kijun"]
            and c["close"]>c["open"] and c["close"]>hist[-2]["high"])
    else:
        ok=(c["close"]<ichi["cloud_bottom"] and ichi["tenkan"]<ichi["kijun"]
            and c["close"]<c["open"] and c["close"]<hist[-2]["low"])
    return ok,ichi

def simulate_trade(c, rows, fee, funding, funding_ok):
    return simulate_custom(c,rows,fee,stop_atr_mult=1.5,
        tp1_r=c["fib_r"][0],tp2_r=c["fib_r"][1],tp3_r=c["fib_r"][2],
        tp_count=3,tp1_fraction=0.5,exit_policy="be_after_tp1",
        max_hold_hours=48,funding_records=funding,
        funding_coverage_complete=funding_ok)

def run(days=180, out="reports/htf4h_ichimoku15m_research.json",
        csv_path="reports/htf4h_ichimoku15m_trades.csv"):
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end_ms=fa.now_ms(); start_ms=end_ms-max(90,days)*86_400_000
    def load(s): return s,bt.fetch_klines_range(s,start_ms-160*bt.IV,end_ms)
    with ThreadPoolExecutor(max_workers=4) as pool:
        downloaded=dict(pool.map(load,COHORT))
    available={s:r for s,r in downloaded.items() if len(r)>=500}
    if "btc_usdt" not in available: raise SystemExit("BTC history insufficient")
    fees,fee_diag=load_fee_schedule(fa,available.keys())
    funding,funding_diag=fetch_funding_universe(fa,available.keys(),start_ms,end_ms)
    trades=[]; signal_counts={s:0 for s in available}
    for sym,rows in available.items():
        h4=resample_4h(rows)
        h4_ends=[x["time"]+14_400_000 for x in h4]
        for i in range(100,len(rows)-1):
            decision=rows[i]["time"]+bt.IV
            if decision<start_ms: continue
            hi=bisect.bisect_right(h4_ends,decision)-1
            if hi<80: continue
            state=htf_state(h4,hi)
            if not state: continue
            ok,ichi15=confirmation_15m(rows,i,state["side"])
            if not ok: continue
            entry_bar=rows[i+1]; entry=entry_bar["open"]; side=state["side"]
            sign=1 if side=="LONG" else -1
            # 4h support/resistance and OB define the structural invalidation level.
            sl=state["sl_level"]
            stopdist=(entry-sl) if side=="LONG" else (sl-entry)
            if stopdist<=0 or stopdist/entry>0.08: continue
            span=state["fib_high"]-state["fib_low"]
            if side=="LONG":
                fib_prices=[state["fib_low"]+span*x for x in (1.0,1.272,1.618)]
                fib_prices=[p for p in fib_prices if p>entry]
            else:
                fib_prices=[state["fib_high"]-span*x for x in (1.0,1.272,1.618)]
                fib_prices=[p for p in fib_prices if p<entry]
            if len(fib_prices)<3: continue
            fib_r=tuple(abs(p-entry)/stopdist for p in fib_prices[:3])
            if not (0.5<fib_r[0]<10 and fib_r[0]<fib_r[1]<fib_r[2]<20): continue
            signal_counts[sym]+=1
            candidate={"symbol":sym,"side":side,"trigger_ms":decision,
                "entry_ms":entry_bar["time"],"entry":entry,
                "atr_15m":stopdist/1.5,"fib_r":fib_r,
                "entry_type":"4H_OB_SR_15M_ICHIMOKU",
                "stop_level_4h":sl,"support_4h":state["support"],
                "resistance_4h":state["resistance"],
                "ob_low_4h":state["ob"]["low"],"ob_high_4h":state["ob"]["high"],
                "fib_targets":fib_prices,"ichimoku_4h":state["cloud"],
                "ichimoku_15m":ichi15["close_vs_cloud"]}
            rate=fee_for_symbol(sym,fees,fa.TAKER_FEE)
            fd=funding_diag["per_symbol"].get(sym,{})
            trade=simulate_trade(candidate,rows,rate,funding.get(sym,[]),fd.get("coverage_complete",False))
            if trade:
                trade.update({k:candidate[k] for k in ("stop_level_4h","support_4h","resistance_4h",
                    "ob_low_4h","ob_high_4h","fib_targets","ichimoku_4h","ichimoku_15m")})
                trades.append(trade)
    selected=bt.non_overlapping(trades)
    split=start_ms+int((end_ms-start_ms)*0.6)
    train=[t for t in selected if t["entry_ms"]<split]
    oos=[t for t in selected if t["entry_ms"]>=split]
    capped=bt.portfolio_filter(oos,available,max_positions=fa.MAX_FULL_RISK_POSITIONS)
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),
      "exchange":"XT USDT-M public futures","period_days":days,
      "cohort_frozen":COHORT,"symbols_downloaded":len(available),
      "symbols_missing":[s for s in COHORT if s not in available],
      "candle_coverage":{s:len(r) for s,r in available.items()},
      "fee_schedule":fee_diag,"funding_history":funding_diag,
      "signals_by_symbol":signal_counts,"candidate_trade_outcomes":len(trades),
      "all":bt.metrics(selected),"train":bt.metrics(train),"oos":bt.metrics(oos),
      "oos_corr_capped":bt.metrics(capped),
      "cost_sensitivity":bt.cost_sensitivity(oos),
      "definitions":{"4h_trend":"closed 4h candle: price vs Ichimoku cloud, Tenkan/Kijun, EMA20/50, higher-high/higher-low or lower-high/lower-low swing structure",
       "4h_structure":"confirmed 2-left/2-right pivots; latest aligned 4h OB from last opposite candle before displacement; latest swing and OB edge define stop",
       "15m_confirmation":"closed 15m candle outside cloud, Tenkan/Kijun aligned, directional candle and close beyond previous candle high/low; next 15m open entry",
       "fib_targets":"1.000, 1.272, 1.618 extensions of latest confirmed 4h impulse; 50/25/25 scale-out, BE after TP1",
       "same_candle":"conservative stop-first intrabar simulation"},
      "limitations":["Research only; no live engine or order execution changed.",
       "4h candles are resampled only from complete 16-candle 15m groups; unfinished higher-timeframe candles are excluded.",
       "OB is a mechanical last-opposite-candle-before-displacement proxy, not proof of resting institutional orders.",
       "Trendline direction is represented by confirmed higher-high/higher-low or lower-high/lower-low pivots, not discretionary hand-drawn lines.",
       "XT current contract universe creates survivorship bias; cohort is frozen for this run, but historical delisted contracts are unavailable.",
       "Historical spread/depth and actual fills unavailable; modeled slippage reserve remains.",
       "Fibonacci targets require all three extensions beyond entry; otherwise signal is skipped.",
       "This retrospective 60/40 split is exploratory, not an untouched holdout."] }
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w",encoding="utf-8") as f: json.dump(report,f,ensure_ascii=False,indent=2)
    fields=sorted({k for t in trades for k in t})
    with open(csv_path,"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(trades)
    print(json.dumps({"report":out,"signals":sum(signal_counts.values()),
        "trades":len(trades),"oos":report["oos"],"capped":report["oos_corr_capped"]},ensure_ascii=False,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=180)
    p.add_argument("--out",default="reports/htf4h_ichimoku15m_research.json")
    p.add_argument("--csv",default="reports/htf4h_ichimoku15m_trades.csv")
    a=p.parse_args();run(a.days,a.out,a.csv)
