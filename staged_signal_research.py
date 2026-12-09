#!/usr/bin/env python3
"""Independent staged XT research: 1h regime -> 15m entry -> fixed ATR exits.
Research only. Does not change or call the live signal/order path.
"""
import argparse, bisect, csv, json, os, math
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import futures_alerts as fa
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
import backtest_xt as bt
from strategy_experiments import atr, simulate_custom
from htf1h_ob_ichimoku_fib import COHORT_15

IV=bt.IV
COST_MULTIPLIERS=(1.0,1.5,2.0)
CANDLES={}


def evaluate_staged_acceptance_gate(stats_by_cost, required_costs=("1.5x", "2.0x"),
                                    min_oos_trades=30, min_expectancy=0.0,
                                    min_profit_factor=1.2, funding_complete=False):
    """Fail-closed staged-research gate; cost stress must pass independently."""
    by_cost = {}
    for cost in required_costs:
        metrics = (stats_by_cost.get(cost) or {}).get("oos_corr_capped")
        reasons = []
        if not isinstance(metrics, dict):
            metrics = {}
            reasons.append("missing_cost_scenario")
        if funding_complete is not True:
            reasons.append("historical_funding_coverage_incomplete")
        n = metrics.get("n")
        expectancy = metrics.get("expectancy_r")
        pf = metrics.get("profit_factor")
        if not isinstance(n, int) or isinstance(n, bool) or n < min_oos_trades:
            reasons.append("insufficient_oos_trades")
        if not isinstance(expectancy, (int, float)) or not math.isfinite(float(expectancy)):
            reasons.append("invalid_expectancy")
        elif float(expectancy) <= min_expectancy:
            reasons.append("non_positive_expectancy")
        if not isinstance(pf, (int, float)) or not math.isfinite(float(pf)):
            reasons.append("invalid_profit_factor")
        elif float(pf) < min_profit_factor:
            reasons.append("profit_factor_below_threshold")
        by_cost[cost] = {
            "passed": not reasons,
            "reasons": reasons,
            "n": n,
            "expectancy_r": expectancy,
            "profit_factor": pf,
        }
    return {
        "passed": all(item["passed"] for item in by_cost.values()),
        "thresholds": {
            "min_oos_trades": min_oos_trades,
            "min_expectancy_r_exclusive": min_expectancy,
            "min_profit_factor": min_profit_factor,
        },
        "required_cost_scenarios": list(required_costs),
        "funding_coverage_complete": funding_complete is True,
        "by_cost": by_cost,
    }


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
    """Ichimoku state using the cloud actually visible at the current bar.

    Senkou spans are plotted 26 bars forward, so the cloud at index i is
    calculated from the raw spans at i-26, not from today's projected spans.
    """
    n=len(rows); out=[None]*n
    raw_a=[None]*n; raw_b=[None]*n; tenkan=[None]*n; kijun=[None]*n
    def mid(i,period):
        part=rows[i-period+1:i+1]
        return (max(x["high"] for x in part)+min(x["low"] for x in part))/2
    for i in range(51,n):
        tenkan[i]=mid(i,9); kijun[i]=mid(i,26)
        raw_a[i]=(tenkan[i]+kijun[i])/2
        raw_b[i]=mid(i,52)
    for i in range(77,n):
        a=raw_a[i-26]; b=raw_b[i-26]
        ten=tenkan[i]; kij=kijun[i]
        if a is None or b is None: continue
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


def ema_regime(fast, slow):
    """Classify EMA trend only after both averages are fully warmed up."""
    if fast is None or slow is None:
        return "NEUTRAL"
    return "BULL" if fast > slow else "BEAR" if fast < slow else "NEUTRAL"


def regimes(hourly):
    closes=[x["close"] for x in hourly]
    e20,e50=ema_series(closes,20),ema_series(closes,50)
    adxv,pdi,mdi=adx_di(hourly)
    ichi=ichimoku(hourly); st=supertrend(hourly)
    result=[]
    for i in range(len(hourly)):
        ema=ema_regime(e20[i],e50[i])
        di="BULL" if pdi[i] is not None and mdi[i] is not None and pdi[i]>mdi[i] else "BEAR" if pdi[i] is not None and mdi[i] is not None and mdi[i]>pdi[i] else "UNKNOWN"
        adxreg=di if adxv[i] is not None and adxv[i]>=20 else "NEUTRAL"
        ir="BULL" if ichi[i] and ichi[i]["bull"] else "BEAR" if ichi[i] and ichi[i]["bear"] else "NEUTRAL"
        sr="BULL" if st[i]==1 else "BEAR" if st[i]==-1 else "UNKNOWN"
        result.append({"EMA20_50":ema,"ADX20_DI":adxreg,"ICHIMOKU":ir,"SUPERTREND":sr,
                       "adx":adxv[i]})
    return result


def closed_hour_index(hour_ends, cutoff_ms):
    """Index of the latest fully closed 1h candle available at cutoff_ms."""
    return bisect.bisect_right(hour_ends, cutoff_ms)-1


def agreed_side(asset_first, asset_second, btc_first, btc_second):
    """Require two tools to agree per market, but do not force the coin to copy BTC."""
    if asset_first != asset_second or asset_first not in ("BULL","BEAR"):
        return None
    if btc_first != btc_second or btc_first not in ("BULL","BEAR"):
        return None
    return "LONG" if asset_first == "BULL" else "SHORT"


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




def in_study_window(timestamp_ms, start_ms, end_ms):
    """True only for decisions inside the requested half-open study interval."""
    return int(start_ms) <= int(timestamp_ms) < int(end_ms)


def staged_csv_fieldnames(rows):
    """Keep the variant column exactly once in exported trade CSVs."""
    return ["variant"] + sorted({key for row in rows for key in row if key != "variant"})


def resolve_universe(symbols_count=50, fixed_cohort=False):
    """Return either the frozen project cohort or the current liquid XT universe."""
    if fixed_cohort:
        return list(COHORT_15)
    symbols = list(fa.get_liquid_symbols(symbols_count))
    if "btc_usdt" not in symbols:
        symbols = ["btc_usdt"] + symbols[:-1]
    return symbols


def run(days=90,symbols_count=50,out="reports/staged_signal_research.json",csv_path="reports/staged_signal_research.csv",fixed_cohort=False,end_ms=None):
    global CANDLES
    fa.COINGLASS_MARKET_MAP,fa.TABDEAL_MARKET_MAP={},{}
    end=int(end_ms) if end_ms is not None else fa.now_ms(); start=end-days*86400000
    symbols=resolve_universe(symbols_count,fixed_cohort=fixed_cohort)
    # 120 full hours of warm-up are needed for EMA50 and Ichimoku's 52-bar cloud.
    data_start=start-120*3_600_000
    def load(s):return s,bt.fetch_klines_range(s,data_start,end)
    with ThreadPoolExecutor(max_workers=4) as ex:CANDLES=dict(ex.map(load,symbols))
    fees, fee_diagnostics = load_fee_schedule(fa, CANDLES.keys())
    funding_records, funding_diagnostics = fetch_funding_universe(fa, CANDLES.keys(), start, end)
    hmap={s:bt.resample_1h(r) for s,r in CANDLES.items()}
    rmap={s:regimes(h) for s,h in hmap.items()}
    emap={s:entry_votes(r) for s,r in CANDLES.items()}
    regime_pairs=[("EMA20_50","ADX20_DI"),("ICHIMOKU","SUPERTREND"),("EMA20_50","SUPERTREND"),("ICHIMOKU","ADX20_DI")]
    entry_pairs=[("PULLBACK","VOLUME"),("BREAKOUT","VOLUME"),("PULLBACK","BREAKOUT")]
    results={}; rows_out=[]
    for rp in regime_pairs:
      for ep in entry_pairs:
        name=f"{rp[0]}+{rp[1]}__{ep[0]}+{ep[1]}"
        trades_by_cost={f"{m:.1f}x":[] for m in COST_MULTIPLIERS}; candidate_n=0; neutral_n=0; candidates_by_symbol={s:0 for s in CANDLES}
        for sym,kl in CANDLES.items():
          if len(kl)<500 or sym not in rmap or not kl:continue
          hr=hmap[sym]; rr=rmap[sym]; btc_h=hmap.get("btc_usdt",[]); btc_r=rmap.get("btc_usdt",[])
          hour_ends=[x["time"]+3_600_000 for x in hr]
          btc_hour_ends=[x["time"]+3_600_000 for x in btc_h]
          ev=emap[sym]
          for i in range(100,len(kl)-1):
            decision=kl[i]["time"]+IV
            if not in_study_window(decision,start,end):continue
            si=closed_hour_index(hour_ends,decision)
            bi=closed_hour_index(btc_hour_ends,decision)
            if si<0 or bi<0:continue
            a,b=rr[si].get(rp[0]),rr[si].get(rp[1])
            ba,bb=btc_r[bi].get(rp[0]),btc_r[bi].get(rp[1])
            side=agreed_side(a,b,ba,bb)
            if side is None:
                neutral_n+=1
                continue
            v1=ev[i].get(ep[0]+"_"+side,False);v2=ev[i].get(ep[1]+"_"+side,False)
            if not(v1 and v2):continue
            candidate_n+=1
            candidates_by_symbol[sym]=candidates_by_symbol.get(sym,0)+1
            entry=kl[i+1]["open"]; av=atr(kl[max(0,i-60):i+1])
            if not av or entry<=0:continue
            c={"symbol":sym,"side":side,"trigger_ms":decision,"entry_ms":kl[i+1]["time"],
               "entry":entry,"atr_15m":av,"adx_1h":rr[si].get("adx"),"entry_type":ep[0]+"+"+ep[1]}
            funding_diag = funding_diagnostics["per_symbol"].get(sym, {})
            for multiplier in COST_MULTIPLIERS:
                trade=simulate_custom(c,kl,fee_for_symbol(sym,fees,fa.TAKER_FEE),
                                      stop_atr_mult=1.5,tp1_r=1.0,tp2_r=2.0,tp3_r=3.0,
                                      max_hold_hours=48,cost_multiplier=multiplier,
                                      funding_records=funding_records.get(sym, []),
                                      funding_coverage_complete=funding_diag.get("coverage_complete", False))
                if trade:
                    trade["cost_scenario"]=f"{multiplier:.1f}x"
                    trades_by_cost[f"{multiplier:.1f}x"].append(trade)
        split=start+int((end-start)*.6)
        stats_by_cost={}
        symbol_stats_by_cost={}
        for cost_label, raw_trades in trades_by_cost.items():
            trades=bt.non_overlapping(raw_trades)
            train=[x for x in trades if x["entry_ms"]<split]
            oos=[x for x in trades if x["entry_ms"]>=split]
            capped=bt.portfolio_filter(oos,CANDLES,max_positions=fa.MAX_FULL_RISK_POSITIONS)
            stats_by_cost[cost_label]={
                "all":bt.metrics(trades),"train":bt.metrics(train),
                "oos":bt.metrics(oos),"oos_corr_capped":bt.metrics(capped),
            }
            symbol_stats={}
            for sym in sorted(CANDLES):
                sym_trades=[t for t in trades if t["symbol"]==sym]
                sym_train=[t for t in sym_trades if t["entry_ms"]<split]
                sym_oos=[t for t in sym_trades if t["entry_ms"]>=split]
                sym_oos_metrics=bt.metrics(sym_oos)
                symbol_stats[sym]={
                    "candidate_count":candidates_by_symbol.get(sym,0),
                    "all":bt.metrics(sym_trades),"train":bt.metrics(sym_train),
                    "oos":sym_oos_metrics,
                    "oos_qualified":len(sym_oos)>=30 and sym_oos_metrics["expectancy_r"]>0 and sym_oos_metrics["profit_factor"]>=1.2
                }
            symbol_stats_by_cost[cost_label]=symbol_stats
            for trade in trades:
                rows_out.append({"variant":name,**trade})
        funding_complete=all(funding_diagnostics["per_symbol"].get(sym,{}).get("coverage_complete") is True for sym in symbols)
        gate=evaluate_staged_acceptance_gate(stats_by_cost,funding_complete=funding_complete)
        results[name]={"regime_pair":rp,"entry_pair":ep,"candidate_count":candidate_n,
                       "neutral_or_unavailable_checks":neutral_n,"stats_by_cost":stats_by_cost,
                       "acceptance_gate":gate,"per_symbol_by_cost":symbol_stats_by_cost}
    report={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"exchange":"XT USDT-M public futures",
      "period_days":days,"study_start_ms":start,"study_end_ms":end,"split_timestamp_ms":start+int((end-start)*.6),
      "universe_type":"frozen_cohort_15" if fixed_cohort else "current_liquid_universe","frozen_cohort":list(COHORT_15) if fixed_cohort else None,
      "funding_coverage_complete":all(funding_diagnostics["per_symbol"].get(sym,{}).get("coverage_complete") is True for sym in symbols),
      "fee_schedule":fee_diagnostics,"funding_history":funding_diagnostics,"symbols_requested":len(symbols),"symbols_downloaded":len(CANDLES),
      "regime_pairs_tested":len(regime_pairs),"entry_pairs_tested":len(entry_pairs),
      "cost_scenarios":[f"{m:.1f}x" for m in COST_MULTIPLIERS],"acceptance_gate":{"required_cost_scenarios":["1.5x","2.0x"],"min_oos_trades":30,"min_expectancy_r_exclusive":0.0,"min_profit_factor":1.2},
      "exit_model":"ATR 1.5 stop; TP1 1R, TP2 2R, TP3 3R; 50/25/25; BE after TP1; stop-first intrabar; 48h max hold",
      "variants":results,"limitations":[
       "Independent of the live candidate generator; all eligible 15m bars are evaluated.",
       "Only fully closed 1h candles are used at each 15m decision timestamp; no partial-hour data is visible.",
       "The Ichimoku cloud is aligned to the 26-bar displacement and uses the cloud visible at decision time.",
       "BTC market regime and each coin's own regime must each be confirmed by two tools, but the coin is not forced to copy BTC direction.",
       "Per-symbol candidate counts and Train/OOS trade metrics are included for every variant.",
       "Fixed exit model across all variants to isolate regime and entry stages.",
       "Costs include XT taker fees and slippage reserve; timestamped historical funding is used when 180-day symbol coverage is proven, otherwise the funding reserve fallback remains. Historical fills and L2 slippage are unavailable.",
       "Current XT symbol universe introduces survivorship bias; use archived point-in-time universe for stronger validation.",
       "Four regime pairs and three entry pairs are exploratory; require untouched further period and multiple-testing correction before live adoption."]}
    os.makedirs(os.path.dirname(out) or ".",exist_ok=True)
    with open(out,"w") as f:json.dump(report,f,indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".",exist_ok=True)
    with open(csv_path,"w",newline="") as f:
      w=csv.DictWriter(f,fieldnames=staged_csv_fieldnames(rows_out));w.writeheader();w.writerows(rows_out)
    ranked=sorted(results.items(),key=lambda kv:min(
        kv[1]["stats_by_cost"][cost]["oos_corr_capped"]["expectancy_r"] for cost in ("1.5x","2.0x")
    ),reverse=True)
    print(json.dumps({"symbols":len(CANDLES),"ranked":[
        {"variant":n,"acceptance_gate":v["acceptance_gate"],"stats_by_cost":v["stats_by_cost"]}
        for n,v in ranked],"report":out,"trades_csv":csv_path},indent=2))


if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--days",type=int,default=90);p.add_argument("--symbols",type=int,default=50)
 p.add_argument("--fixed-cohort",action="store_true",help="use the frozen 15-symbol project cohort")
 p.add_argument("--end-ms",type=int,help="fixed UTC study end timestamp in milliseconds")
 p.add_argument("--out",default="reports/staged_signal_research.json");p.add_argument("--csv",default="reports/staged_signal_research.csv")
 a=p.parse_args();run(a.days,a.symbols,a.out,a.csv,fixed_cohort=a.fixed_cohort,end_ms=a.end_ms)
