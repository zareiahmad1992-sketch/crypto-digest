#!/usr/bin/env python3
"""Read-only descriptive research for HTMA long/short edge and entry context.
Produces machine-readable JSON for reproducible review."""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timezone

def stats(rows):
    rs=[float(x.get("realized_r",0) or 0) for x in rows]
    wins=[x for x in rs if x>0]; losses=[x for x in rs if x<0]
    gross_win=sum(wins); gross_loss=-sum(losses)
    return {
      "trades":len(rs),"wins":len(wins),"losses":len(losses),
      "win_rate":round(len(wins)/len(rs),4) if rs else None,
      "net_r":round(sum(rs),4),"avg_r":round(sum(rs)/len(rs),4) if rs else None,
      "profit_factor":round(gross_win/gross_loss,4) if gross_loss else (None if not gross_win else "inf"),
      "gross_win_r":round(gross_win,4),"gross_loss_r":round(gross_loss,4)
    }

def feature_summary(rows):
    keys=("entry_trend_aligned","entry_chased_recent_extreme","entry_volume_vs_prior20_median","entry_range_vs_prior20_median","entry_location_in_prior20_range")
    out={}
    for key in keys:
        vals=[]
        for x in rows:
            c=x.get("entry_context") or {}
            v=c.get(key)
            if isinstance(v,bool): vals.append(int(v))
            elif isinstance(v,(int,float)) and math.isfinite(v): vals.append(float(v))
        out[key]={"n":len(vals),"mean_or_rate":round(sum(vals)/len(vals),4) if vals else None}
    return out

def build(data):
    rows=[x for x in data.get("reviews",[]) if x.get("direction") in ("LONG","SHORT") and x.get("entry_context") is not None]
    directions={d:[x for x in rows if x["direction"]==d] for d in ("LONG","SHORT")}
    result={"generated_at":datetime.now(timezone.utc).isoformat(),"source_trade_count":data.get("trade_count",0),
      "direction_comparison":{},"winner_loser_entry_context":{},"symbol_direction":[],
      "methodology":["Descriptive analysis of closed simulated trades only; R values are already net of the configured fee/slippage model.",
       "Entry features use only candles preceding or containing the recorded entry; they are associations, not causal proof.",
       "No strategy parameters, Telegram logic, stop logic, or live state are modified.",
       "Small per-symbol samples are flagged and must not be used as standalone deployment criteria."]}
    for d,xs in directions.items():
        result["direction_comparison"][d]={**stats(xs),"entry_features":feature_summary(xs)}
    for label, subset in (("winners",[x for x in rows if float(x.get("realized_r",0))>0]),("losers",[x for x in rows if float(x.get("realized_r",0))<0])):
        result["winner_loser_entry_context"][label]={"trades":len(subset),"features":feature_summary(subset)}
    grouped=defaultdict(list)
    for x in rows: grouped[(x.get("symbol","unknown"),x["direction"])].append(x)
    for (symbol,d),xs in sorted(grouped.items()):
        result["symbol_direction"].append({"symbol":symbol,"direction":d,**stats(xs),"sample_warning":len(xs)<10})
    result["symbol_direction"].sort(key=lambda x:x["net_r"],reverse=True)

    # Same-symbol and nearby-time matched Long/Short comparison.
    from datetime import datetime
    def ctx(x): return x.get("entry_context") or {}
    def num(x,k):
        v=ctx(x).get(k)
        return float(v) if isinstance(v,(int,float)) else None
    matched=[]
    used=set()
    for a in rows:
        if a["direction"]!="LONG" or not a.get("entry_time_yerevan"): continue
        ta=datetime.fromisoformat(a["entry_time_yerevan"])
        candidates=[]
        for j,b in enumerate(rows):
            if j in used or b["direction"]!="SHORT" or b.get("symbol")!=a.get("symbol") or not b.get("entry_time_yerevan"): continue
            tb=datetime.fromisoformat(b["entry_time_yerevan"])
            days=abs((ta-tb).total_seconds())/86400
            if days>7: continue
            ca,cb=ctx(a),ctx(b)
            if ca.get("entry_trend_aligned") != cb.get("entry_trend_aligned"): continue
            diffs=[]; valid=True
            for k,limit in (("entry_volume_vs_prior20_median",0.5),("entry_range_vs_prior20_median",0.5),("entry_location_in_prior20_range",0.25)):
                va,vb=num(a,k),num(b,k)
                if va is None or vb is None or abs(va-vb)>limit: valid=False; break
                diffs.append(abs(va-vb)/limit)
            if valid: candidates.append((days+sum(diffs),j,b,days))
        if candidates:
            _,j,b,days=min(candidates,key=lambda z:z[0]); used.add(j)
            matched.append({"symbol":a.get("symbol"),"long_trace_id":a.get("trace_id"),"short_trace_id":b.get("trace_id"),
                "entry_gap_days":round(days,2),"long_r":a.get("realized_r"),"short_r":b.get("realized_r"),
                "long_minus_short_r":round(float(a.get("realized_r",0))-float(b.get("realized_r",0)),4),
                "trend_aligned":ctx(a).get("entry_trend_aligned")})
    result["same_symbol_time_context_matched_long_short"]={"matched_pairs":len(matched),
        "long_net_r":round(sum(float(x["long_r"] or 0) for x in matched),4),
        "short_net_r":round(sum(float(x["short_r"] or 0) for x in matched),4),
        "mean_long_minus_short_r":round(sum(x["long_minus_short_r"] for x in matched)/len(matched),4) if matched else None,
        "matching_rule":"same symbol; entry within 7 days; same trend-aligned flag; volume ratio difference <=0.5; range ratio difference <=0.5; location difference <=0.25",
        "pairs":matched}
    result["limitations"].append("No timestamp-aligned market benchmark history is present to classify bull/bear/sideways regimes reliably; add BTC/market candles before regime conclusions.")
    return result

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--input",default="data/htma_trade_forensics.json")
    ap.add_argument("--output",default="data/htma_direction_edge_research.json")
    a=ap.parse_args()
    data=json.loads(Path(a.input).read_text(encoding="utf-8"))
    report=build(data)
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
