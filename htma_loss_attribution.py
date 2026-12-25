#!/usr/bin/env python3
"""Research-only HTMA loss attribution for the 15m and 1h routes.

Reuses the validated timeframe harness and produces trade-level diagnostics.
No Telegram, exchange, state, or production configuration access.
"""
from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import htma_timeframe_profitability as base


def enrich_trade(symbol, timeframe, trade, candles):
    entry_i = next(i for i, c in enumerate(candles)
                   if int(c["timestamp_ms"]) == int(trade["entry_ms"]))
    exit_i = int(trade["exit_index"])
    entry = float(trade["entry"])
    risk = float(trade["risk_distance"])
    direction = 1.0 if trade["direction"] == "LONG" else -1.0
    window = candles[entry_i:exit_i + 1]
    highs = [float(c["high"]) for c in window]
    lows = [float(c["low"]) for c in window]
    favorable_price = max(highs) if direction > 0 else min(lows)
    adverse_price = min(lows) if direction > 0 else max(highs)
    mfe = direction * (favorable_price - entry) / risk
    mae = -direction * (adverse_price - entry) / risk
    costs = float(trade["fee_base_r"]) + float(trade["slippage_base_r"])
    reason = trade["exit_reason"]
    stage = {
        "SL": "stopped_before_TP1",
        "BE": "TP1_then_breakeven",
        "TP1_STOP": "TP2_then_TP1_trailing_stop",
        "TP3": "all_targets_hit",
    }.get(reason, "other")
    return {
        "symbol": symbol, "timeframe": timeframe, "direction": trade["direction"],
        "signal_ms": trade["signal_ms"], "entry_ms": trade["entry_ms"],
        "exit_ms": trade["exit_ms"], "exit_reason": reason, "exit_stage": stage,
        "gross_r": round(float(trade["gross_r"]), 6),
        "cost_r": round(costs, 6), "net_r": round(float(trade["gross_r"]) - costs, 6),
        "mfe_r": round(mfe, 6), "mae_r": round(mae, 6),
        "bars_held": int(trade["bars_held"]),
    }


def summarize(rows):
    if not rows:
        return {"trades": 0}
    n = len(rows)
    gross = [x["gross_r"] for x in rows]
    cost = [x["cost_r"] for x in rows]
    net = [x["net_r"] for x in rows]
    gains = sum(x for x in net if x > 0)
    losses = -sum(x for x in net if x < 0)
    counts = defaultdict(int)
    for row in rows:
        counts[row["exit_stage"]] += 1
    return {
        "trades": n,
        "gross_expectancy_r": round(sum(gross) / n, 5),
        "average_cost_r": round(sum(cost) / n, 5),
        "net_expectancy_r": round(sum(net) / n, 5),
        "profit_factor": round(gains / losses, 5) if losses else (999.0 if gains else 0.0),
        "win_rate_pct": round(100 * sum(x > 0 for x in net) / n, 2),
        "avg_mfe_r": round(sum(x["mfe_r"] for x in rows) / n, 5),
        "avg_mae_r": round(sum(x["mae_r"] for x in rows) / n, 5),
        "avg_bars_held": round(sum(x["bars_held"] for x in rows) / n, 2),
        "exit_stage_counts": dict(sorted(counts.items())),
    }


def group_summaries(rows, keys):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in keys)].append(row)
    return [
        {**{k: value for k, value in zip(keys, group_key)}, **summarize(group)}
        for group_key, group in sorted(groups.items())
    ]


def run(days=90, now_ms=None):
    if not 30 <= int(days) <= 365:
        raise ValueError("days must be between 30 and 365")
    end_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    step = base.TF_MS["15m"]
    start_ms = ((end_ms - int(days) * 86_400_000 + step - 1) // step) * step
    split_ms = start_ms + int((end_ms - start_ms) * base.TRAIN_FRACTION)
    all_rows, errors, coverage = [], [], []
    for symbol in base.UNIVERSE:
        try:
            raw = base.fetch_15m_history(symbol, start_ms, end_ms)
            candles_15m = [c for c in raw if int(c["timestamp_ms"]) + step <= end_ms]
            ok, why = base.validate_series(candles_15m, "15m", start_ms, end_ms)
            if not ok:
                raise ValueError("15m_" + why)
            for timeframe, candles in (
                ("15m", candles_15m), ("1h", base.resample_1h(candles_15m))
            ):
                ok, why = base.validate_series(candles, timeframe, start_ms, end_ms)
                if not ok:
                    raise ValueError(timeframe + "_" + why)
                signals = base.build_signal_map(candles)
                period_start = int(candles[0]["timestamp_ms"])
                period_end = int(candles[-1]["timestamp_ms"]) + base.TF_MS[timeframe]
                split = min(split_ms, period_end)
                dev = base.simulate_period(candles, signals, timeframe, period_start, split)
                oos = base.simulate_period(candles, signals, timeframe, max(split_ms, period_start), period_end)
                for period, result in (("development", dev), ("oos", oos)):
                    for trade in result["trades"]:
                        row = enrich_trade(symbol, timeframe, trade, candles)
                        row["period"] = period
                        all_rows.append(row)
                    coverage.append({
                        "symbol": symbol, "timeframe": timeframe, "period": period,
                        "signals_seen": result["signals_seen"],
                        "overlap_skipped": result["overlap_skipped"],
                        "censored": result["censored"],
                        "closed_trades": len(result["trades"]),
                    })
        except Exception as exc:
            errors.append({"symbol": symbol, "error": f"{type(exc).__name__}:{str(exc)[:200]}"})
        time.sleep(0.15)
    report = {
        "mode": "RESEARCH_ONLY_HTMA_LOSS_ATTRIBUTION",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "history_days_requested": int(days), "symbols_requested": len(base.UNIVERSE),
        "symbols_successful": len(base.UNIVERSE) - len(errors), "symbols_failed": len(errors),
        "window_start_utc": datetime.fromtimestamp(start_ms / 1000, timezone.utc).isoformat(),
        "window_end_utc": datetime.fromtimestamp(end_ms / 1000, timezone.utc).isoformat(),
        "development_oos_split_utc": datetime.fromtimestamp(split_ms / 1000, timezone.utc).isoformat(),
        "method": {
            "routes": "same as HTMA production proxy: LONG confirmed raw HTMA; SHORT confirmed HTMA plus bearish EMA50/EMA200, close<EMA50 and bearish MACD",
            "entry": "next candle open; 2x ATR stop; 1R/2R/3R equal thirds",
            "management": "stop-first; after TP1 stop to BE; after TP2 stop to TP1; censored trades excluded",
            "costs": "0.05% fee + 0.03% slippage per side, as configured in prior comparison",
            "mfe_mae": "maximum favorable/adverse excursion from entry through exit candle, measured in initial risk units",
            "production_impact": "none; research branch only",
        },
        "summary": group_summaries(all_rows, ["timeframe", "period", "direction"]),
        "by_exit_stage": group_summaries(all_rows, ["timeframe", "period", "direction", "exit_stage"]),
        "per_symbol": group_summaries(all_rows, ["symbol", "timeframe", "period", "direction"]),
        "coverage": coverage, "errors": errors,
        "trades": all_rows,
        "safety": {"telegram_called": False, "state_read_or_written": False,
                   "exchange_orders": False, "production_settings_changed": False},
    }
    return report


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--output", default="htma_loss_attribution_report.json")
    args = parser.parse_args()
    report = run(args.days)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "symbols_requested": report["symbols_requested"],
        "symbols_successful": report["symbols_successful"],
        "symbols_failed": report["symbols_failed"],
        "summary": report["summary"], "errors": report["errors"],
        "report": args.output,
    }, ensure_ascii=False, indent=2))
    if report["symbols_failed"]:
        raise SystemExit("Some symbols failed validation; do not interpret aggregate as complete.")


if __name__ == "__main__":
    main()
