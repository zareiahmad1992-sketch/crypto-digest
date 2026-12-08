#!/usr/bin/env python3
"""Read-only exit-candle excursion diagnostic for immutable Run #6 trades.

Separates completed pre-exit candles from the ambiguous OHLC range of an
intrabar SL/TP exit candle. Does not modify strategy or backtest code.
"""
import argparse, csv, json
from pathlib import Path

import offline_trade_audit as audit

def excursion(bars, side, entry, risk):
    if not bars:
        return 0.0, 0.0
    highs = [float(x["high"]) for x in bars]
    lows = [float(x["low"]) for x in bars]
    if side == "LONG":
        return max(0.0, (max(highs)-entry)/risk), max(0.0, (entry-min(lows))/risk)
    return max(0.0, (entry-min(lows))/risk), max(0.0, (max(highs)-entry)/risk)

def diagnose(t, market):
    bars = audit.candle_window(market[t["symbol"]], t)
    reason = str(t["exit_reason"])
    entry, exit_px, risk = float(t["entry"]), float(t["exit"]), float(t["risk_unit"])
    # For SL/TP, close_ms identifies the OPEN of the intrabar exit candle.
    # For TIME_EXIT, close_ms is the close time, so the last candle is fully
    # part of the live trade and is not excluded.
    intrabar_exit = reason != "TIME_EXIT"
    pre = bars[:-1] if intrabar_exit else bars
    exit_bar = bars[-1] if intrabar_exit else None
    pre_mfe, pre_mae = excursion(pre, t["side"], entry, risk)
    full_mfe, full_mae = excursion(bars, t["side"], entry, risk)
    exit_mfe, exit_mae = excursion([exit_bar], t["side"], entry, risk) if exit_bar else (0.0, 0.0)
    exit_fill_r = abs(entry-exit_px)/risk
    # A conservative known-in-trade excursion: completed candles plus the
    # actual exit fill. The remainder of an intrabar exit candle is ambiguous.
    if reason == "SL":
        known_mfe = pre_mfe
        known_mae = max(pre_mae, exit_fill_r)
    elif intrabar_exit:
        known_mfe = max(pre_mfe, exit_fill_r)
        known_mae = pre_mae
    else:
        known_mfe, known_mae = full_mfe, full_mae
    out = dict(t)
    out.update({
        "pre_exit_completed_mfe_r": pre_mfe,
        "pre_exit_completed_mae_r": pre_mae,
        "exit_candle_full_mfe_r": exit_mfe,
        "exit_candle_full_mae_r": exit_mae,
        "exit_fill_distance_r": exit_fill_r,
        "known_in_trade_mfe_r": known_mfe,
        "known_in_trade_mae_r": known_mae,
        "mae_exit_candle_excess_r": max(0.0, full_mae-known_mae),
        "mfe_exit_candle_excess_r": max(0.0, full_mfe-known_mfe),
        "exit_candle_open_ms": int(exit_bar["time"]) if exit_bar else "",
        "exit_candle_open": float(exit_bar["open"]) if exit_bar else "",
        "exit_candle_high": float(exit_bar["high"]) if exit_bar else "",
        "exit_candle_low": float(exit_bar["low"]) if exit_bar else "",
        "exit_candle_close": float(exit_bar["close"]) if exit_bar else "",
        "intrabar_exit_candle_excluded": intrabar_exit,
    })
    return out

def select_groups(rows, method):
    base=[x for x in rows if x["strategy"]==method]
    wins=[x for x in base if x["exit_reason"] in audit.EXIT_WIN and float(x["r_net"])>0]
    wins.sort(key=lambda x:(x["known_in_trade_mae_r"],x["holding_bars"],*audit.sort_entry(x)))
    clean=wins[:5]
    early=[x for x in base if x["exit_reason"]=="SL" and x["holding_bars"]<3]
    early.sort(key=lambda x:(x["known_in_trade_mfe_r"],x["holding_bars"],-x["known_in_trade_mae_r"],*audit.sort_entry(x)))
    fast=early[:5]
    used={x["signal_id"] for x in clean+fast}
    near=[x for x in base if x["exit_reason"] not in audit.EXIT_WIN and x["signal_id"] not in used]
    near.sort(key=lambda x:(-x["known_in_trade_mfe_r"],x["known_in_trade_mae_r"],*audit.sort_entry(x)))
    return {"CLEAN_WIN":clean,"IMMEDIATE_STOP":fast,"NEAR_MISS":near[:5]}

def write_csv(path, rows):
    if not rows: return
    keys=sorted({k for r in rows for k in r})
    with open(path,"w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=keys); w.writeheader(); w.writerows(rows)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--csv",required=True)
    p.add_argument("--json",required=True)
    p.add_argument("--audit-dir",default="reports/offline_audit")
    p.add_argument("--cache",default="reports/xt_kline_cache")
    p.add_argument("--out",default="reports/exit_candle_diagnostic")
    a=p.parse_args()
    report=json.loads(Path(a.json).read_text())
    split=int(report["period_start_utc_ms"]+(report["period_end_utc_ms"]-report["period_start_utc_ms"])*.60)
    raw=audit.load_trades(a.csv)
    base15=[t for t in raw if audit.is_oos(t,split) and t["cost_multiplier"]==1.0 and t["target_r"]==1.5 and t["combined_portfolio_selected"] and t["strategy"] in audit.METHODS]
    base2=[t for t in raw if audit.is_oos(t,split) and t["cost_multiplier"]==1.0 and t["target_r"]==2.0 and t["combined_portfolio_selected"] and t["strategy"]=="ORDER_BLOCK"]
    if len(base15)!=1007 or len(base2)!=116:
        raise ValueError(f"source population mismatch: 1.5R={len(base15)}, 2R={len(base2)}")
    market=audit.fetch_market_data(base15+base2,a.cache)
    diag15=[diagnose(audit.enrich(t,market[t["symbol"]]),market) for t in base15]
    diag2=[diagnose(audit.enrich(t,market[t["symbol"]]),market) for t in base2]
    out=Path(a.out); out.mkdir(parents=True,exist_ok=True)
    write_csv(out/"order_block_2r_exit_candle_diagnostic.csv",diag2)
    write_csv(out/"selected_1_5r_exit_candle_diagnostic.csv",diag15)
    summary={}
    for label,rows in (("1_5r_selected",diag15),("order_block_2r",diag2)):
        sl=[x for x in rows if x["exit_reason"]=="SL"]
        summary[label]={
            "n":len(rows),"sl_n":len(sl),
            "sl_mae_full_ohlc_over_exit_fill_by_0_01r":sum(x["mae_r"]>x["exit_fill_distance_r"]+.01 for x in sl),
            "sl_mae_full_ohlc_over_exit_fill_by_0_10r":sum(x["mae_r"]>x["exit_fill_distance_r"]+.10 for x in sl),
            "sl_mae_full_ohlc_max_r":max((x["mae_r"] for x in sl),default=None),
            "sl_known_in_trade_mae_max_r":max((x["known_in_trade_mae_r"] for x in sl),default=None),
            "sl_exit_candle_excess_max_r":max((x["mae_exit_candle_excess_r"] for x in sl),default=None),
            "sl_single_candle_n":sum(x["candles_in_trade"]==1 for x in sl),
        }
    original_path=Path(a.audit_dir)/"selected_30_samples.csv"
    original=list(csv.DictReader(original_path.open(encoding="utf-8-sig")))
    original_ids={(x["strategy"],x["sample_group"],x["signal_id"]) for x in original}
    comparisons=[]
    for method in audit.METHODS:
        groups=select_groups(diag15,method)
        for group,items in groups.items():
            if len(items)!=5: raise ValueError(f"{method} {group}: corrected selection has {len(items)} rows")
            for rank,x in enumerate(items,1):
                key=(method,group,x["signal_id"])
                comparisons.append({"strategy":method,"sample_group":group,"rank_corrected":rank,
                    "signal_id":x["signal_id"],"symbol":x["symbol"],
                    "was_in_original_30":key in original_ids,
                    "original_mae_r":x["mae_r"],"original_mfe_r":x["mfe_r"],
                    "known_in_trade_mae_r":x["known_in_trade_mae_r"],
                    "known_in_trade_mfe_r":x["known_in_trade_mfe_r"],
                    "exit_candle_mae_excess_r":x["mae_exit_candle_excess_r"]})
    write_csv(out/"sample_selection_impact.csv",comparisons)
    summary["sample_selection_impact"]={
        "original_30_ids_retained":sum(x["was_in_original_30"] for x in comparisons),
        "total":len(comparisons),
        "fet_34r_trade_in_original_30":any("fet_usdt|ORDER_BLOCK|SHORT|1795441500000" in x["signal_id"] and x["was_in_original_30"] for x in comparisons),
        "fet_34r_trade_in_corrected_30":any("fet_usdt|ORDER_BLOCK|SHORT|1795441500000" in x["signal_id"] for x in comparisons),
        "replacements":[x for x in comparisons if not x["was_in_original_30"]],
    }
    (out/"exit_candle_diagnostic_summary.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False))
    print(json.dumps(summary,indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
