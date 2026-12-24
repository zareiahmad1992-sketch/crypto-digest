#!/usr/bin/env python3
"""Research-only chronological HTMA 1h OOS replay. Never sends Telegram or writes live state."""
from __future__ import annotations
import gzip,json,os,time,sys
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from htma_lifecycle import UNIVERSE,stop_diagnostic
from htma_markittick import KLINE,INTERVAL_MS,_get_json,calculate,parse_candles,fetch_contract_symbols,normalize_contract_symbol
TF="1h"; STEP=INTERVAL_MS[TF]; DAYS=180; EXPECTED=DAYS*24; LIMIT=1500
EQUITY=200.; RISK=.01; FEE=.0005; SLIP=.0003; ALLOC=(1/3,1/3,1/3); TARGET=(1.,2.,3.)
STRATEGIES={"no_trend_filter":{"long":None,"short":None},"current_6_bars":{"long":6,"short":6},
"short_12_long_6":{"long":6,"short":12},"all_12_bars":{"long":12,"short":12},"all_20_bars":{"long":20,"short":20},"long_12_short_6":{"long":12,"short":6},"long_20_short_6":{"long":20,"short":6},"short_20_long_6":{"long":6,"short":20}}
def iso(ts): return datetime.fromtimestamp(ts/1000,timezone.utc).isoformat()
def parse_page(payload,symbol):
    rows=payload.get("result")
    if not isinstance(rows,list): raise ValueError(f"{symbol}: XT kline result is not a list")
    normalized=[]
    for row in rows:
        if not isinstance(row,dict): continue
        actual=normalize_contract_symbol(row.get("s") or symbol)
        if actual!=normalize_contract_symbol(symbol): raise ValueError(f"{symbol}: XT returned mismatched symbol {row.get('s')!r}")
        copy=dict(row);copy["s"]=symbol;normalized.append(copy)
    copy=dict(payload);copy["result"]=normalized
    return parse_candles(copy,symbol)

def fetch_range(symbol,start,end,fetch_json=_get_json):
    merged={}; cursor=start
    while cursor<=end:
        page_end=min(end,cursor+(LIMIT-1)*STEP)
        data=fetch_json(KLINE,{"symbol":symbol,"interval":TF,"startTime":cursor,"endTime":page_end+STEP,"limit":LIMIT})
        rows=[x for x in parse_page(data,symbol) if cursor<=int(x["timestamp_ms"])<=page_end]
        if not rows: break
        for x in rows: merged[int(x["timestamp_ms"])]=x
        last=max(int(x["timestamp_ms"]) for x in rows)
        if last<cursor: raise RuntimeError(f"{symbol}: pagination did not advance")
        cursor=last+STEP; time.sleep(.04)
    return [merged[k] for k in sorted(merged)]
def validate_history(symbol,rows,start,end):
    ts=[int(x["timestamp_ms"]) for x in rows]; expected=(end-start)//STEP+1
    gaps=[{"from":a,"to":b,"missing":max(0,(b-a)//STEP-1)} for a,b in zip(ts,ts[1:]) if b-a!=STEP]
    ok=bool(rows) and len(rows)==expected and ts[0]==start and ts[-1]==end and not gaps
    return {"symbol":symbol,"bars":len(rows),"expected_bars":expected,"first_utc":iso(ts[0]) if ts else None,
      "last_utc":iso(ts[-1]) if ts else None,"gap_count":len(gaps),"gap_examples":gaps[:5],
      "valid":ok,"reason":"ok" if ok else "incomplete_or_gapped_180d_history"}
def touch(c,d,p,stop=False):
    return float(c["low"])<=p if d=="LONG" and stop else float(c["high"])>=p if d=="SHORT" and stop else float(c["high"])>=p if d=="LONG" else float(c["low"])<=p
def fill(c,d,s): return min(s,float(c["open"])) if d=="LONG" else max(s,float(c["open"]))
def r_at(p,x): return (x-p["entry"])*(1 if p["direction"]=="LONG" else -1)/p["risk"]
def cost(p,x,f,rate):
    q=EQUITY*RISK/max(p["risk"],1e-12)
    return (q*p["entry"]*f+q*x*f)*rate/(EQUITY*RISK)
def new_position(sym,sig,i):
    d=sig["direction"]; sign=1 if d=="LONG" else -1; e=float(sig["entry"]); risk=float(sig["risk_distance"])
    return {"symbol":sym,"direction":d,"entry":e,"entry_ts":int(sig["timestamp_ms"]),"entry_i":i,"risk":risk,
      "stop":float(sig["sl"]),"stage":"SL","targets":[e+sign*risk*x for x in TARGET],"next":0,"remaining":1.,
      "realized":0.,"milestones":[]}
def finish(p,c,x,reason,rate):
    rem=p["remaining"]; p["realized"]+=rem*r_at(p,x)-cost(p,x,rem,rate); p["remaining"]=0.
    return {"symbol":p["symbol"],"direction":p["direction"],"entry_ts":p["entry_ts"],
      "exit_ts":int(c["timestamp_ms"]),"exit_reason":reason,"stop_stage":p["stage"],
      "milestones":list(p["milestones"]),"realized_r":p["realized"]}
def advance(p,c,rate,prior_candles=None):
    d=p["direction"]; i=p["next"]
    if touch(c,d,p["stop"],True):
        hit_target=i<3 and touch(c,d,p["targets"][i])
        trade=finish(p,c,fill(c,d,p["stop"]),"SL",rate)
        trade["stop_diagnostic"]=stop_diagnostic(p,c,prior_candles or [])
        trade["same_candle_stop_and_target"]=hit_target
        return True,trade
    while i<3 and touch(c,d,p["targets"][i]):
        level=p["targets"][i]; frac=ALLOC[i]; p["realized"]+=frac*TARGET[i]-cost(p,level,frac,rate)
        p["remaining"]=max(0.,p["remaining"]-frac); p["milestones"].append(f"TP{i+1}"); i+=1; p["next"]=i
        if i==1: p["stop"]=p["entry"]; p["stage"]="BE"
        elif i==2: p["stop"]=p["targets"][0]; p["stage"]="TP1"
        else:
            p["remaining"]=0.
            return True,{"symbol":p["symbol"],"direction":d,"entry_ts":p["entry_ts"],
              "exit_ts":int(c["timestamp_ms"]),"exit_reason":"TP3","stop_stage":p["stage"],
              "milestones":list(p["milestones"]),"realized_r":p["realized"]}
    return False,None
def aligned(rows,i,d,n):
    if n is None:return True
    if i<n:return False
    prior=rows[i-n:i]; return (float(prior[-1]["close"])-float(prior[0]["close"]))*(1 if d=="LONG" else -1)>0
def simulate(rows,signals,start,end,sym,filters,rate):
    smap={int(s["timestamp_ms"]):s for s in signals}; active=None; closed=[]; rejected={"LONG":0,"SHORT":0}
    for i in range(start,end):
        c=rows[i]
        if active is not None and i>active["entry_i"]:
            done,t=advance(active,c,rate,rows[max(0,i-20):i])
            if done:closed.append(t);active=None
        sig=smap.get(int(c["timestamp_ms"]))
        if sig is None or active is not None:continue
        d=sig["direction"]; n=filters["long" if d=="LONG" else "short"]
        if not aligned(rows,i,d,n):rejected[d]+=1;continue
        active=new_position(sym,sig,i)
    return {"trades":closed,"open":int(active is not None),"rejected":rejected}
def metrics(trades):
    ts=sorted(trades,key=lambda x:(x["exit_ts"],x["symbol"])); v=[float(x["realized_r"]) for x in ts]
    w=[x for x in v if x>0]; l=[-x for x in v if x<0]; gp,gl=sum(w),sum(l)
    eq=peak=dd=0.
    for x in v:eq+=x;peak=max(peak,eq);dd=max(dd,peak-eq)
    return {"trades":len(v),"wins":len(w),"losses":len(l),"win_rate":round(len(w)/len(v),4) if v else None,
      "net_r":round(sum(v),4),"gross_profit_r":round(gp,4),"gross_loss_r":round(gl,4),
      "profit_factor":round(gp/gl,4) if gl else None,"expectancy_r":round(sum(v)/len(v),4) if v else None,
      "max_drawdown_r":round(dd,4)}
def grouped(trades):
    dirs=defaultdict(list); coins=defaultdict(list); stops=defaultdict(list)
    for t in trades:
        dirs[t["direction"]].append(t);coins[(t["symbol"],t["direction"])].append(t)
        if t.get("exit_reason")=="SL":stops[t["direction"]].append(t)
    rows=[]
    for (sym,d),items in sorted(coins.items()):
        m=metrics(items);n=m["trades"]
        label="STRONG_CANDIDATE" if n>=5 and m["expectancy_r"]>=.20 and m["win_rate"]>=.6 and m["profit_factor"] is not None and m["profit_factor"]>=1.5 else "WEAK_CANDIDATE" if n>=5 and m["expectancy_r"]<0 and m["profit_factor"] is not None and m["profit_factor"]<1 else "INSUFFICIENT_OR_MIXED_SAMPLE"
        rows.append({"symbol":sym,"direction":d,**m,"label":label})
    stop_report={}
    for d in ("LONG","SHORT"):
        items=stops[d]; stages=defaultdict(int); tags=defaultdict(int); ranges=[]; volumes=[]; simultaneous=0
        for t in items:
            stages[str(t.get("stop_stage") or "unknown")]+=1
            diag=t.get("stop_diagnostic") or {}
            for tag in diag.get("tags",[]):tags[tag]+=1
            if diag.get("range_ratio") is not None:ranges.append(float(diag["range_ratio"]))
            if diag.get("volume_ratio") is not None:volumes.append(float(diag["volume_ratio"]))
            simultaneous+=int(bool(t.get("same_candle_stop_and_target")))
        stop_report[d]={"stop_events":len(items),"stop_stages":dict(stages),"diagnostic_tags":dict(tags),
          "avg_range_ratio":round(sum(ranges)/len(ranges),3) if ranges else None,
          "avg_volume_ratio":round(sum(volumes)/len(volumes),3) if volumes else None,
          "same_candle_stop_target_events":simultaneous}
    return {"all":metrics(trades),"by_direction":{d:metrics(x) for d,x in sorted(dirs.items())},
      "by_coin_and_direction":rows,"stop_loss_diagnostics_by_direction":stop_report}

MAX_OPEN_POSITIONS=8
RISK_USD=EQUITY*RISK
def training_priority_profiles(history,splits,filters,rate):
    """Build Plan B rankings only from pre-OOS training trades (no OOS leakage)."""
    profiles={}
    for sym,rows in history.items():
        signals=calculate(rows)["signals"]; k=splits[sym]
        result=simulate(rows,signals,101,k,sym,filters,rate)
        for direction in ("LONG","SHORT"):
            profiles[(sym,direction)]=metrics([t for t in result["trades"] if t["direction"]==direction])
    return profiles
def priority_key(sym,direction,profiles,mode="current"):
    """Training-only priority; optional shrinkage reduces noisy small-sample rankings."""
    m=profiles.get((sym,direction),{})
    n=int(m.get("trades",0) or 0); exp=float(m.get("expectancy_r") or 0.)
    pf=float(m.get("profit_factor") or 0.); wr=float(m.get("win_rate") or 0.)
    if mode=="shrunk":
        # Empirical-Bayes-style shrinkage toward zero; 10 pseudo-trades at 0R.
        score=(exp*n)/(n+10) if n>=0 else 0.
        proven=int(n>=8 and score>0 and pf>=1.0)
        return (proven,score,pf,wr,n,sym)
    if mode=="min10":
        proven=int(n>=10 and exp>0 and pf>=1.0)
        return (proven,exp,pf,wr,n,sym)
    proven=int(n>=5 and exp>0 and pf>=1.0)
    return (proven,exp,pf,wr,n,sym)
def portfolio_simulate(history,start,end,filters,rate,profiles,max_open=MAX_OPEN_POSITIONS,priority=True):
    """Synchronized replay; priority may be True/False or current/shrunk/min10/unranked_asc/unranked_desc."""
    indices={s:{int(c["timestamp_ms"]):i for i,c in enumerate(rows)} for s,rows in history.items()}
    candles={s:{int(c["timestamp_ms"]):c for c in rows} for s,rows in history.items()}
    signals={}
    for sym,rows in history.items():
        for sig in calculate(rows)["signals"]:
            stamp=int(sig["timestamp_ms"])
            if stamp in indices[sym]: signals.setdefault(stamp,[]).append((sym,indices[sym][stamp],sig))
    active={}; closed=[]; rejected={"LONG":0,"SHORT":0}; capacity={"LONG":0,"SHORT":0}
    max_concurrent=opened=0; selected=defaultdict(int)
    all_stamps=sorted({int(c["timestamp_ms"]) for rows in history.values()
                       for c in rows if start<=int(c["timestamp_ms"])<end})
    for stamp in all_stamps:
        for sym in list(active):
            i=indices[sym].get(stamp)
            if i is None: continue
            p=active[sym]
            if i>p["entry_i"]:
                done,t=advance(p,candles[sym][stamp],rate,history[sym][max(0,i-20):i])
                if done: closed.append(t); del active[sym]
        candidates=[]
        for sym,i,sig in signals.get(stamp,[]):
            if sym in active: continue
            d=sig["direction"]; n=filters["long" if d=="LONG" else "short"]
            if not aligned(history[sym],i,d,n): rejected[d]+=1; continue
            candidates.append((sym,i,sig))
        mode=priority if isinstance(priority,str) else ("current" if priority else "unranked_asc")
        if mode in ("current","shrunk","min10"):
            candidates.sort(key=lambda x:priority_key(x[0],x[2]["direction"],profiles,mode),reverse=True)
        elif mode=="short_first":
            candidates.sort(key=lambda x:(x[2]["direction"]=="SHORT",
                priority_key(x[0],x[2]["direction"],profiles)),reverse=True)
        elif mode=="long_first":
            candidates.sort(key=lambda x:(x[2]["direction"]=="LONG",
                priority_key(x[0],x[2]["direction"],profiles)),reverse=True)
        elif mode=="unranked_desc":
            candidates.sort(key=lambda x:(x[0],x[2]["direction"]),reverse=True)
        else:
            candidates.sort(key=lambda x:(x[0],x[2]["direction"]))
        free=max(0,max_open-len(active))
        for sym,i,sig in candidates[:free]:
            active[sym]=new_position(sym,sig,i); opened+=1; selected[sig["direction"]]+=1
        for sym,i,sig in candidates[free:]: capacity[sig["direction"]]+=1
        max_concurrent=max(max_concurrent,len(active))
    result=grouped(closed)
    result.update({"open_at_end_not_counted":len(active),"opened_positions":opened,
      "max_concurrent_positions":max_concurrent,"capacity_skips_by_direction":dict(capacity),
      "filter_rejections_by_direction":dict(rejected),"selected_by_direction":dict(selected),
      "risk_usd_per_trade":RISK_USD,"net_usd_at_fixed_risk":round(result["all"]["net_r"]*RISK_USD,2),
      "max_drawdown_usd_at_fixed_risk":round(result["all"]["max_drawdown_r"]*RISK_USD,2)})
    return result

def replay(history,splits,mult):
    rate=(FEE+SLIP)*mult; result={}
    for name,filters in STRATEGIES.items():
        train=[];oos=[];open_train=open_oos=0;rt=defaultdict(int);ro=defaultdict(int)
        for sym,rows in history.items():
            sigs=calculate(rows)["signals"];k=splits[sym]
            a=simulate(rows,sigs,101,k,sym,filters,rate);b=simulate(rows,sigs,k,len(rows),sym,filters,rate)
            train+=a["trades"];oos+=b["trades"];open_train+=a["open"];open_oos+=b["open"]
            for d,n in a["rejected"].items():rt[d]+=n
            for d,n in b["rejected"].items():ro[d]+=n
        result[name]={"fee_slippage_per_side":rate,"train":grouped(train),"out_of_sample":grouped(oos),
          "open_at_train_end_not_counted":open_train,"open_at_oos_end_not_counted":open_oos,
          "rejected_train":dict(rt),"rejected_oos":dict(ro)}
    baseline=STRATEGIES["current_6_bars"]
    profiles=training_priority_profiles(history,splits,baseline,rate)
    oos_index=min(splits.values())
    reference_rows=next(iter(history.values()))
    oos_start=int(reference_rows[oos_index]["timestamp_ms"])
    oos_end=int(reference_rows[-1]["timestamp_ms"])+1
    portfolio_modes=(
        ("portfolio_cap8_plan_b","current","training-only raw expectancy/PF/WR; proven after >=5 trades"),
        ("portfolio_cap8_unranked","unranked_asc","unranked alphabetical ascending"),
        ("portfolio_cap8_unranked_desc","unranked_desc","unranked alphabetical descending; tie-break control"),
        ("portfolio_cap8_plan_b_shrunk","shrunk","training-only expectancy shrunk toward 0R with 10 pseudo-trades; proven after >=8"),
        ("portfolio_cap8_plan_b_min10","min10","training-only raw expectancy/PF/WR; proven after >=10 trades"),
        ("portfolio_cap8_short_first","short_first","training aggregate direction priority: SHORT before LONG, then per-pair training rank"),
        ("portfolio_cap8_long_first","long_first","negative-control direction priority: LONG before SHORT, then per-pair training rank"))
    for name,mode,description in portfolio_modes:
        result[name]={"fee_slippage_per_side":rate,
          "out_of_sample":portfolio_simulate(history,oos_start,oos_end,baseline,rate,profiles,8,mode),
          "ranking_method":description}
    return result
def walk_forward(history,train_days=45,test_days=15,mult=1.):
    """Expanding-window walk-forward: 45d initial train, disjoint 15d tests."""
    if not history:
        return {"folds":[],"aggregate_test":{},"note":"no_valid_history"}
    lengths={len(rows) for rows in history.values()}
    if len(lengths)!=1:
        raise ValueError("walk-forward requires equally sized, strictly validated symbol histories")
    total=next(iter(lengths)); train_bars=train_days*24; test_bars=test_days*24
    if total<101+train_bars+test_bars:
        raise ValueError("insufficient history for one walk-forward fold")
    rate=(FEE+SLIP)*mult
    signals={sym:calculate(rows)["signals"] for sym,rows in history.items()}
    folds=[]; aggregate={name:[] for name in STRATEGIES}
    train_end=train_bars
    fold_no=1
    while train_end+test_bars<=total:
        test_end=train_end+test_bars
        fold_result={"fold":fold_no,"train_start_index":101,"train_end_index_exclusive":train_end,
          "test_start_index":train_end,"test_end_index_exclusive":test_end,
          "train_start_utc":iso(int(next(iter(history.values()))[101]["timestamp_ms"])),
          "train_end_utc":iso(int(next(iter(history.values()))[train_end-1]["timestamp_ms"])),
          "test_start_utc":iso(int(next(iter(history.values()))[train_end]["timestamp_ms"])),
          "test_end_utc":iso(int(next(iter(history.values()))[test_end-1]["timestamp_ms"])),"variants":{}}
        for name,filters in STRATEGIES.items():
            train_trades=[];test_trades=[];train_open=test_open=0
            for sym,rows in history.items():
                a=simulate(rows,signals[sym],101,train_end,sym,filters,rate)
                b=simulate(rows,signals[sym],train_end,test_end,sym,filters,rate)
                train_trades.extend(a["trades"]);test_trades.extend(b["trades"])
                train_open+=a["open"];test_open+=b["open"]
            train_m=grouped(train_trades);test_m=grouped(test_trades)
            fold_result["variants"][name]={"train":train_m,"test":test_m,
                "open_at_train_end_not_counted":train_open,"open_at_test_end_not_counted":test_open}
            aggregate[name].extend(test_trades)
        folds.append(fold_result);fold_no+=1;train_end+=test_bars
    return {"method":"expanding chronological walk-forward; 45d initial train, 15d disjoint test windows",
      "cost_multiplier":mult,"fold_count":len(folds),"folds":folds,
      "aggregate_test":{name:grouped(items) for name,items in aggregate.items()},
      "note":"Each test window is evaluated only after its training window; test windows are disjoint and positions reset flat at each fold. Variants are predeclared, not selected using test results."}

def build_report(history,quality,start,end):
    boundary=start+int(EXPECTED*.70)*STEP
    splits={s:next((i for i,c in enumerate(rows) if int(c["timestamp_ms"])>=boundary),len(rows)) for s,rows in history.items()}
    strategies={}
    for mult in (1.,1.5,2.):
        for name,data in replay(history,splits,mult).items():strategies.setdefault(name,{})[f"cost_{mult:g}x"]=data
    gates={}
    for name,b in strategies.items():
        a=b["cost_1x"]["out_of_sample"]["all"];x=b["cost_1.5x"]["out_of_sample"]["all"];y=b["cost_2x"]["out_of_sample"]["all"]
        primary=a["trades"]>=30 and a["expectancy_r"] is not None and a["expectancy_r"]>0 and a["profit_factor"] is not None and a["profit_factor"]>=1.2
        stress=x["expectancy_r"] is not None and x["expectancy_r"]>0 and y["expectancy_r"] is not None and y["expectancy_r"]>0
        gates[name]={"primary_oos_gate_pass":primary,"stress_positive_expectancy_1_5x_and_2x":stress,"eligible_for_shadow_trial":bool(primary and stress)}
    walk_forward_results={f"cost_{mult:g}x":walk_forward(history,train_days=60,test_days=30,mult=mult) for mult in (1.,1.5,2.)}
    return {"schema_version":2,"generated_at_utc":datetime.now(timezone.utc).isoformat(),"market":"XT USDT-M perpetuals",
      "timeframe":TF,"requested_symbols":len(UNIVERSE),"valid_symbols":len(history),"history_start_utc":iso(start),
      "history_end_utc":iso(end),"expected_bars_per_symbol":EXPECTED,"walk_forward_schedule":{"initial_train_days":60,"test_window_days":30,"disjoint_test_folds":4},
      "split":{"method":"chronological 70% train / final 30% untouched OOS","boundary_utc":iso(boundary),
        "note":"OOS simulations start flat; training positions are not carried forward."},
      "execution":{"entry":"signal candle close; exits start next fully closed 1h candle","one_active_position_per_symbol":True,
        "target_allocations":{"TP1":1/3,"TP2":1/3,"TP3":1/3},"targets_r":[1,2,3],
        "stop_management":"BE after TP1; stop at TP1 after TP2, effective from next candle",
        "same_candle":"stop first; if no stop, all touched targets fill sequentially","equity_usd":EQUITY,
        "risk_fraction":RISK,"risk_usd_per_trade":EQUITY*RISK,"fee_per_side":FEE,"slippage_per_side":SLIP,
        "cost_stress":[1,1.5,2],"funding":"not included","portfolio_cap":{"max_open_positions":8,"risk_usd_per_trade":RISK_USD,"selection":"Plan B ranking from training-only coin/direction statistics","comparison":"same cap with unranked deterministic selection"}},
      "filter_variants":STRATEGIES,"data_quality":quality,"strategy_results":strategies,"candidate_gates":gates,"walk_forward":walk_forward_results,
      "limitations":["Live blacklist excluded to avoid OOS leakage.","Symbols with missing 1h bars in 180d are excluded.",
        "Funding is not modeled. Portfolio replay enforces eight global open positions at fixed $2 risk per entry; risk does not compound.","OHLC cannot resolve intrabar order; conservative stop-first used."],
      "decision":"Research only; require >=30 OOS trades, expectancy >0, PF >=1.20, and positive expectancy at 1.5x and 2x costs before shadow trial."}
def write_md(r,path):
    f=lambda x:"n/a" if x is None else f"{x:.3f}"
    lines=["# HTMA 1h — 180-day chronological OOS replay","",f"- Period: {r['history_start_utc']} → {r['history_end_utc']}",
      f"- Valid symbols: {r['valid_symbols']}/{r['requested_symbols']}",f"- OOS boundary: {r['split']['boundary_utc']}",
      "- Research only; no live or Telegram changes.","","| Variant | Trades | WR | Net R | Exp R | PF | Max DD R | Primary | Stress |",
      "|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for name,b in r["strategy_results"].items():
        m=b["cost_1x"]["out_of_sample"]["all"];g=r["candidate_gates"][name]
        lines.append(f"| {name} | {m['trades']} | {f(m['win_rate'])} | {f(m['net_r'])} | {f(m['expectancy_r'])} | {f(m['profit_factor'])} | {f(m['max_drawdown_r'])} | {'PASS' if g['primary_oos_gate_pass'] else 'FAIL'} | {'PASS' if g['stress_positive_expectancy_1_5x_and_2x'] else 'FAIL'} |")
    lines+=["","## Current six-bar filter — OOS LONG/SHORT","","| Direction | Trades | WR | Net R | Exp R | PF |","|---|---:|---:|---:|---:|---:|"]
    dirs=r["strategy_results"]["current_6_bars"]["cost_1x"]["out_of_sample"]["by_direction"]
    for d in ("LONG","SHORT"):
        m=dirs.get(d,metrics([]));lines.append(f"| {d} | {m['trades']} | {f(m['win_rate'])} | {f(m['net_r'])} | {f(m['expectancy_r'])} | {f(m['profit_factor'])} |")
    rows=r["strategy_results"]["current_6_bars"]["cost_1x"]["out_of_sample"]["by_coin_and_direction"]
    for label in ("STRONG_CANDIDATE","WEAK_CANDIDATE"):
        lines+=["",f"## {label}",""]
        selected=[x for x in rows if x["label"]==label]
        lines += [f"- {x['symbol']} {x['direction']}: n={x['trades']}, WR={x['win_rate']:.1%}, net={x['net_r']:+.2f}R, PF={x['profit_factor']:.2f}, avg={x['expectancy_r']:+.3f}R" for x in selected] or ["- None met the sample rule."]
    lines+=["","## Caveats","- Five OOS trades minimum for exploratory coin labels.",
      "- Per-symbol results; no cross-symbol portfolio cap or funding model.",
      "- Passing a gate means shadow-trial eligibility, not automatic live activation."]
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text("\n".join(lines)+"\n",encoding="utf-8")
def main():
    out=Path(os.getenv("HTMA_OOS_OUTPUT_DIR","artifacts/htma_oos"));out.mkdir(parents=True,exist_ok=True)
    now=int(time.time()*1000);end=(now//STEP)*STEP-STEP;start=end-(EXPECTED-1)*STEP
    available=fetch_contract_symbols();history={};quality=[];raw={}
    def fetch_one(sym):
        if normalize_contract_symbol(sym) not in available:
            return sym,None,{"symbol":sym,"valid":False,"reason":"inactive_or_missing_xt_usdtm_contract"}
        def bounded(url,params):
            return _get_json(url,params,timeout=8)
        try:
            rows=fetch_range(sym,start,end,fetch_json=bounded)
            return sym,rows,validate_history(sym,rows,start,end)
        except Exception as e:
            return sym,None,{"symbol":sym,"valid":False,"reason":f"{type(e).__name__}: {str(e)[:180]}"}
    completed={}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures=[pool.submit(fetch_one,sym) for sym in UNIVERSE]
        for future in as_completed(futures):
            sym,rows,q=future.result()
            completed[sym]=(rows,q)
            print(f"[DATA] {sym}: {q.get('bars',0)}/{q.get('expected_bars','?')} valid={q['valid']} reason={q['reason']}",flush=True)
    for sym in UNIVERSE:
        rows,q=completed[sym]
        quality.append(q)
        if q["valid"]:
            history[sym]=rows
            raw[sym]=rows
    if not history:
        (out/"data_quality.json").write_text(json.dumps({"available_contracts_count":len(available),"universe":UNIVERSE,"quality":quality,"start_ms":start,"end_ms":end},ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({"available_contracts_count":len(available),"universe":UNIVERSE,"quality":quality},ensure_ascii=False,indent=2))
        raise RuntimeError("No symbols passed strict 180-day validation; refusing performance conclusions.")
    report=build_report(history,quality,start,end)
    (out/"htma_oos_report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    write_md(report,out/"htma_oos_report.md")
    with gzip.open(out/"xt_1h_180d_ohlcv.json.gz","wt",encoding="utf-8") as f:json.dump(raw,f,separators=(",",":"))
    print(json.dumps({"symbols_requested":len(UNIVERSE),"symbols_valid":len(history),"period_start":iso(start),
      "period_end":iso(end),"oos_boundary":report["split"]["boundary_utc"],
      "oos_results":{n:b["cost_1x"]["out_of_sample"]["all"] for n,b in report["strategy_results"].items()},
      "candidate_gates":report["candidate_gates"]},ensure_ascii=False,indent=2))
if __name__=="__main__":main()
