#!/usr/bin/env python3
"""30-symbol walk-forward research for Stochastic signals near adaptive S/R.

Uses closed XT USDT-M 15m candles, resampled into completed 1H/4H bars.
No Telegram delivery, live scanner mutation, or exchange orders.
"""
import json
import os
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import support_resistance_backtest as market_data
from reversal_context import classify_reversal_context
from support_resistance import detect_support_resistance

DAYS = int(os.getenv("BACKTEST_DAYS", "30"))
STEP = int(os.getenv("STOCHASTIC_SNAPSHOT_STEP", "4"))
HORIZON = int(os.getenv("STOCHASTIC_HORIZON_BARS", "4"))
NEAR_ATR = float(os.getenv("STOCHASTIC_NEAR_ATR", "0.35"))
OUT_JSON = "stochastic_reversal_comparison.json"
OUT_MD = "stochastic_reversal_comparison.md"


def _event_outcome(side, zone, future, entry, atr_value):
    favorable = entry + 0.5 * atr_value if side == "LONG" else entry - 0.5 * atr_value
    adverse = float(zone["low"]) - 0.2 * atr_value if side == "LONG" else float(zone["high"]) + 0.2 * atr_value
    for candle in future[:HORIZON]:
        high, low, close = (float(candle[k]) for k in ("high", "low", "close"))
        hit_target = high >= favorable if side == "LONG" else low <= favorable
        hit_break = close < adverse if side == "LONG" else close > adverse
        if hit_target and hit_break:
            return "AMBIGUOUS"
        if hit_break:
            return "BREAK"
        if hit_target:
            return "REACTION"
    return "UNRESOLVED"


def evaluate_symbol(symbol, rows):
    if len(rows) < 16 * 78 + 4 * (80 + HORIZON):
        return {"symbol": symbol, "status": "insufficient_history", "candles_15m": len(rows)}, []
    bars_1h = market_data.resample(rows, 4)
    bars_4h = market_data.resample(rows, 16)
    close_times_4h = [int(c["time"]) + 4 * 60 * 60 * 1000 for c in bars_4h]
    events = []
    for index in range(80, len(bars_1h) - HORIZON, STEP):
        current = bars_1h[index]
        history = bars_1h[max(0, index - 160):index + 1]
        future = bars_1h[index + 1:index + 1 + HORIZON]
        if len(future) < HORIZON:
            continue
        closed_at = int(current["time"]) + 60 * 60 * 1000
        htf_end = bisect_right(close_times_4h, closed_at)
        history_4h = bars_4h[:htf_end]
        if len(history_4h) < 78:
            continue
        snapshot = detect_support_resistance(
            history, left=3, right=3, atr_period=14,
            tolerance_atr=0.35, zone_atr=0.18,
            min_tick_pct=0.0005, min_touches=1,
            max_levels=12, break_confirmations=2, timeframe="1h",
        )
        atr_value = float(snapshot.get("atr") or 0)
        price = float(current["close"])
        if atr_value <= 0:
            continue

        # Baseline: nearest active zone(s) within the same ATR distance.
        baseline = {}
        for role, side in (("SUPPORT", "LONG"), ("RESISTANCE", "SHORT")):
            candidates = []
            for level in snapshot.get("levels", []):
                if level.get("role") != role or level.get("status") == "BROKEN":
                    continue
                gap = max(float(level["low"]) - price, price - float(level["high"]), 0.0)
                distance = gap / atr_value
                if distance <= NEAR_ATR:
                    candidates.append((distance, level))
            if candidates:
                baseline[side] = min(candidates, key=lambda item: item[0])[1]

        for side, level in baseline.items():
            events.append({
                "symbol": symbol, "snapshot_index": index, "side": side,
                "group": "zone_only", "trend_alignment": "NOT_FILTERED",
                "outcome": _event_outcome(side, level, future, price, atr_value),
            })

        context = classify_reversal_context(
            history, history_4h, snapshot, near_atr=NEAR_ATR
        )
        for setup in context.get("setups", []):
            group = "stochastic_trigger" if setup["status"] == "POTENTIAL_REVERSAL" else "stochastic_watch"
            events.append({
                "symbol": symbol, "snapshot_index": index,
                "side": setup["side"], "group": group,
                "trend_alignment": setup["trend_alignment"],
                "outcome": _event_outcome(
                    setup["side"], setup["zone"], future, price, atr_value
                ),
            })
    return {"symbol": symbol, "status": "ok",
            "candles_15m": len(rows), "bars_1h": len(bars_1h),
            "bars_4h": len(bars_4h)}, events


def _group_metrics(selected):
    counts = defaultdict(int)
    by_alignment = defaultdict(lambda: defaultdict(int))
    for item in selected:
        counts[item["outcome"]] += 1
        by_alignment[item["trend_alignment"]][item["outcome"]] += 1
    resolved = counts["REACTION"] + counts["BREAK"]
    alignment_metrics = {}
    for alignment, values in by_alignment.items():
        alignment_resolved = values["REACTION"] + values["BREAK"]
        alignment_metrics[alignment] = {
            "observations": sum(values.values()),
            "reactions": values["REACTION"], "breaks": values["BREAK"],
            "reaction_rate_of_resolved_pct":
                round(100 * values["REACTION"] / alignment_resolved, 2)
                if alignment_resolved else None,
        }
    return {
        "observations": len(selected),
        "reactions": counts["REACTION"], "breaks": counts["BREAK"],
        "ambiguous": counts["AMBIGUOUS"], "unresolved": counts["UNRESOLVED"],
        "reaction_rate_of_resolved_pct":
            round(100 * counts["REACTION"] / resolved, 2) if resolved else None,
        "break_rate_of_resolved_pct":
            round(100 * counts["BREAK"] / resolved, 2) if resolved else None,
        "by_trend_alignment": alignment_metrics,
    }


def summarize(events):
    result = {}
    baseline = {
        (x["symbol"], x["snapshot_index"], x["side"]): x
        for x in events if x["group"] == "zone_only"
    }
    for group in ("zone_only", "stochastic_watch", "stochastic_trigger"):
        selected = [x for x in events if x["group"] == group]
        result[group] = _group_metrics(selected)
        if group != "zone_only":
            matched_baseline = [
                baseline[(x["symbol"], x["snapshot_index"], x["side"])]
                for x in selected
                if (x["symbol"], x["snapshot_index"], x["side"]) in baseline
            ]
            result[group]["paired_zone_baseline"] = _group_metrics(matched_baseline)
            result[group]["paired_observations"] = len(matched_baseline)
    return result


def main():
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - DAYS * 24 * 60 * 60 * 1000
    fetched, failures = {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(market_data.fetch_15m, symbol, start_ms, end_ms): symbol
                for symbol in market_data.SYMBOLS}
        for job in as_completed(jobs):
            symbol = jobs[job]
            try:
                fetched[symbol] = job.result()
                print(f"[DATA] {symbol}: {len(fetched[symbol])} complete 15m candles")
            except Exception as exc:
                failures.append({"symbol": symbol, "error": type(exc).__name__})
                print(f"[DATA-ERROR] {symbol}: {type(exc).__name__}")

    coverage, events = [], []
    for symbol in market_data.SYMBOLS:
        status, rows = evaluate_symbol(symbol, fetched.get(symbol, []))
        coverage.append(status)
        events.extend(rows)
        print(f"[EVAL] {symbol}: {len(rows)} context observations")

    metrics = summarize(events)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback_days": DAYS, "snapshot_step_1h_bars": STEP,
        "outcome_horizon_1h_bars": HORIZON, "near_zone_atr": NEAR_ATR,
        "symbols_requested": len(market_data.SYMBOLS),
        "symbols_fetched": len(fetched),
        "symbols_with_sufficient_history": sum(x["status"] == "ok" for x in coverage),
        "fetch_failures": failures, "coverage": coverage, "metrics": metrics,
        "methodology": {
            "entry_reference": "close of snapshot 1H candle",
            "reaction": "next 4 closed 1H bars reach +0.5 ATR in setup direction",
            "break": "a close beyond the zone by 0.2 ATR",
            "same_candle_target_and_break": "AMBIGUOUS, excluded from resolved rates",
            "groups": "zone_only baseline vs stochastic_watch vs stochastic_trigger",
            "limitations": "OHLC path ambiguity, overlapping observations, not trade PnL or win rate",
        },
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    lines = [
        "# Stochastic + Adaptive S/R Walk-Forward Research",
        "",
        f"- Window: {DAYS} days; symbols fetched: {len(fetched)}/{len(market_data.SYMBOLS)}",
        f"- Sufficient history: {report['symbols_with_sufficient_history']}",
        f"- Snapshot: every {STEP} 1H bars; outcome horizon: {HORIZON} 1H bars",
        f"- Near-zone threshold: {NEAR_ATR} ATR",
        "",
        "| Group | Observations | Reactions | Breaks | Ambiguous | Unresolved | Reaction / resolved | Paired zone-only baseline |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for group, values in metrics.items():
        lines.append(
            f"| {group} | {values['observations']} | {values['reactions']} | "
            f"{values['breaks']} | {values['ambiguous']} | {values['unresolved']} | "
            f"{values['reaction_rate_of_resolved_pct']}% | "
            f"{values.get('paired_zone_baseline', {}).get('reaction_rate_of_resolved_pct', '—')}% |"
        )
    lines += [
        "", "## Interpretation",
        "This is a context-quality study, not a trading strategy or profitable win-rate estimate. "
        "The baseline includes nearby active zones; Stochastic groups are subsets selected by "
        "oversold/overbought state or a closed-bar reversal event. Ambiguous same-candle outcomes "
        "are excluded from resolved reaction/break rates. Observations may overlap.",
        "", "## Coverage",
    ]
    lines.extend(
        f"- {x['symbol']}: {x['status']}, 15m candles={x['candles_15m']}"
        for x in coverage
    )
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(json.dumps({"metrics": metrics, "symbols_fetched": len(fetched),
                      "sufficient": report["symbols_with_sufficient_history"]}, indent=2))


if __name__ == "__main__":
    main()
