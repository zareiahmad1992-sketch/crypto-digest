#!/usr/bin/env python3
"""Read-only candle audit for the four Run #58 A_next_open baseline setups.

This script downloads only historical OHLCV candles and re-evaluates the
recorded signal timestamps with the frozen research functions. It does not
change strategy parameters, submit orders, or access Holdout data.
"""
import argparse
import bisect
import csv
import json
import os
from datetime import datetime, timezone

import backtest_xt as bt
import futures_alerts as fa
from htf1h_smc15m_research import H1, IV, resample_1h, build_h1_state
from htf1h_ob_ichimoku_fib import (
    atr, ichimoku_filter_15m, volume_confirmed, local_bos_15m,
    confirm_15m_entry, structural_stop, stop_distance_ok,
    fibonacci_targets,
)

def as_int(row, key):
    value = row.get(key)
    return int(value) if value not in (None, "") else None

def near(a, b, tol=1e-9):
    try:
        return abs(float(a) - float(b)) <= max(tol, abs(float(b)) * 1e-8)
    except (TypeError, ValueError):
        return False

def iso(ms):
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat()

def mark_events(candle_time, trade):
    labels = []
    mapping = (
        ("ob_time_1h", "OB_1H"),
        ("ob_available_ms", "OB_AVAILABLE"),
        ("zone_touch_time", "PRIOR_OB_TOUCH"),
        ("trigger_ms", "BOS_SIGNAL_CLOSE"),
        ("entry_ms", "ENTRY_OPEN"),
        ("tp1_touch_ms", "TP1_TOUCH"),
        ("tp2_touch_ms", "TP2_TOUCH"),
        ("tp3_touch_ms", "TP3_TOUCH"),
        ("initial_stop_touch_ms", "INITIAL_SL_TOUCH"),
        ("close_ms", "TRADE_CLOSE"),
    )
    for key, label in mapping:
        if as_int(trade, key) == int(candle_time):
            labels.append(label)
    return "|".join(labels)

def audit_trade(trade):
    symbol = trade["symbol"]
    ob_time = as_int(trade, "ob_time_1h")
    entry_ms = as_int(trade, "entry_ms")
    close_ms = as_int(trade, "close_ms")
    trigger_ms = as_int(trade, "trigger_ms")
    if not all((ob_time, entry_ms, close_ms, trigger_ms)):
        raise ValueError(f"Missing required timestamps for {trade.get('setup_id')}")

    # 120 closed 1H bars of warm-up cover the OB, confirmed swings, ATR,
    # trendline/SR context, and 15m Ichimoku/volume history.
    start_ms = ob_time - 120 * H1
    end_ms = close_ms + IV
    candles = bt.fetch_klines_range(symbol, start_ms, end_ms)
    if not candles:
        raise RuntimeError(f"No OHLCV candles returned for {symbol} {trade['setup_id']}")

    times = [int(x["time"]) for x in candles]
    gaps = [((times[i] - times[i-1]) // IV) for i in range(1, len(times))
            if times[i] - times[i-1] != IV]
    h1 = resample_1h(candles)
    hour_ends = [int(x["time"]) + H1 for x in h1]
    hi = bisect.bisect_right(hour_ends, trigger_ms) - 1
    state = build_h1_state(h1, hi) if hi >= 80 else None

    signal_open_ms = trigger_ms - IV
    signal_idx = bisect.bisect_left(times, signal_open_ms)
    entry_idx = bisect.bisect_left(times, entry_ms)
    signal_bar = candles[signal_idx] if signal_idx < len(candles) and times[signal_idx] == signal_open_ms else None
    entry_bar = candles[entry_idx] if entry_idx < len(candles) and times[entry_idx] == entry_ms else None

    result = {
        "setup_id": trade["setup_id"], "symbol": symbol, "side": trade["side"],
        "recorded": {
            key: trade.get(key) for key in (
                "ob_time_1h", "ob_available_ms", "ob_high_1h", "ob_low_1h",
                "zone_touch_time", "trigger_ms", "bos_level_15m", "entry_ms",
                "entry", "initial_stop_price", "fib_tp1", "fib_tp2", "fib_tp3",
                "tp1_touch_ms", "tp2_touch_ms", "tp3_touch_ms",
                "initial_stop_touch_ms", "close_ms", "exit_reason",
                "r_gross", "r_net", "ambiguous_same_bar",
            )
        },
        "download": {
            "candles_15m": len(candles), "candles_1h_complete": len(h1),
            "missing_15m_intervals": len(gaps), "missing_interval_multiples": gaps[:100],
            "first_15m_utc": iso(times[0]), "last_15m_utc": iso(times[-1]),
        },
        "reconstruction": {},
        "event_path": [],
    }

    if state is None:
        result["reconstruction"] = {"state_reconstructed": False, "reason": "No 1H state at recorded trigger"}
    else:
        first_possible = bisect.bisect_left(times, int(state["ob_available_ms"]))
        prior_touches = [
            int(c["time"]) for c in candles[first_possible:signal_idx]
            if float(c["low"]) <= float(state["ob"]["high"])
            and float(c["high"]) >= float(state["ob"]["low"])
        ]
        prior_touch = prior_touches[0] if prior_touches else None
        recent = candles[max(0, signal_idx - 79):signal_idx + 1] if signal_bar else []
        entry = float(entry_bar["open"]) if entry_bar else None
        atr15 = atr(candles, 14, signal_idx) if signal_bar else None
        ichi_ok = ichimoku_filter_15m(recent, trade["side"]) if recent else False
        volume_ok = volume_confirmed(recent, 1.1, 20) if recent else False
        bos_ok, bos_level = local_bos_15m(recent, trade["side"]) if recent else (False, None)
        signal = None
        if recent and entry is not None and atr15 and prior_touch is not None:
            signal = confirm_15m_entry(
                recent, state["ob"], trade["side"], entry, atr15,
                volume_multiple=1.1, volume_period=20,
                valid_from_ms=int(state["ob_available_ms"]),
                prior_touch_time=prior_touch,
            )
        stop, stop_pct = structural_stop(
            entry if entry is not None else float(trade["entry"]),
            state["ob"], trade["side"], state["atr_1h"], buffer_atr=0.25,
            support=state.get("support_1h"), resistance=state.get("resistance_1h"),
        )
        fib = fibonacci_targets(state["swing_start"], state["swing_end"], trade["side"])
        result["reconstruction"] = {
            "state_reconstructed": True,
            "side_match": state["side"] == trade["side"],
            "ob_time_match": int(state["ob"]["time"]) == ob_time,
            "ob_available_match": int(state["ob_available_ms"]) == as_int(trade, "ob_available_ms"),
            "ob_high_match": near(state["ob"]["high"], trade["ob_high_1h"]),
            "ob_low_match": near(state["ob"]["low"], trade["ob_low_1h"]),
            "impulse_start_match": int(state["impulse_start_ms"]) == as_int(trade, "fib_impulse_start_ms"),
            "impulse_end_match": int(state["impulse_end_ms"]) == as_int(trade, "fib_impulse_end_ms"),
            "first_prior_touch_ms": prior_touch,
            "prior_touch_match": prior_touch == as_int(trade, "zone_touch_time"),
            "signal_bar_found": signal_bar is not None,
            "entry_bar_found": entry_bar is not None,
            "entry_open_match": entry is not None and near(entry, trade["entry"], tol=1e-8),
            "ichimoku_pass": ichi_ok,
            "volume_pass": volume_ok,
            "bos_pass": bos_ok,
            "bos_level_reconstructed": bos_level,
            "bos_level_match": bos_level is not None and near(bos_level, trade.get("bos_level_15m")),
            "confirm_15m_entry_pass": signal is not None,
            "entry_edge_distance_atr": signal.get("entry_edge_distance_atr") if signal else None,
            "stop_reconstructed": stop,
            "stop_match": near(stop, trade["initial_stop_price"], tol=1e-8),
            "stop_pct": stop_pct,
            "stop_distance_gate_pass": stop_distance_ok(stop_pct, 0.008, 0.035),
            "fib_tp1_reconstructed": fib[1.382],
            "fib_tp2_reconstructed": fib[1.5],
            "fib_tp3_reconstructed": fib[1.618],
            "fib_targets_match": all((
                near(fib[1.382], trade["fib_tp1"], tol=1e-8),
                near(fib[1.5], trade["fib_tp2"], tol=1e-8),
                near(fib[1.618], trade["fib_tp3"], tol=1e-8),
            )),
        }

    # Independent OHLC touch timeline for the recorded stop and Fibonacci levels.
    entry_price = float(trade["entry"])
    stop_price = float(trade["initial_stop_price"])
    targets = [float(trade["fib_tp1"]), float(trade["fib_tp2"]), float(trade["fib_tp3"])]
    path = [c for c in candles if entry_ms <= int(c["time"]) <= close_ms]
    first_hits = {"SL": None, "TP1": None, "TP2": None, "TP3": None}
    for c in path:
        t = int(c["time"])
        if trade["side"] == "LONG":
            sl_hit = float(c["low"]) <= stop_price
            tp_hits = [float(c["high"]) >= target for target in targets]
        else:
            sl_hit = float(c["high"]) >= stop_price
            tp_hits = [float(c["low"]) <= target for target in targets]
        if sl_hit and first_hits["SL"] is None:
            first_hits["SL"] = t
        for i, hit in enumerate(tp_hits, 1):
            if hit and first_hits[f"TP{i}"] is None:
                first_hits[f"TP{i}"] = t
        hit_labels = []
        if sl_hit: hit_labels.append("INITIAL_SL_PRICE_TOUCHED")
        hit_labels.extend([f"TP{i}_PRICE_TOUCHED" for i, hit in enumerate(tp_hits, 1) if hit])
        if hit_labels:
            result["event_path"].append({
                "time_ms": t, "time_utc": iso(t), "open": c["open"],
                "high": c["high"], "low": c["low"], "close": c["close"],
                "events": hit_labels,
                "same_candle_sl_and_tp": bool(sl_hit and any(tp_hits)),
            })
    result["ohlc_first_touch_times"] = {
        key: (iso(value) if value is not None else None) for key, value in first_hits.items()
    }
    result["ohlc_event_matches_csv"] = {
        "SL": first_hits["SL"] == as_int(trade, "initial_stop_touch_ms"),
        "TP1": first_hits["TP1"] == as_int(trade, "tp1_touch_ms"),
        "TP2": first_hits["TP2"] == as_int(trade, "tp2_touch_ms"),
        "TP3": first_hits["TP3"] == as_int(trade, "tp3_touch_ms"),
    }

    return result, candles, h1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="run58_artifact/htf1h_smc15m_trades.csv")
    ap.add_argument("--out", default="reports/run58_candle_audit.json")
    ap.add_argument("--candles-out", default="reports/run58_15m_candles.csv")
    ap.add_argument("--hourly-out", default="reports/run58_1h_candles.csv")
    args = ap.parse_args()

    with open(args.csv, newline="", encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f))
    trades = [r for r in all_rows if r.get("cost_scenario") == "1.0x" and r.get("entry_model") == "A_next_open"]
    if len(trades) != 4:
        raise SystemExit(f"Expected exactly 4 A_next_open 1.0x trades, found {len(trades)}")

    summaries, candle_rows, hourly_rows = [], [], []
    for trade in trades:
        summary, candles, h1 = audit_trade(trade)
        summaries.append(summary)
        for c in candles:
            t = int(c["time"])
            candle_rows.append({
                "setup_id": trade["setup_id"], "symbol": trade["symbol"], "side": trade["side"],
                "time_ms": t, "time_utc": iso(t), "open": c["open"], "high": c["high"],
                "low": c["low"], "close": c["close"], "volume": c["volume"],
                "event_markers": mark_events(t, trade),
            })
        for c in h1:
            t = int(c["time"])
            if t >= as_int(trade, "ob_time_1h") - 80 * H1 and t <= as_int(trade, "close_ms"):
                hourly_rows.append({
                    "setup_id": trade["setup_id"], "symbol": trade["symbol"], "side": trade["side"],
                    "time_ms": t, "time_utc": iso(t), "open": c["open"], "high": c["high"],
                    "low": c["low"], "close": c["close"], "volume": c["volume"],
                    "event_markers": "OB_1H" if t == as_int(trade, "ob_time_1h") else "",
                })

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({
            "source_run_id": 48058049556,
            "source_commit": "87bcfb5b7c097547a2b84f91b65295ace26cacf9",
            "mode": "read-only historical OHLCV reconstruction; no strategy changes; no live orders; no Holdout",
            "trades": summaries,
        }, f, ensure_ascii=False, indent=2)

    for path, rows in ((args.candles_out, candle_rows), (args.hourly_out, hourly_rows)):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        fields = list(rows[0]) if rows else []
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    print(json.dumps({
        "trades_audited": len(summaries),
        "state_reconstructed": sum(bool(x["reconstruction"].get("state_reconstructed")) for x in summaries),
        "out": args.out, "candles_15m": args.candles_out, "candles_1h": args.hourly_out,
    }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
