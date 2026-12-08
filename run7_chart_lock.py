#!/usr/bin/env python3
import argparse,csv,json,re
from pathlib import Path
from datetime import datetime,timezone
import offline_trade_audit as audit

def read(p):
    with open(p,newline="",encoding="utf-8-sig") as f: return list(csv.DictReader(f))
def write(p,rows):
    with open(p,"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
def iso(v): return datetime.fromtimestamp(int(v)/1000,timezone.utc).isoformat().replace("+00:00","Z")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--audit-dir",required=True); p.add_argument("--diag-dir",required=True)
    p.add_argument("--cache",required=True); p.add_argument("--out",required=True)
    a=p.parse_args(); ad=Path(a.audit_dir); dd=Path(a.diag_dir); out=Path(a.out)
    old=read(ad/"selected_30_samples.csv")
    impact=read(dd/"sample_selection_impact.csv")
    full=read(dd/"selected_1_5r_exit_candle_diagnostic.csv")
    oldids={(x["strategy"],x["sample_group"],x["signal_id"]) for x in old}
    byid={x["signal_id"]:x for x in full}
    if len(impact)!=30 or len({x["signal_id"] for x in impact})!=30: raise ValueError("corrected list must be 30 unique trades")
    rows=[]
    for x in impact:
        if x["signal_id"] not in byid: raise ValueError("diagnostic missing "+x["signal_id"])
        t=dict(byid[x["signal_id"]])
        # CSV numeric timestamps may be serialized as floats (e.g. 1784728800000.0); normalize before audit helpers.
        for key in ("entry_ms","close_ms","exit_ms"):
            if key in t and t[key] not in (None,""):
                t[key]=int(float(t[key]))
        if t["strategy"]!=x["strategy"] or t["symbol"]!=x["symbol"]: raise ValueError("identity mismatch")
        t["sample_group"]=x["sample_group"]
        t["selection_status"]="retained" if (x["strategy"],x["sample_group"],x["signal_id"]) in oldids else "replaced"
        rows.append(t)
    for method in audit.METHODS:
        subset=[x for x in rows if x["strategy"]==method]
        if len(subset)!=15 or len({x["signal_id"] for x in subset})!=15: raise ValueError(method+" count/uniqueness")
        for group in ("CLEAN_WIN","IMMEDIATE_STOP","NEAR_MISS"):
            if sum(x["sample_group"]==group for x in subset)!=5: raise ValueError(method+" "+group+" count")
    counts={k:sum(x["selection_status"]==k for x in rows) for k in ("retained","replaced")}
    if counts!={"retained":10,"replaced":20}: raise ValueError(f"retained/replaced gate failed: {counts}")
    fet=[x for x in rows if "fet" in x["symbol"].lower() and x["strategy"]=="ORDER_BLOCK" and x["side"]=="SHORT"]
    if not any(x["selection_status"]=="replaced" and x["sample_group"]=="IMMEDIATE_STOP" for x in fet):
        raise ValueError("FET short replaced IMMEDIATE_STOP validation failed")
    market=audit.fetch_market_data(rows,a.cache)
    chartdir=out/"charts"; chartdir.mkdir(parents=True,exist_ok=True)
    for f in chartdir.glob("*.png"): f.unlink()
    locked=[]; manifest=[]; labels=[]
    for t in rows:
        audit.make_chart(t,market,str(out),t["sample_group"])
        digest=__import__("hashlib").sha1(t["signal_id"].encode()).hexdigest()[:10]
        generated=chartdir/(t["strategy"]+"_"+t["sample_group"]+"_"+digest+".png")
        safe=re.sub(r"[^A-Za-z0-9_-]+","_",t["signal_id"])[:90]
        final=chartdir/(safe+"_"+t["symbol"]+"_"+t["side"]+"_"+t["sample_group"]+".png")
        generated.rename(final)
        rel=str(final.relative_to(out))
        locked.append({"trade_id":t["signal_id"],"symbol":t["symbol"],"side":t["side"],"strategy":t["strategy"],"sample_group":t["sample_group"],"selection_status":t["selection_status"],"entry_ms":t["entry_ms"],"exit_ms":t["close_ms"],"pre_exit_completed_mfe_r":t["pre_exit_completed_mfe_r"],"pre_exit_completed_mae_r":t["pre_exit_completed_mae_r"],"exit_candle_full_mfe_r":t["exit_candle_full_mfe_r"],"exit_candle_full_mae_r":t["exit_candle_full_mae_r"],"exit_fill_distance_r":t["exit_fill_distance_r"],"known_in_trade_mfe_r":t["known_in_trade_mfe_r"],"known_in_trade_mae_r":t["known_in_trade_mae_r"]})
        manifest.append({"trade_id":t["signal_id"],"symbol":t["symbol"],"side":t["side"],"sample_group":t["sample_group"],"image_path":rel,"entry_time_utc":iso(t["entry_ms"]),"exit_time_utc":iso(t["close_ms"]),"file_exists":final.is_file()})
        labels.append({"trade_id":t["signal_id"],"symbol":t["symbol"],"side":t["side"],"strategy":t["strategy"],"sample_group":t["sample_group"],"image_path":rel,"audit_label":"","code_rule_violation":"","review_notes":""})
    if len(list(chartdir.glob("*.png")))!=30: raise ValueError("must have exactly 30 new charts")
    write(out/"locked_30_samples_run7.csv",locked); write(out/"charts_manifest_run7.csv",manifest); write(out/"visual_labels_to_complete.csv",labels)
    # Read-back manifest gate
    l2=read(out/"locked_30_samples_run7.csv"); m2=read(out/"charts_manifest_run7.csv")
    lookup={x["trade_id"]:x for x in l2}
    if len(l2)!=30 or len(m2)!=30 or len(lookup)!=30: raise ValueError("lock row count or uniqueness")
    for m in m2:
        t=lookup.get(m["trade_id"]); img=out/m["image_path"]
        if not t or not img.is_file() or m["file_exists"]!="True": raise ValueError("missing image/ID")
        if any(m[k]!=t[v] for k,v in (("symbol","symbol"),("side","side"),("sample_group","sample_group"))): raise ValueError("manifest metadata mismatch")
        if m["entry_time_utc"]!=iso(t["entry_ms"]) or m["exit_time_utc"]!=iso(t["exit_ms"]): raise ValueError("UTC mismatch")
    first=[m for m in m2 if lookup[m["trade_id"]]["strategy"]=="BREAKOUT_RETEST" and m["sample_group"]=="CLEAN_WIN"]
    if len(first)!=5: raise ValueError("first group must contain five charts")
    (out/"group_01_review.txt").write_text("\n".join(x["image_path"]+" | "+x["trade_id"] for x in first)+"\n")
    summary={"locked_rows":30,"manifest_rows":30,"new_charts":30,"manifest_gate":"PASS","first_group":"BREAKOUT_RETEST / CLEAN_WIN","first_group_count":5,"retained_count":counts["retained"],"replaced_count":counts["replaced"],"labels_pending":True,"manual_labels_assigned":0,"holdout_used":False,"strategy_files_modified":False}
    (out/"chart_lock_summary.json").write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))
if __name__=="__main__": main()
