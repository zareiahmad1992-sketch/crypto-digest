#!/usr/bin/env python3
"""Forensic review of HTMA stop-loss trades and symbol performance.

Uses closed XT candles only. OHLCV can flag volatility/volume anomalies but cannot
prove a news catalyst or identify spoofing/manipulation.
"""
from __future__ import annotations
import argparse, json, statistics
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from htma_markittick import INTERVAL_MS, closed_candles, fetch_candles

TZ = ZoneInfo("Asia/Yerevan")

def med(values):
    values=[float(x) for x in values if x is not None]
    return statistics.median(values) if values else 0.0

def candle_features(rows, index, position):
    c=rows[index]
    prior=rows[max(0,index-20):index]
    ranges=[max(0.0,float(x["high"])-float(x["low"])) for x in prior]
    vols=[float(x.get("volume",0) or 0) for x in prior]
    base_range=med(ranges); base_vol=med(vols)
    current_range=max(0.0,float(c["high"])-float(c["low"]))
    volume=float(c.get("volume",0) or 0)
    direction=position.get("direction")
    sign=1 if direction=="LONG" else -1
    candle_move=(float(c["close"])-float(c["open"]))*sign
    recent=rows[max(0,index-6):index]
    trend_move=(float(recent[-1]["close"])-float(recent[0]["close"])) if len(recent)>=2 else 0.0
    aligned=(trend_move*sign)>0
    range_ratio=current_range/base_range if base_range>0 else None
    volume_ratio=volume/base_vol if base_vol>0 else None
    stop=float(position.get("active_stop",position.get("exit_price",0)) or 0)
    risk=float(position.get("risk_distance",0) or 0)
    atr_est=base_range
    stop_atr=risk/atr_est if atr_est>0 else None
    tags=[]
    if range_ratio is not None and range_ratio>=2.5:
        tags.append("stop_candle_range_spike")
    if volume_ratio is not None and volume_ratio>=2.0:
        tags.append("stop_candle_volume_spike")
    if range_ratio is not None and range_ratio>=2.5 and volume_ratio is not None and volume_ratio>=2.0:
        tags.append("pump_dump_like_volatility_possible")
    if not aligned:
        tags.append("pre_exit_six_candle_trend_not_aligned")
    if stop_atr is not None and stop_atr<0.8:
        tags.append("stop_distance_below_0_8_median_range")
    elif stop_atr is not None and stop_atr>3.5:
        tags.append("stop_distance_above_3_5_median_range")
    ts=int(c["timestamp_ms"])
    local=datetime.fromtimestamp(ts/1000,timezone.utc).astimezone(TZ)
    if local.hour in (8,9,10,14,15,16,17,18):
        tags.append("active_market_or_scheduled_release_hour_check_news")
    return {
        "stop_candle_range_vs_prior20_median":round(range_ratio,3) if range_ratio is not None else None,
        "stop_candle_volume_vs_prior20_median":round(volume_ratio,3) if volume_ratio is not None else None,
        "stop_distance_vs_prior20_median_range":round(stop_atr,3) if stop_atr is not None else None,
        "prior_six_candle_trend_aligned":aligned,
        "stop_candle_direction_against_position":candle_move<0,
        "stop_time_yerevan":local.isoformat(),
        "yerevan_hour":local.hour,
        "tags":tags,
    }

def entry_features(rows, index, position):
    prior=rows[max(0,index-20):index]
    if len(prior)<10: return None
    ranges=[max(0.0,float(x['high'])-float(x['low'])) for x in prior]
    vols=[float(x.get('volume',0) or 0) for x in prior]
    base_range=med(ranges); base_vol=med(vols)
    current=rows[index]
    recent=prior[-6:]
    sign=1 if position.get('direction')=='LONG' else -1
    trend_aligned=(float(recent[-1]['close'])-float(recent[0]['close']))*sign>0 if len(recent)>=2 else None
    hi=max(float(x['high']) for x in prior); lo=min(float(x['low']) for x in prior)
    entry=float(position.get('entry',current['close']))
    location=(entry-lo)/(hi-lo) if hi>lo else 0.5
    chased=(location>=0.85) if sign==1 else (location<=0.15)
    current_range=max(0.0,float(current['high'])-float(current['low']))
    volume=float(current.get('volume',0) or 0)
    return {'entry_volume_vs_prior20_median':round(volume/base_vol,3) if base_vol>0 else None,
            'entry_range_vs_prior20_median':round(current_range/base_range,3) if base_range>0 else None,
            'entry_trend_aligned':trend_aligned,'entry_location_in_prior20_range':round(location,3),
            'entry_chased_recent_extreme':chased}

def _trade_metrics(positions):
    """Summarize realized, fee-adjusted R without treating zero trades as evidence."""
    values = [float(p.get("realized_r", 0.0)) for p in positions]
    wins = [value for value in values if value > 0]
    losses = [-value for value in values if value < 0]
    gross_profit = sum(wins)
    gross_loss = sum(losses)
    return {
        "trades": len(values),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(values), 4) if values else 0.0,
        "net_r": round(sum(values), 4),
        "gross_profit_r": round(gross_profit, 4),
        "gross_loss_r": round(gross_loss, 4),
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss > 0 else None,
        "avg_r": round(sum(values) / len(values), 4) if values else 0.0,
    }


def directional_performance(trades):
    """Return coin × direction results and a chronological 70/30 trade-cohort view.

    The 70/30 view is a diagnostic split of already-executed trades, not an
    independent OHLCV backtest. The separate replay research must validate OOS.
    """
    by_direction = {}
    by_coin_direction = {}
    for symbol, position in trades:
        direction = str(position.get("direction") or "UNKNOWN").upper()
        by_direction.setdefault(direction, []).append(position)
        by_coin_direction.setdefault((symbol, direction), []).append(position)

    coin_rows = []
    for (symbol, direction), positions in by_coin_direction.items():
        coin_rows.append({
            "symbol": symbol,
            "direction": direction,
            **_trade_metrics(positions),
            "sample_warning": "Exploratory only; fewer than 5 closed trades." if len(positions) < 5 else None,
        })
    coin_rows.sort(key=lambda item: (item["direction"], -item["net_r"], item["symbol"]))

    chronological = sorted(
        trades,
        key=lambda item: int(item[1].get("entry_ts") or item[1].get("timestamp_ms") or 0),
    )
    split_at = int(len(chronological) * 0.70)
    cohorts = {}
    for name, subset in (("first_70_percent", chronological[:split_at]),
                         ("last_30_percent", chronological[split_at:])):
        cohorts[name] = {
            direction: _trade_metrics([p for _, p in subset
                                       if str(p.get("direction") or "").upper() == direction])
            for direction in ("LONG", "SHORT")
        }
        cohorts[name]["all_directions"] = _trade_metrics([p for _, p in subset])

    return {
        "by_direction": {direction: _trade_metrics(positions)
                         for direction, positions in sorted(by_direction.items())},
        "by_symbol_and_direction": coin_rows,
        "chronological_trade_cohorts": cohorts,
        "chronological_split_note": (
            "This split uses realized historical trades, not a fresh signal replay; "
            "do not treat it as independent out-of-sample backtest evidence."
        ),
    }


def stop_diagnostics_by_direction(reviews):
    stop_rows = [item for item in reviews if item.get("exit_reason") == "SL"]
    result = {}
    for direction in ("LONG", "SHORT"):
        subset = [item for item in stop_rows if item.get("direction") == direction]
        stages = {}
        tags = {}
        for item in subset:
            stage = str(item.get("stop_stage") or "unknown")
            stages[stage] = stages.get(stage, 0) + 1
            for tag in (item.get("stop_forensics") or {}).get("tags", []):
                tags[tag] = tags.get(tag, 0) + 1
        result[direction] = {
            "stop_events": len(subset),
            "stop_stages": stages,
            "diagnostic_tags": dict(sorted(tags.items(), key=lambda pair: (-pair[1], pair[0]))),
            "reviewed": sum(item.get("status") == "reviewed" for item in subset),
            "pending_or_missing": sum(item.get("status") != "reviewed" for item in subset),
        }
    return result

def build_report(state, fetcher=fetch_candles, now_ms=None):
    now_ms=int(datetime.now(timezone.utc).timestamp()*1000) if now_ms is None else int(now_ms)
    trades=[]
    for symbol,slot in state.get("symbols",{}).items():
        if not isinstance(slot,dict): continue
        for p in slot.get("history",[]):
            if isinstance(p,dict) and p.get("closed") is True:
                trades.append((str(p.get("symbol") or symbol).lower(),p))
    grouped={}
    for symbol,p in trades:
        grouped.setdefault((symbol,str(p.get("timeframe") or "1h")),[]).append(p)
    candle_cache={}; reviews=[]
    for (symbol,tf),positions in sorted(grouped.items()):
        try:
            rows=closed_candles(fetcher(symbol,tf,500),tf,now_ms)
            candle_cache[(symbol,tf)]={int(c["timestamp_ms"]):c for c in rows}
            ordered=rows
            error=None
        except Exception as exc:
            ordered=[]; error=f"{type(exc).__name__}: {str(exc)[:180]}"
        index_by_ts={int(c["timestamp_ms"]):i for i,c in enumerate(ordered)}
        for p in positions:
            is_sl=p.get("exit_reason")=="SL"
            ts=int(p.get("exit_ts") or 0)
            idx=index_by_ts.get(ts)
            features=candle_features(ordered,idx,p) if idx is not None and idx>20 else None
            entry_ts=int(p.get("entry_ts") or 0)
            entry_idx=index_by_ts.get(entry_ts)
            entry_context=entry_features(ordered,entry_idx,p) if entry_idx is not None else None
            entry_local=datetime.fromtimestamp(entry_ts/1000,timezone.utc).astimezone(TZ) if entry_ts else None
            reviews.append({
                "trace_id":p.get("trace_id") or p.get("trade_id"),
                "symbol":symbol,"timeframe":tf,"direction":p.get("direction"),
                "entry":p.get("entry"),"entry_time_yerevan":entry_local.isoformat() if entry_local else None,
                "exit_time_yerevan":datetime.fromtimestamp(ts/1000,timezone.utc).astimezone(TZ).isoformat() if ts else None,
                "exit_reason":p.get("exit_reason"),"stop_stage":p.get("active_stop_stage"),
                "realized_r":round(float(p.get("realized_r",0)),4),
                "entry_context":entry_context,
                "stop_forensics":features if is_sl else None,
                "status":"reviewed" if features is not None else ("candle_fetch_error" if error else "insufficient_historical_candles"),
                "data_error":error,
            })
    by_symbol={}
    for symbol,p in trades:
        x=by_symbol.setdefault(symbol,{"trades":0,"wins":0,"losses":0,"net_r":0.0,"gross_win_r":0.0,"gross_loss_r":0.0,"long":0,"short":0})
        r=float(p.get("realized_r",0)); x["trades"]+=1; x["net_r"]+=r
        x["wins"]+=int(r>0); x["losses"]+=int(r<0)
        x["gross_win_r"]+=max(0,r); x["gross_loss_r"]+=max(0,-r)
        x["long"]+=int(p.get("direction")=="LONG"); x["short"]+=int(p.get("direction")=="SHORT")
    ranked=[]
    for symbol,x in by_symbol.items():
        pf=x["gross_win_r"]/x["gross_loss_r"] if x["gross_loss_r"] else None
        x.update({"win_rate":round(x["wins"]/x["trades"],4) if x["trades"] else 0,
                  "avg_r":round(x["net_r"]/x["trades"],4) if x["trades"] else 0,
                  "profit_factor":round(pf,4) if pf is not None else None,
                  "net_r":round(x["net_r"],4)})
        x["strong_performer_candidate"]=bool(x["trades"]>=5 and x["net_r"]>0 and x["win_rate"]>=0.60 and pf is not None and pf>=1.5 and x["avg_r"]>=0.20)
        ranked.append({"symbol":symbol,**x})
    ranked.sort(key=lambda x:(x["strong_performer_candidate"],x["net_r"]),reverse=True)
    sl_reviews=[x for x in reviews if x["exit_reason"]=="SL"]
    tag_counts={}
    stop_stage_counts={}
    for item in sl_reviews:
        stage=str(item.get("stop_stage") or "unknown")
        stop_stage_counts[stage]=stop_stage_counts.get(stage,0)+1
        for tag in (item.get("stop_forensics") or {}).get("tags",[]):
            tag_counts[tag]=tag_counts.get(tag,0)+1
    feature_groups={}
    for label, subset in (("winners",[x for x in reviews if x["realized_r"]>0]),("losers",[x for x in reviews if x["realized_r"]<0])):
        contexts=[x["entry_context"] for x in subset if x.get("entry_context")]
        feature_groups[label]={"trades_with_entry_context":len(contexts),
            "trend_aligned_rate":round(sum(bool(x.get("entry_trend_aligned")) for x in contexts)/len(contexts),3) if contexts else None,
            "recent_extreme_chase_rate":round(sum(bool(x.get("entry_chased_recent_extreme")) for x in contexts)/len(contexts),3) if contexts else None,
            "median_entry_volume_ratio":round(med([x["entry_volume_vs_prior20_median"] for x in contexts if x.get("entry_volume_vs_prior20_median") is not None]),3) if contexts else None}
    return {
        "schema_version":1,"generated_at":datetime.fromtimestamp(now_ms/1000,timezone.utc).isoformat(),
        "trade_count":len(trades),"stop_loss_count":len(sl_reviews),
        "stop_exit_stage_counts":stop_stage_counts,
        "initial_stop_loss_count":stop_stage_counts.get("SL",0),
        "breakeven_stop_exit_count":stop_stage_counts.get("BE",0),
        "profit_protecting_stop_exit_count":stop_stage_counts.get("TP1",0),
        "stop_exit_tag_counts":tag_counts,
        "stop_loss_reviewed":sum(x["status"]=="reviewed" for x in sl_reviews),
        "stop_loss_pending_or_missing":sum(x["status"]!="reviewed" for x in sl_reviews),
        "stop_loss_tag_counts":tag_counts,
        "winner_vs_loser_entry_context":feature_groups,
        "strong_performer_criteria":{"min_closed_trades":5,"min_win_rate":0.60,"min_profit_factor":1.5,"min_average_r":0.20,"note":"Exploratory badge only; small samples are not proof of durable edge."},
        "symbol_performance":ranked,\n        "directional_performance":directional_performance(trades),\n        "stop_loss_diagnostics_by_direction":stop_diagnostics_by_direction(reviews),\n        "reviews":reviews,
        "limitations":["OHLCV spike is only a pump/dump-like anomaly, not proof of manipulation.",
                       "News causality is not confirmed without a timestamped news/calendar source.",
                       "Historical candle API retention can leave older trades unreviewed.",
                       "This report is research-only and does not place orders."]
    }

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--state",default="data/htma_position_state.json"); ap.add_argument("--output",default="data/htma_trade_forensics.json"); a=ap.parse_args()
    state=json.loads(Path(a.state).read_text(encoding="utf-8")); report=build_report(state)
    path=Path(a.output); path.parent.mkdir(parents=True,exist_ok=True); path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="reviews"},ensure_ascii=False,indent=2))
if __name__=="__main__": main()
