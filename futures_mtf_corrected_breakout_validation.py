#!/usr/bin/env python3
"""Corrected, event-time 15m breakout validation; research only.

Zones are frozen from completed 1H/4H context at each completed 4H snapshot.
Breakouts are detected candle-by-candle in the following 15m interval, and\nrequire a fresh cross from the non-broken side before two confirming closes.
Each event is timestamped at its second confirming close; outcomes begin on
the next 15m candle and use symmetric +/-0.5 ATR target/stop barriers.
Events are de-overlapped per symbol by the full four-bar outcome horizon.
"""
import json
import os
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import support_resistance_backtest as market_data
from futures_mtf_research import evaluate_futures_mtf_research

DAYS = int(os.getenv("BACKTEST_DAYS", "90"))
HORIZON = int(os.getenv("CORRECTED_BREAKOUT_HORIZON_15M", "4"))
BUFFER_ATR = float(os.getenv("CORRECTED_BREAKOUT_BUFFER_ATR", "0.15"))
BARRIER_ATR = float(os.getenv("CORRECTED_BREAKOUT_BARRIER_ATR", "0.5"))
RETEST_BARS = int(os.getenv("CORRECTED_BREAKOUT_RETEST_BARS", "6"))
OUT_JSON = "futures_mtf_corrected_breakout_validation.json"
OUT_MD = "futures_mtf_corrected_breakout_validation.md"


def _nearest_zone(levels, role, price):
    choices = []
    for level in levels:
        if level.get("role") != role or level.get("status") == "BROKEN":
            continue
        low, high = float(level["low"]), float(level["high"])
        distance = max(low - price, price - high, 0.0)
        choices.append((distance, level))
    return min(choices, key=lambda item: item[0])[1] if choices else None


def _has_contiguous_15m(rows, start, count):
    """Return true only when the requested candle window has no missing 15m bars."""
    if start < 0 or start + count > len(rows):
        return False
    return all(int(rows[start + offset]["time"]) == int(rows[start]["time"]) + offset * 900_000
               for offset in range(count))


def _atr_series(rows, period=14):
    """Precompute the same Wilder ATR values as market_data.atr in O(n)."""
    values = [0.0] * len(rows)
    if len(rows) < period + 1:
        return values
    ranges = []
    for i in range(1, len(rows)):
        candle, previous = rows[i], float(rows[i - 1]["close"])
        ranges.append(max(float(candle["high"]) - float(candle["low"]),
                          abs(float(candle["high"]) - previous),
                          abs(float(candle["low"]) - previous)))
    value = sum(ranges[:period]) / period
    values[period] = value
    for i in range(period + 1, len(rows)):
        value = (value * (period - 1) + ranges[i - 1]) / period
        values[i] = value
    return values


def _is_confirmed_cross(side, pre_breakout_close, first_close, confirm_close, threshold):
    """A new threshold crossing plus two completed closes on the breakout side."""
    if side == "LONG":
        return pre_breakout_close <= threshold and first_close > threshold and confirm_close > threshold
    return pre_breakout_close >= threshold and first_close < threshold and confirm_close < threshold


def _symmetric_outcome(side, entry, atr_value, future):
    target = entry + BARRIER_ATR * atr_value if side == "LONG" else entry - BARRIER_ATR * atr_value
    stop = entry - BARRIER_ATR * atr_value if side == "LONG" else entry + BARRIER_ATR * atr_value
    for candle in future[:HORIZON]:
        high, low = float(candle["high"]), float(candle["low"])
        target_hit = high >= target if side == "LONG" else low <= target
        stop_hit = low <= stop if side == "LONG" else high >= stop
        if target_hit and stop_hit:
            return "AMBIGUOUS"
        if target_hit:
            return "TARGET"
        if stop_hit:
            return "STOP"
    return "UNRESOLVED"


def _retest_status(side, zone, future):
    low, high = float(zone["low"]), float(zone["high"])
    for candle in future[:RETEST_BARS]:
        c_low, c_high, close = (float(candle[k]) for k in ("low", "high", "close"))
        if side == "LONG" and c_low <= high and close > high:
            return "RETESTED"
        if side == "SHORT" and c_high >= low and close < low:
            return "RETESTED"
    return "UNRETESTED"


def evaluate_symbol(symbol, rows):
    if len(rows) < 16 * 78 + 4 * 90:
        return {"symbol": symbol, "status": "insufficient_history", "candles_15m": len(rows)}, []
    bars_1h, bars_4h = market_data.resample(rows, 4), market_data.resample(rows, 16)
    close_15m = [int(x["time"]) + 900_000 for x in rows]
    atr_values = _atr_series(rows, 14)
    close_1h = [int(x["time"]) + 3_600_000 for x in bars_1h]
    close_4h = [int(x["time"]) + 14_400_000 for x in bars_4h]
    close_1h_set = set(close_1h)
    events, diagnostics = [], {"snapshots": 0, "contexts_ok": 0, "breakout_candidates": 0,
                               "overlap_skipped": 0, "exceptions": 0}
    next_eligible_index = 0
    aligned_snapshots = [ts for ts in close_4h if ts in close_1h_set and bisect_right(close_1h, ts) >= 80]
    if not aligned_snapshots:
        return {"symbol": symbol, "status": "no_aligned_snapshot", "candles_15m": len(rows)}, []
    # Iterate actual completed 4H bars, not every fourth 1H array index.
    # This remains correctly aligned when an hourly candle is missing.
    for snapshot in aligned_snapshots:
        h1_end = bisect_right(close_1h, snapshot)
        if h1_end == 0 or close_1h[h1_end - 1] != snapshot:
            continue
        h4_end = bisect_right(close_4h, snapshot)
        m15_start = bisect_right(close_15m, snapshot)
        if m15_start + 1 + HORIZON > len(rows):
            break
        next_snapshot = snapshot + 4 * 3_600_000
        m15_end = bisect_right(close_15m, next_snapshot)
        if m15_end <= m15_start:
            continue
        diagnostics["snapshots"] += 1
        try:
            context = evaluate_futures_mtf_research(
                bars_4h[:h4_end], bars_1h[max(0, h1_end - 180):h1_end],
                rows[max(0, m15_start - 160):m15_start]
            )
        except (ValueError, KeyError, IndexError, TypeError):
            diagnostics["exceptions"] += 1
            continue
        if context.get("status") != "OK":
            continue
        diagnostics["contexts_ok"] += 1
        levels = context["support_resistance_1h"].get("levels", [])
        price = float(bars_1h[h1_end - 1]["close"])
        zones = {
            "LONG": _nearest_zone(levels, "RESISTANCE", price),
            "SHORT": _nearest_zone(levels, "SUPPORT", price),
        }
        if not any(zones.values()):
            continue
        # Include one pre-snapshot candle so a two-close confirmation spanning
        # the 4H boundary is not lost. Only confirmation candles after snapshot
        # are eligible; no future candle is used to define the zone.
        scan_start = max(1, m15_start - 1)
        for side, zone in zones.items():
            if zone is None:
                continue
            edge = float(zone["high"] if side == "LONG" else zone["low"])
            for j in range(max(m15_start, scan_start + 1), m15_end):
                if j < next_eligible_index:
                    diagnostics["overlap_skipped"] += 1
                    continue
                if j + HORIZON >= len(rows):
                    continue
                atr_value = atr_values[j]
                if atr_value <= 0:
                    continue
                threshold = edge + BUFFER_ATR * atr_value if side == "LONG" else edge - BUFFER_ATR * atr_value
                if not _has_contiguous_15m(rows, j - 2, 3):
                    continue
                pre_breakout_close = float(rows[j - 2]["close"])
                prior_close, confirm_close = float(rows[j - 1]["close"]), float(rows[j]["close"])
                confirmed = _is_confirmed_cross(side, pre_breakout_close, prior_close, confirm_close, threshold)
                if not confirmed:
                    continue
                diagnostics["breakout_candidates"] += 1
                # One event at most per symbol in an outcome window, irrespective
                # of side/zone, so observations cannot overlap.
                if j < next_eligible_index:
                    diagnostics["overlap_skipped"] += 1
                    continue
                future = rows[j + 1:j + 1 + max(HORIZON, RETEST_BARS)]
                if len(future) < max(HORIZON, RETEST_BARS) or not _has_contiguous_15m(rows, j + 1, max(HORIZON, RETEST_BARS)):
                    continue
                entry = float(rows[j]["close"])
                confirmation_candle = rows[j]
                candle_range = max(float(confirmation_candle["high"]) - float(confirmation_candle["low"]), 0.0)
                candle_body = abs(float(confirmation_candle["close"]) - float(confirmation_candle["open"]))
                directional_close_location = (
                    (float(confirmation_candle["close"]) - float(confirmation_candle["low"])) / candle_range
                    if candle_range > 0 else 0.5
                )
                if side == "SHORT":
                    directional_close_location = 1.0 - directional_close_location
                breakout_extension_atr = (
                    (confirm_close - threshold) / atr_value if side == "LONG"
                    else (threshold - confirm_close) / atr_value
                )
                confirmation_momentum_atr = (
                    (confirm_close - prior_close) / atr_value if side == "LONG"
                    else (prior_close - confirm_close) / atr_value
                )
                prior_volumes = [float(row["volume"]) for row in rows[max(0, j - 20):j]]
                volume_mean_20 = sum(prior_volumes) / len(prior_volumes) if prior_volumes else 0.0
                volume_ratio_20 = float(rows[j]["volume"]) / volume_mean_20 if volume_mean_20 > 0 else None
                regime_4h = context.get("regime_4h", "UNKNOWN")
                regime_1h = context.get("regime_1h", "UNKNOWN")
                def side_alignment(regime):
                    expected = "BULLISH" if side == "LONG" else "BEARISH"
                    if regime == expected:
                        return "ALIGNED"
                    if regime in ("BULLISH", "BEARISH"):
                        return "COUNTERTREND"
                    return "NEUTRAL"
                events.append({
                    "symbol": symbol, "side": side,
                    "confirmation_time": close_15m[j],
                    "zone_low": float(zone["low"]), "zone_high": float(zone["high"]),
                    "pre_breakout_close": pre_breakout_close,
                    "first_confirming_close": prior_close,
                    "entry_close": entry, "atr_at_confirmation": atr_value,
                    "atr_pct_at_confirmation": 100.0 * atr_value / entry if entry else None,
                    "volume_ratio_20": volume_ratio_20,
                    "confirmation_range_atr": candle_range / atr_value,
                    "confirmation_body_ratio": candle_body / candle_range if candle_range > 0 else 0.0,
                    "directional_close_location": directional_close_location,
                    "breakout_extension_atr": breakout_extension_atr,
                    "confirmation_momentum_atr": confirmation_momentum_atr,
                    "regime_4h": regime_4h, "regime_1h": regime_1h,
                    "side_alignment_4h": side_alignment(regime_4h),
                    "side_alignment_1h": side_alignment(regime_1h),
                    "direction_alignment": context.get("direction_alignment", "MIXED"),
                    "target_distance_atr": BARRIER_ATR, "stop_distance_atr": BARRIER_ATR,
                    "outcome": _symmetric_outcome(side, entry, atr_value, future[:HORIZON]),
                    "retest_status": _retest_status(side, zone, future),
                })
                # Keep both the outcome and the descriptive retest window independent.
                next_eligible_index = j + max(HORIZON, RETEST_BARS) + 1
                break
    return {"symbol": symbol, "status": "ok", "candles_15m": len(rows),
            "bars_1h": len(bars_1h), "bars_4h": len(bars_4h),
            "diagnostics": diagnostics}, events


def summarize(events):
    buckets = defaultdict(lambda: defaultdict(int))
    for event in events:
        buckets[event["group"]][event["outcome"]] += 1
    result = {}
    for group, counts in sorted(buckets.items()):
        resolved = counts["TARGET"] + counts["STOP"]
        result[group] = {
            "observations": sum(counts.values()), **dict(counts),
            "resolved": resolved,
            "target_rate_of_resolved_pct": round(100 * counts["TARGET"] / resolved, 2) if resolved else None,
        }
    return result


def main():
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - DAYS * 86_400_000
    fetched, failures = {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(market_data.fetch_15m, s, start_ms, end_ms): s for s in market_data.SYMBOLS}
        for job in as_completed(jobs):
            symbol = jobs[job]
            try:
                fetched[symbol] = job.result()
                print(f"[DATA] {symbol}: {len(fetched[symbol])} candles")
            except Exception as exc:
                failures.append({"symbol": symbol, "error": type(exc).__name__})
    coverage, raw_events = [], []
    for symbol in market_data.SYMBOLS:
        status, events = evaluate_symbol(symbol, fetched.get(symbol, []))
        coverage.append(status)
        raw_events.extend(events)
    split_ms = start_ms + 60 * 86_400_000
    purge_ms = max(HORIZON, RETEST_BARS) * 900_000
    events = []
    purged = 0
    for event in raw_events:
        if event["confirmation_time"] < split_ms <= event["confirmation_time"] + purge_ms:
            purged += 1
            continue
        event["period"] = "development_60d" if event["confirmation_time"] < split_ms else "out_of_sample_30d"
        event["group"] = event["period"] + "_" + event["retest_status"].lower()
        events.append(event)
    metrics = {period: summarize([e for e in events if e["period"] == period])
               for period in ("development_60d", "out_of_sample_30d")}
    by_symbol = {}
    for symbol in market_data.SYMBOLS:
        by_symbol[symbol] = summarize([e for e in events if e["symbol"] == symbol and e["period"] == "out_of_sample_30d"])
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(), "lookback_days": DAYS,
        "split": {"development_days": 60, "out_of_sample_days": 30, "purged_boundary_events": purged},
        "symbols_requested": len(market_data.SYMBOLS), "symbols_fetched": len(fetched),
        "symbols_with_sufficient_history": sum(x["status"] == "ok" for x in coverage),
        "fetch_failures": failures, "coverage": coverage, "metrics_by_period": metrics,
        "metrics_by_symbol_oos": by_symbol, "events": events,
        "methodology": {
            "confirmation": "fresh cross from the non-broken side followed by two consecutive completed 15m closes beyond the frozen 1H zone edge plus/minus 0.15 ATR; event timestamp is the second close",
            "outcome_start": "the 15m candle immediately after the confirmation candle",
            "barriers": "symmetric +0.5 ATR target and -0.5 ATR stop from confirmation close, ATR measured at confirmation",
            "same_bar": "if target and stop are both touched in one OHLC candle, label AMBIGUOUS",
            "overlap": "at most one event per symbol until the longer of the four-bar outcome and six-bar retest windows ends; events do not overlap",
            "gaps": "confirmation and all forward outcome/retest bars must be contiguous 15m candles; windows containing gaps are excluded",
            "retest": "descriptive only, detected separately in the next six bars; never delays outcome start",
            "limitations": "OHLC intrabar ordering is unknown; ambiguous and unresolved outcomes excluded from resolved target rate; this is not PnL or live execution testing",
        },
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    lines = ["# Corrected 15m breakout validation", "",
             f"- 90-day window; symbols fetched {len(fetched)}/30; sufficient {report['symbols_with_sufficient_history']}/30",
             f"- Split: 60-day development / 30-day out-of-sample; boundary purged {purged}",
             f"- Non-overlapping events: {len(events)}", "",
             "| OOS symbol | Events | Target | Stop | Ambiguous | Unresolved | Target / resolved |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for symbol, stats in by_symbol.items():
        values = next(iter(stats.values()), {})
        lines.append(f"| {symbol.upper()} | {values.get('observations', 0)} | {values.get('TARGET', 0)} | {values.get('STOP', 0)} | {values.get('AMBIGUOUS', 0)} | {values.get('UNRESOLVED', 0)} | {values.get('target_rate_of_resolved_pct', 'n/a')}% |")
    lines += ["", "## Aggregate", ""]
    for period, groups in metrics.items():
        lines.append(f"### {period}")
        for group, values in groups.items():
            lines.append(f"- {group}: n={values['observations']}, target={values.get('TARGET', 0)}, stop={values.get('STOP', 0)}, ambiguous={values.get('AMBIGUOUS', 0)}, unresolved={values.get('UNRESOLVED', 0)}, target/resolved={values['target_rate_of_resolved_pct']}%")
    lines += ["", "## Methodology"] + [f"- {k}: {v}" for k, v in report["methodology"].items()]
    lines += ["", "## Coverage"] + [f"- {x['symbol']}: {x['status']}, {x['candles_15m']} candles" for x in coverage]
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(json.dumps({"metrics_by_period": metrics, "by_symbol_oos": by_symbol,
                      "symbols_fetched": len(fetched), "sufficient": report["symbols_with_sufficient_history"],
                      "purged_boundary_events": purged}, indent=2))
    if report["symbols_with_sufficient_history"] < 20:
        raise SystemExit("Insufficient data coverage")


if __name__ == "__main__":
    main()
