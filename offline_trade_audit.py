#!/usr/bin/env python3
"""Read-only offline MAE/MFE and deterministic chart audit for Run #6.

Does not import or modify strategy logic beyond reusing the existing public XT
kline downloader. Inputs are immutable Run #6 artifacts; outputs go to reports/.
"""
import argparse, csv, json, math, os, sys, hashlib
from collections import defaultdict
from pathlib import Path

import backtest_xt as bt

IV = 15 * 60 * 1000
HOUR = 60 * 60 * 1000
DAY = 24 * HOUR
METHODS = ("BREAKOUT_RETEST", "ORDER_BLOCK")
LABELS = ("تایید کامل چارت", "مبهم/مرزی", "خطای تشخیص کد")
EXIT_WIN = {"TP", "TP1", "TP2"}
NUMERIC = ("entry_ms", "close_ms", "entry", "exit", "stop_pct", "target_r",
           "cost_multiplier", "r_gross", "r_net", "fee_cost_r",
           "slippage_cost_r", "funding_cost_r", "zone_low", "zone_high")

def truth(v):
    return str(v).strip().lower() in ("true", "1", "yes")

def load_trades(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in NUMERIC:
            try: r[k] = float(r[k]) if r.get(k, "") not in ("", None) else None
            except (TypeError, ValueError): r[k] = None
        r["combined_portfolio_selected"] = truth(r.get("combined_portfolio_selected"))
        r["cost_multiplier"] = r.get("cost_multiplier")
        r["target_r"] = r.get("target_r")
    return rows

def is_oos(t, split_ms):
    return t["entry_ms"] is not None and t["entry_ms"] >= split_ms

def merge_ranges(ranges):
    out = []
    for a, b in sorted(ranges):
        if not out or a > out[-1][1]:
            out.append([a, b])
        else:
            out[-1][1] = max(out[-1][1], b)
    return [(a, b) for a, b in out]

def fetch_market_data(trades, cache_dir):
    os.makedirs(cache_dir, exist_ok=True)
    by_symbol = defaultdict(list)
    for t in trades:
        start = ((int(t["entry_ms"]) - 72 * HOUR) // HOUR) * HOUR
        end = int(t["close_ms"]) + 4 * HOUR
        by_symbol[t["symbol"]].append((start, end))
    data = {}
    for symbol, windows in sorted(by_symbol.items()):
        cache = Path(cache_dir) / f"{symbol}.json"
        rows_by_time = {}
        if cache.exists():
            try:
                for row in json.loads(cache.read_text()):
                    rows_by_time[int(row["time"])] = row
            except Exception:
                rows_by_time = {}
        for start, end in merge_ranges(windows):
            # Fetch only uncovered portions; existing cached candles are retained.
            missing = []
            cursor = start
            while cursor < end:
                if cursor not in rows_by_time:
                    run_start = cursor
                    while cursor < end and cursor not in rows_by_time:
                        cursor += IV
                    missing.append((run_start, min(cursor, end)))
                else:
                    cursor += IV
            for a, b in missing:
                for row in bt.fetch_klines_range(symbol, a, b):
                    rows_by_time[int(row["time"])] = row
        rows = [rows_by_time[k] for k in sorted(rows_by_time)]
        cache.write_text(json.dumps(rows, separators=(",", ":")))
        data[symbol] = rows
        print(f"[DATA] {symbol}: {len(rows)} cached 15m candles")
    return data

def resample_complete_1h(rows):
    buckets = defaultdict(list)
    for r in rows:
        ts = int(r["time"])
        buckets[(ts // HOUR) * HOUR].append(r)
    out = []
    for hour, group in sorted(buckets.items()):
        group.sort(key=lambda x: x["time"])
        expected = [hour + j * IV for j in range(4)]
        if [int(x["time"]) for x in group] != expected:
            continue
        out.append({"time": hour, "open": float(group[0]["open"]),
                    "high": max(float(x["high"]) for x in group),
                    "low": min(float(x["low"]) for x in group),
                    "close": float(group[-1]["close"]),
                    "volume": sum(float(x.get("volume", 0)) for x in group)})
    return out

def candle_window(rows, trade):
    entry, close = int(trade["entry_ms"]), int(trade["close_ms"])
    reason = str(trade["exit_reason"])
    # SL/TP close_ms is the OPEN time of the intrabar exit candle.
    # TIME_EXIT close_ms is the CLOSE time; its candle open must be strictly earlier.
    if reason == "TIME_EXIT":
        return [x for x in rows if entry <= int(x["time"]) < close]
    return [x for x in rows if entry <= int(x["time"]) <= close]

def enrich(trade, rows):
    t = dict(trade)
    entry = float(t["entry"])
    risk = entry * float(t["stop_pct"])
    if not math.isfinite(risk) or risk <= 0:
        raise ValueError(f"invalid risk distance for {t['signal_id']}")
    bars = candle_window(rows, t)
    if not bars:
        raise ValueError(f"no in-trade candles for {t['signal_id']}")
    highs = [float(x["high"]) for x in bars]
    lows = [float(x["low"]) for x in bars]
    if t["side"] == "LONG":
        mfe = max(0.0, (max(highs) - entry) / risk)
        mae = max(0.0, (entry - min(lows)) / risk)
        sl = entry - risk
        tp = entry + risk * float(t["target_r"])
    else:
        mfe = max(0.0, (entry - min(lows)) / risk)
        mae = max(0.0, (max(highs) - entry) / risk)
        sl = entry + risk
        tp = entry - risk * float(t["target_r"])
    t.update({"risk_unit": risk, "sl_reconstructed": sl, "tp_reconstructed": tp,
              "mfe_r": mfe, "mae_r": mae,
              "holding_bars": max(0, (int(t["close_ms"]) - int(t["entry_ms"])) // IV),
              "candles_in_trade": len(bars),
              "first_candle_ms": int(bars[0]["time"]),
              "last_candle_ms": int(bars[-1]["time"])})
    # Exit-price/time consistency audit.
    exit_px = float(t["exit"])
    last = bars[-1]
    if t["exit_reason"] == "TIME_EXIT":
        t["exit_price_in_last_candle_range"] = (
            float(last["low"]) - 1e-8 <= exit_px <= float(last["high"]) + 1e-8)
        t["exit_close_abs_error"] = abs(exit_px - float(last["close"]))
    else:
        t["exit_price_in_last_candle_range"] = (
            float(last["low"]) - 1e-8 <= exit_px <= float(last["high"]) + 1e-8)
        t["exit_close_abs_error"] = None
    t["same_bar_tp_sl_conflict"] = (
        t["exit_reason"] == "SL" and mfe >= float(t["target_r"]))
    return t

def sort_entry(t):
    return (int(t["entry_ms"]), str(t["symbol"]), str(t["signal_id"]))

def choose_samples(rows, method):
    base = [t for t in rows if t["strategy"] == method]
    wins = [t for t in base if t["exit_reason"] in EXIT_WIN and float(t["r_net"]) > 0]
    wins.sort(key=lambda t: (t["mae_r"], t["holding_bars"], *sort_entry(t)))
    clean = wins[:5]
    early = [t for t in base if t["exit_reason"] == "SL" and t["holding_bars"] < 3]
    early.sort(key=lambda t: (t["mfe_r"], t["holding_bars"], -t["mae_r"], *sort_entry(t)))
    fast = early[:5]
    used = {t["signal_id"] for t in clean + fast}
    near = [t for t in base if t["exit_reason"] not in EXIT_WIN and t["signal_id"] not in used]
    near.sort(key=lambda t: (-t["mfe_r"], t["mae_r"], *sort_entry(t)))
    near = near[:5]
    for t in near:
        t["audit_flag"] = "SAME_BAR_TP_SL_CONFLICT" if t["same_bar_tp_sl_conflict"] else ""
    groups = [("CLEAN_WIN", clean), ("IMMEDIATE_STOP", fast), ("NEAR_MISS", near)]
    for name, group in groups:
        if len(group) != 5:
            raise ValueError(f"{method} {name}: expected 5, found {len(group)}")
    ids = [t["signal_id"] for _, group in groups for t in group]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate sample in {method}")
    return groups

def stats_2r(rows):
    fields = ["mfe_r", "mae_r", "r_gross", "r_net", "fee_cost_r",
              "slippage_cost_r", "funding_cost_r"]
    result = {"n": len(rows), "by_exit": {}}
    for reason in ("TP1", "TP2", "TP", "SL", "TIME_EXIT"):
        group = [x for x in rows if x["exit_reason"] == reason]
        if not group: continue
        result["by_exit"][reason] = {"n": len(group)}
        for f in fields:
            vals = [float(x[f]) for x in group if x.get(f) is not None]
            if vals:
                vals_sorted = sorted(vals)
                result["by_exit"][reason][f] = {
                    "mean": sum(vals)/len(vals),
                    "p50": vals_sorted[len(vals_sorted)//2],
                    "p90": vals_sorted[min(len(vals_sorted)-1, math.ceil(.9*len(vals_sorted))-1)],
                    "min": vals_sorted[0], "max": vals_sorted[-1]}
    for f in ("mfe_r", "mae_r"):
        vals = sorted(float(x[f]) for x in rows)
        if vals:
            result[f] = {"mean": sum(vals)/len(vals), "p25": vals[int(.25*(len(vals)-1))],
                         "p50": vals[len(vals)//2], "p75": vals[int(.75*(len(vals)-1))],
                         "p90": vals[min(len(vals)-1, math.ceil(.9*len(vals))-1)]}
    return result

def draw_candle_chart(ax, rows, title):
    import matplotlib.dates as mdates
    from matplotlib.patches import Rectangle
    from datetime import datetime, timezone
    for r in rows:
        x = mdates.date2num(datetime.fromtimestamp(r["time"]/1000, timezone.utc))
        o,h,l,c = map(float, (r["open"],r["high"],r["low"],r["close"]))
        ax.vlines(x, l, h, linewidth=.7)
        bottom, height = min(o,c), max(abs(c-o), 1e-12)
        ax.add_patch(Rectangle((x-.006, bottom), .012, height,
                               fill=(c>=o), alpha=.55, linewidth=.5))
    ax.xaxis_date()
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M", tz=timezone.utc))
    ax.grid(True, alpha=.2)
    ax.set_title(title)

def make_chart(t, market, out_dir, group):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from datetime import datetime, timezone
    entry, close = int(t["entry_ms"]), int(t["close_ms"])
    all_rows = market[t["symbol"]]
    left, right = entry - 72*HOUR, close + 4*HOUR
    rows15 = [x for x in all_rows if left <= x["time"] <= right]
    rows1h = [x for x in resample_complete_1h(rows15) if left <= x["time"] <= right]
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(15, 10))
    draw_candle_chart(ax1, rows1h, f'{t["signal_id"]} | {t["symbol"]} {t["side"]} 1H | {t["strategy"]} | {group}')
    draw_candle_chart(ax2, rows15, f'{t["signal_id"]} | {t["symbol"]} {t["side"]} 15m | {t["exit_reason"]}')
    for ax in (ax1, ax2):
        ax.axvline(mdates.date2num(datetime.fromtimestamp(entry/1000, timezone.utc)), linestyle="--", linewidth=1, label="Entry")
        ax.axvline(mdates.date2num(datetime.fromtimestamp(close/1000, timezone.utc)), linestyle="-.", linewidth=1, label="Exit")
        ax.axhline(float(t["entry"]), linestyle="-", linewidth=.9, label="Entry price")
        ax.axhline(float(t["sl_reconstructed"]), linestyle=":", linewidth=1, label="SL")
        ax.axhline(float(t["tp_reconstructed"]), linestyle=":", linewidth=1, label="TP")
        if t.get("zone_low") is not None and t.get("zone_high") is not None:
            ax.axhspan(float(t["zone_low"]), float(t["zone_high"]), alpha=.12, label="OB / pivot zone")
        ax.legend(loc="upper left", fontsize=7, ncol=4)
    fig.tight_layout()
    safe = hashlib.sha1(t["signal_id"].encode()).hexdigest()[:10]
    path = Path(out_dir) / "charts" / f'{t["strategy"]}_{group}_{safe}.png'
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)
    return str(path)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--csv", required=True)
    p.add_argument("--json", required=True)
    p.add_argument("--out", default="reports/offline_audit")
    p.add_argument("--cache", default="reports/xt_kline_cache")
    a = p.parse_args()
    report = json.loads(Path(a.json).read_text())
    split_ms = int(report["period_start_utc_ms"] + (report["period_end_utc_ms"] - report["period_start_utc_ms"]) * 0.60)
    raw = load_trades(a.csv)
    base15 = [t for t in raw if is_oos(t, split_ms) and t["cost_multiplier"] == 1.0
              and t["target_r"] == 1.5 and t["combined_portfolio_selected"]
              and t["strategy"] in METHODS]
    base2 = [t for t in raw if is_oos(t, split_ms) and t["cost_multiplier"] == 1.0
             and t["target_r"] == 2.0 and t["combined_portfolio_selected"]
             and t["strategy"] == "ORDER_BLOCK"]
    if len([x for x in base15 if x["strategy"]=="BREAKOUT_RETEST"]) != 857:
        raise ValueError("Run #6 filter mismatch: expected 857 Breakout & Retest trades")
    if len([x for x in base15 if x["strategy"]=="ORDER_BLOCK"]) != 150:
        raise ValueError("Run #6 filter mismatch: expected 150 Order Block trades")
    if len(base2) != 116:
        raise ValueError(f"Run #6 2R filter mismatch: expected 116 OB trades, got {len(base2)}")
    market = fetch_market_data(base15 + base2, a.cache)
    enriched15 = [enrich(t, market[t["symbol"]]) for t in base15]
    enriched2 = [enrich(t, market[t["symbol"]]) for t in base2]
    sl_checks = [x for x in enriched15 + enriched2 if x["exit_reason"] == "SL"]
    below99 = [x for x in sl_checks if x["mae_r"] < .99]
    below95 = [x for x in sl_checks if x["mae_r"] < .95]
    if below95:
        raise ValueError(f"MAE boundary sanity failed: {len(below95)} SL trades have MAE < 0.95R")
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    selections, chart_rows = [], []
    for method in METHODS:
        groups = choose_samples(enriched15, method)
        for group_name, group in groups:
            for t in group:
                t["sample_group"] = group_name
                t["audit_label"] = ""
                t["chart_path"] = make_chart(t, market, out, group_name)
                selections.append(t); chart_rows.append(t)
    def write_csv(path, rows):
        if not rows: return
        keys = sorted({k for r in rows for k in r})
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    write_csv(out/"selected_30_samples.csv", selections)
    write_csv(out/"order_block_2r_all_116_mae_mfe.csv", enriched2)
    summary = {
        "source_split_ms": split_ms, "base_1_5r_counts": {
            m: sum(x["strategy"]==m for x in base15) for m in METHODS},
        "order_block_2r_n": len(enriched2),
        "order_block_2r_statistics": stats_2r(enriched2),
        "sl_mae_sanity": {"sl_count":len(sl_checks), "below_0_99r":len(below99),
                          "below_0_95r":len(below95),
                          "examples_below_0_99r":[x["signal_id"] for x in below99[:20]]},
        "sample_counts": {m: {g:sum(x["strategy"]==m and x["sample_group"]==g for x in selections)
                              for g in ("CLEAN_WIN","IMMEDIATE_STOP","NEAR_MISS")} for m in METHODS},
        "samples": [{k:t.get(k) for k in ("signal_id","symbol","strategy","side","sample_group",
                     "entry_ms","close_ms","exit_reason","holding_bars","mfe_r","mae_r","r_net",
                     "same_bar_tp_sl_conflict","audit_flag","chart_path","audit_label")}
                    for t in selections],
        "visual_labels_pending": True,
        "holdout_used": False,
        "strategy_files_modified": False,
    }
    (out/"offline_audit_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    write_csv(out/"visual_labels_to_complete.csv", [
        { "signal_id":t["signal_id"], "symbol":t["symbol"], "strategy":t["strategy"],
          "sample_group":t["sample_group"], "chart_path":t["chart_path"],
          "audit_label":"", "code_rule_violation":"", "review_notes":"" } for t in selections])
    print(json.dumps({"summary":str(out/"offline_audit_summary.json"),
                      "samples":str(out/"selected_30_samples.csv"),
                      "charts":30, "ob_2r_trades":len(enriched2),
                      "sl_below_0_99r":len(below99), "sl_below_0_95r":len(below95)},
                     ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
