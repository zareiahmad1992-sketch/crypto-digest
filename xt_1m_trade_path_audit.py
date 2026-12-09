"""Read-only replay of OOS SMC trade paths against XT 1m OHLC artifacts.

This validates traded-price OHLC only; it is not tick-level or historical
mark-price proof. Missing minutes are recorded, never imputed.
"""
from __future__ import annotations
import argparse, csv, hashlib, io, json, zipfile
from pathlib import Path

TOL=1e-8
MINUTE_MS=60_000
FIFTEEN_MS=900_000


def _rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _one(names, predicate, label):
    found=[n for n in names if predicate(n)]
    if len(found)!=1:
        raise ValueError(f"expected one {label}; found {len(found)}")
    return found[0]


def load_source(z, cost_scenario="1.0x"):
    names=z.namelist()
    report_name=_one(names,lambda n:n.endswith(".json") and
        (n.endswith("htf1h_smc15m_research.json") or "ablation/" in n),"source report")
    csv_name=_one(names,lambda n:n.endswith(".csv") and
        ("trades" in n or "ablation/" in n),"source trade CSV")
    report=json.loads(z.read(report_name))
    if report.get("split",{}).get("holdout_accessed") is not False:
        raise ValueError("source report does not explicitly confirm Holdout untouched")
    selected={(str(x["symbol"]).lower(),str(x["side"]).upper(),int(x["entry_ms"]))
              for x in report.get("oos_trade_forensics_1x",[])}
    rows=_rows(z.read(csv_name))
    trades=[r for r in rows if r.get("entry_model")=="A_next_open" and
        r.get("cost_scenario")==cost_scenario and
        (r["symbol"].lower(),r["side"].upper(),int(r["entry_ms"])) in selected]
    if not selected or len(trades)!=len(selected):
        raise ValueError(f"selected OOS trade mismatch: {len(selected)} vs {len(trades)}")
    return trades


def load_probe(z):
    names=z.namelist()
    manifests=[n for n in names if n.endswith("manifest.json")]
    result={}
    for name in manifests:
        m=json.loads(z.read(name))
        if "trades" not in m: continue
        if m.get("holdout_accessed") is not False or m.get("live_trading_enabled") is not False:
            raise ValueError(f"unsafe probe manifest flags: {name}")
        prefix=name.rsplit("/",1)[0]
        for item in m.get("trades",[]):
            sid=item["setup_id"]
            raw=z.read(f"{prefix}/{item['normalized_csv']}")
            if _sha(raw)!=item["normalized_csv_sha256"]:
                raise ValueError(f"normalized 1m CSV hash mismatch: {sid}")
            candles=[{"time":int(r["timestamp_ms"]),"open":float(r["open"]),
                "high":float(r["high"]),"low":float(r["low"]),"close":float(r["close"])}
                for r in _rows(raw)]
            gaps=[b["time"] for a,b in zip(candles,candles[1:])
                  if b["time"]-a["time"]!=MINUTE_MS]
            missing=sorted(int(t) for t in item["missing_timestamps_ms"]
                           if candles and candles[0]["time"]<int(t)<candles[-1]["time"])
            if gaps!=[t+MINUTE_MS for t in missing]:
                raise ValueError(f"observed 1m gaps differ from manifest for {sid}")
            result[sid]={"manifest":item,"candles":candles}
    if not result: raise ValueError("probe archive has no trade windows")
    return result


def load_15m_snapshot(z, setup_id):
    found=[]
    for name in z.namelist():
        if name.endswith("_snapshot_manifest.json"):
            m=json.loads(z.read(name))
            if m.get("setup_id")==setup_id: found.append(m)
    if len(found)!=1: raise ValueError(f"expected one 15m snapshot manifest for {setup_id}")
    m=found[0]; sid=m.get("snapshot_id","")
    files=[n for n in z.namelist() if n.endswith("_15m_snapshot.csv") and sid in n]
    if len(files)!=1: raise ValueError(f"expected one 15m snapshot CSV for {setup_id}")
    raw=z.read(files[0]); expected=m.get("timeframes",{}).get("15m",{}).get("sha256")
    if expected and _sha(raw)!=expected: raise ValueError(f"15m snapshot SHA mismatch: {setup_id}")
    from datetime import datetime
    return [{"time":int(datetime.fromisoformat(r["open_ts_utc"].replace("Z","+00:00")).timestamp()*1000),
        "open":float(r["open"]),"high":float(r["high"]),"low":float(r["low"]),
        "close":float(r["close"])} for r in _rows(raw)]


def replay_1m(trade,candles):
    sid=trade["setup_id"]; side=trade["side"].upper()
    sign=1.0 if side=="LONG" else -1.0 if side=="SHORT" else 0.0
    if not sign: raise ValueError(f"invalid side: {sid}")
    entry_ms,close_ms=int(trade["entry_ms"]),int(trade["close_ms"])
    entry,stop=float(trade["entry"]),float(trade["initial_stop_price"])
    risk=entry-stop if side=="LONG" else stop-entry
    if risk<=0: raise ValueError(f"invalid initial risk: {sid}")
    reason=trade["exit_reason"].upper()
    end_exclusive=close_ms if reason=="TIME_EXIT" else close_ms+FIFTEEN_MS
    bars=[c for c in candles if entry_ms<=c["time"]<end_exclusive]
    if not bars or bars[0]["time"]!=entry_ms: raise ValueError(f"missing entry minute: {sid}")
    targets=[float(trade[k]) for k in ("fib_tp1","fib_tp2","fib_tp3")]
    f1=float(trade.get("tp1_fraction") or 0.5)
    fractions=[f1,(1-f1)/2,(1-f1)/2]
    be_offset=(float(trade["fee_cost_r"])+float(trade["slippage_cost_r"]))*risk/2
    remaining,stage,realized=1.0,0,0.0
    conflicts=[]; exit_time=None
    for c in bars:
        lo,hi=c["low"],c["high"]
        stop_hit=lo<=stop if side=="LONG" else hi>=stop
        target_hits=[i for i in range(stage,3) if
            (hi>=targets[i] if side=="LONG" else lo<=targets[i])]
        if stop_hit and target_hits:
            conflicts.append({"timestamp_ms":c["time"],"target_stages":target_hits})
        if stop_hit:
            fill=min(stop,c["open"]) if side=="LONG" else max(stop,c["open"])
            realized+=remaining*sign*(fill-entry)/risk
            remaining,exit_time=0.0,c["time"]
            break
        while stage<3:
            target=targets[stage]
            hit=hi>=target if side=="LONG" else lo<=target
            if not hit: break
            fraction=min(fractions[stage],remaining)
            realized+=fraction*sign*(target-entry)/risk
            remaining-=fraction; stage+=1
            if stage==1: stop=entry+sign*be_offset
            if stage==3 or remaining<=1e-9:
                remaining,exit_time=0.0,c["time"]; break
            tightened_hit=lo<=stop if side=="LONG" else hi>=stop
            if tightened_hit:
                if target_hits:
                    conflicts.append({"timestamp_ms":c["time"],
                        "event":"target_and_post_TP1_break_even_stop_same_minute",
                        "target_stages":target_hits})
                realized+=remaining*sign*(stop-entry)/risk
                remaining,exit_time=0.0,c["time"]; break
        if exit_time is not None: break
    if exit_time is None:
        if reason!="TIME_EXIT": raise ValueError(f"source exit reason {reason} not reproduced: {sid}")
        last=bars[-1]
        realized+=remaining*sign*(last["close"]-entry)/risk
        exit_time=last["time"]; remaining=0.0
    diff=abs(realized-float(trade["r_gross"]))
    return {"setup_id":sid,"source_exit_reason":reason,"replay_gross_r":realized,
        "source_gross_r":float(trade["r_gross"]),"gross_r_abs_diff":diff,
        "same_minute_stop_target_conflicts":conflicts,"exit_minute_ms":exit_time,
        "minute_bars_used":len(bars),"passed":diff<=TOL and not conflicts}


def aggregate_15m(candles):
    buckets={}
    for c in candles: buckets.setdefault(c["time"]//FIFTEEN_MS*FIFTEEN_MS,[]).append(c)
    result={}
    for ts,g in buckets.items():
        g.sort(key=lambda x:x["time"])
        if len(g)==15 and [x["time"] for x in g]==[ts+i*MINUTE_MS for i in range(15)]:
            result[ts]={"open":g[0]["open"],"high":max(x["high"] for x in g),
                "low":min(x["low"] for x in g),"close":g[-1]["close"]}
    return result


def audit(run_zip,probe_zip,variant):
    with zipfile.ZipFile(run_zip) as source,zipfile.ZipFile(probe_zip) as probe:
        trades=load_source(source); windows=load_probe(probe)
        trade_results=[]; candle_results=[]
        for trade in trades:
            sid=trade["setup_id"]
            if sid not in windows: raise ValueError(f"missing 1m window for {sid}")
            item=windows[sid]
            trade_results.append(replay_1m(trade,item["candles"]))
            one15=aggregate_15m(item["candles"]); source15=load_15m_snapshot(source,sid)
            diffs=[]; compared=0
            for c in source15:
                if c["time"] not in one15: continue
                compared+=1
                diffs.extend(abs(one15[c["time"]][k]-c[k]) for k in ("open","high","low","close"))
            maximum=max(diffs,default=0.0)
            candle_results.append({"setup_id":sid,"complete_15m_bars_compared":compared,
                "max_ohlc_abs_diff":maximum,"passed":compared>0 and maximum<=TOL})
        selected_setup_ids={t["setup_id"] for t in trades}
        missing={sid:x["manifest"]["missing_timestamps_ms"] for sid,x in windows.items()
                 if sid in selected_setup_ids and x["manifest"]["missing_minute_count"]}
        return {"schema_version":"issue42_xt_1m_trade_path_audit_v1","variant":variant,
            "holdout_accessed":False,"live_trading_enabled":False,
            "price_basis":"XT public traded-price Kline OHLC; not historical mark price",
            "tick_ordering_proven":False,"risk_of_ruin_estimable":False,
            "trade_count":len(trade_results),"trade_replay_passed":all(x["passed"] for x in trade_results),
            "trade_results":trade_results,"15m_aggregation_results":candle_results,
            "15m_aggregation_passed":all(x["passed"] for x in candle_results),
            "missing_minute_timestamps_by_setup":missing,
            "limitations":["1m OHLC cannot establish tick ordering within a minute.",
                "XT public Kline is not documented as historical mark price.",
                "Incomplete 15m aggregates are excluded rather than imputed.",
                "OOS sample is too small for risk-of-ruin inference."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-artifact",required=True); p.add_argument("--probe-artifact",required=True)
    p.add_argument("--variant",required=True); p.add_argument("--out",required=True)
    a=p.parse_args(); result=audit(a.run_artifact,a.probe_artifact,a.variant)
    Path(a.out).parent.mkdir(parents=True,exist_ok=True)
    Path(a.out).write_text(json.dumps(result,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(json.dumps({"variant":a.variant,"trade_count":result["trade_count"],
        "trade_replay_passed":result["trade_replay_passed"],
        "15m_aggregation_passed":result["15m_aggregation_passed"],
        "missing_minute_setups":len(result["missing_minute_timestamps_by_setup"])},indent=2))
    if not result["trade_replay_passed"] or not result["15m_aggregation_passed"]: raise SystemExit(1)


if __name__=="__main__": main()
