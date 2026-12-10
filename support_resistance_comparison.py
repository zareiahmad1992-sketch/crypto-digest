#!/usr/bin/env python3
"""Compare legacy and adaptive S/R level quality on the same XT futures candles.

Research-only: no Telegram delivery, live scanner changes, or exchange orders.
Both detectors see only completed candles at each snapshot. Outcomes use only
subsequent completed candles and are reported as level observations, not trades.
"""
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from support_resistance import detect_support_resistance
import support_resistance_backtest as legacy

LOOKBACK_DAYS = int(os.getenv("BACKTEST_DAYS", "30"))
SNAPSHOT_STEP = int(os.getenv("COMPARISON_SNAPSHOT_STEP", "4"))
HORIZON = int(os.getenv("COMPARISON_HORIZON_BARS", "4"))
OUT_JSON = "support_resistance_comparison.json"
OUT_MD = "support_resistance_comparison.md"


def _valid(c):
    try:
        o, h, low, close, volume = (float(c[k]) for k in
                                    ("open", "high", "low", "close", "volume"))
        return (all(map(lambda x: x == x and abs(x) != float("inf"),
                        (o, h, low, close, volume)))
                and volume >= 0 and h >= max(o, low, close)
                and low <= min(o, close))
    except (KeyError, TypeError, ValueError):
        return False


def _outcome(level, future, atr_value, horizon=HORIZON):
    center = float(level["center"])
    lower, upper = float(level["low"]), float(level["high"])
    role = level["role"]
    reaction_distance = max(atr_value * 0.5, center * 1e-8)
    break_distance = max(atr_value * 0.2, center * 1e-8)
    touched = False
    first_touch = None
    break_run = 0
    for offset, candle in enumerate(future[:horizon], 1):
        if not _valid(candle):
            break_run = 0
            continue
        low, high, close = (float(candle[k]) for k in ("low", "high", "close"))
        if not touched and low <= upper and high >= lower:
            touched, first_touch = True, offset
        broken = (close < lower - break_distance if role == "SUPPORT"
                  else close > upper + break_distance)
        reacted = (close >= center + reaction_distance if role == "SUPPORT"
                   else close <= center - reaction_distance)
        break_run = break_run + 1 if broken else 0
        if break_run >= 2:
            return "BREAK" if touched else "BREAK_BEFORE_TOUCH"
        if touched and reacted:
            return "REACTION"
    return "UNRESOLVED" if touched else "NO_TOUCH"


def _legacy_levels(history, timeframe):
    result = legacy.find_levels(history)
    if not result:
        return None, []
    atr_value = float(result["atr"])
    levels = []
    tolerance = max(float(result["tolerance"]), atr_value * 0.18)
    for key, role in (("support", "SUPPORT"), ("resistance", "RESISTANCE")):
        item = result.get(key)
        if not item:
            continue
        center = float(item["price"])
        levels.append({
            "role": role, "center": center,
            "low": center - tolerance, "high": center + tolerance,
            "status": "ACTIVE",
        })
    return atr_value, levels


def _adaptive_levels(history, timeframe):
    result = detect_support_resistance(
        history, left=3, right=3, atr_period=14,
        tolerance_atr=0.35, zone_atr=0.18,
        min_tick_pct=0.0005, min_touches=1,
        max_levels=12, break_confirmations=2, timeframe=timeframe,
    )
    current = float(history[-1]["close"])
    active = [level for level in result.get("levels", [])
              if level.get("status") == "ACTIVE"]
    # Match the legacy detector's output cardinality: at most the nearest
    # support below price and nearest resistance above price per snapshot.
    selected = []
    for role in ("SUPPORT", "RESISTANCE"):
        candidates = [
            level for level in active
            if level.get("role") == role
            and ((role == "SUPPORT" and float(level["center"]) < current)
                 or (role == "RESISTANCE" and float(level["center"]) > current))
        ]
        if candidates:
            selected.append(min(candidates,
                                key=lambda level: abs(float(level["center"]) - current)))
    return float(result.get("atr") or 0), selected


def evaluate_symbol(symbol, rows):
    if len(rows) < 60 * 16 + 8:
        return {"symbol": symbol, "status": "insufficient_history",
                "candles_15m": len(rows)}, []
    timeframe_bars = {
        tf: legacy.resample(rows, width)
        for tf, width in legacy.TIMEFRAMES.items()
    }
    observations = []
    coverage = {"symbol": symbol, "status": "ok", "candles_15m": len(rows)}
    for timeframe, bars in timeframe_bars.items():
        coverage[f"bars_{timeframe}"] = len(bars)
        horizon = 4
        first = 60
        for index in range(first, len(bars) - horizon, SNAPSHOT_STEP):
            history = bars[max(0, index - 120):index + 1]
            future = bars[index + 1:index + 1 + horizon]
            if not _valid(bars[index]) or not all(_valid(x) for x in future):
                continue
            detectors = (
                ("legacy", _legacy_levels),
                ("adaptive", _adaptive_levels),
            )
            for detector_name, detector in detectors:
                atr_value, levels = detector(history, timeframe)
                if not atr_value or atr_value <= 0:
                    continue
                for level in levels:
                    outcome = _outcome(level, future, atr_value, horizon)
                    observations.append({
                        "symbol": symbol, "timeframe": timeframe,
                        "detector": detector_name, "role": level["role"],
                        "snapshot_index": index, "outcome": outcome,
                        "score": level.get("score"),
                    })
    return coverage, observations


def summarize(observations):
    result = {}
    paired_result = {}
    for timeframe in legacy.TIMEFRAMES:
        result[timeframe] = {}
        for detector in ("legacy", "adaptive"):
            selected = [x for x in observations
                        if x["timeframe"] == timeframe and x["detector"] == detector]
            counts = defaultdict(int)
            for item in selected:
                counts[item["outcome"]] += 1
            touched = counts["REACTION"] + counts["BREAK"] + counts["UNRESOLVED"]
            result[timeframe][detector] = {
                "observations": len(selected),
                "reactions": counts["REACTION"],
                "breaks": counts["BREAK"],
                "unresolved_touches": counts["UNRESOLVED"],
                "no_touch": counts["NO_TOUCH"],
                "break_before_touch": counts["BREAK_BEFORE_TOUCH"],
                "reaction_rate_on_touches_pct":
                    round(100 * counts["REACTION"] / touched, 2) if touched else None,
                "break_rate_on_touches_pct":
                    round(100 * counts["BREAK"] / touched, 2) if touched else None,
            }

        # Strict paired comparison: same symbol, timeframe, snapshot and role.
        keyed = {}
        for item in observations:
            if item["timeframe"] != timeframe:
                continue
            key = (item["symbol"], item["snapshot_index"], item["role"])
            keyed.setdefault(key, {})[item["detector"]] = item["outcome"]
        pairs = [v for v in keyed.values()
                 if "legacy" in v and "adaptive" in v]
        paired_result[timeframe] = {}
        for detector in ("legacy", "adaptive"):
            touched = [p[detector] for p in pairs
                       if p[detector] in ("REACTION", "BREAK", "UNRESOLVED")]
            reactions = sum(x == "REACTION" for x in touched)
            breaks = sum(x == "BREAK" for x in touched)
            paired_result[timeframe][detector] = {
                "matched_snapshots": len(pairs),
                "matched_touches": len(touched),
                "reactions": reactions,
                "breaks": breaks,
                "unresolved_touches": sum(x == "UNRESOLVED" for x in touched),
                "reaction_rate_on_matched_touches_pct":
                    round(100 * reactions / len(touched), 2) if touched else None,
                "break_rate_on_matched_touches_pct":
                    round(100 * breaks / len(touched), 2) if touched else None,
            }
    return {"all_observations": result, "paired_same_snapshot_role": paired_result}


def main():
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = end_ms - LOOKBACK_DAYS * 24 * 60 * 60 * 1000
    fetched, failures = {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs = {pool.submit(legacy.fetch_15m, symbol, start_ms, end_ms): symbol
                for symbol in legacy.SYMBOLS}
        for job in as_completed(jobs):
            symbol = jobs[job]
            try:
                fetched[symbol] = job.result()
                print(f"[DATA] {symbol}: {len(fetched[symbol])} complete 15m candles")
            except Exception as exc:
                failures.append({"symbol": symbol, "error": type(exc).__name__})
                print(f"[DATA-ERROR] {symbol}: {type(exc).__name__}")

    coverage, observations = [], []
    for symbol in legacy.SYMBOLS:
        status, items = evaluate_symbol(symbol, fetched.get(symbol, []))
        coverage.append(status)
        observations.extend(items)

    metrics = summarize(observations)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "lookback_days": LOOKBACK_DAYS,
        "snapshot_step_bars": SNAPSHOT_STEP,
        "outcome_horizon_bars_per_timeframe": HORIZON,
        "symbols_requested": len(legacy.SYMBOLS),
        "symbols_fetched": len(fetched),
        "symbols_with_sufficient_history":
            sum(x["status"] == "ok" for x in coverage),
        "fetch_failures": failures,
        "metrics": metrics["all_observations"],
        "paired_metrics": metrics["paired_same_snapshot_role"],
        "coverage": coverage,
        "methodology": {
            "comparison": "legacy nearest clustered support/resistance vs adaptive causal zones",
            "timeframes": "30m, 1h, 4h built only from complete 15m candles",
            "snapshots": f"Every {SNAPSHOT_STEP} completed bars; detector receives prefix only",
            "outcomes": f"Next {HORIZON} completed bars; reaction >=0.5 ATR, break >=0.2 ATR for two closes",
            "limitations": "OHLC cannot reveal intrabar path; observations overlap and are not independent trades or win rate",
            "safety": "Research-only; no Telegram, live scanner, or order execution",
        },
    }
    with open(OUT_JSON, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    lines = [
        "# Legacy vs adaptive support/resistance comparison", "",
        f"- Generated: {report['generated_at']}",
        f"- Window: {LOOKBACK_DAYS} days",
        f"- Symbols fetched: {len(fetched)}/{len(legacy.SYMBOLS)}",
        f"- Symbols with sufficient history: {report['symbols_with_sufficient_history']}/{len(legacy.SYMBOLS)}",
        "",
        "| Timeframe | Detector | Observations | Reactions | Breaks | Unresolved | No touch | Reaction % on touches |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for tf, detectors in metrics["all_observations"].items():
        for name, row in detectors.items():
            lines.append(
                f"| {tf} | {name} | {row['observations']} | {row['reactions']} | "
                f"{row['breaks']} | {row['unresolved_touches']} | {row['no_touch']} | "
                f"{row['reaction_rate_on_touches_pct']}% |"
            )
    lines += ["", "## Strict paired comparison (same symbol, snapshot and level role)", "",
              "| Timeframe | Detector | Matched snapshots | Matched touches | Reactions | Reaction % |",
              "|---|---|---:|---:|---:|---:|"]
    for tf, detectors in metrics["paired_same_snapshot_role"].items():
        for name, row in detectors.items():
            lines.append(f"| {tf} | {name} | {row['matched_snapshots']} | "
                         f"{row['matched_touches']} | {row['reactions']} | "
                         f"{row['reaction_rate_on_matched_touches_pct']}% |")
    lines += ["", "## Methodology", ""]
    lines += [f"- {key}: {value}" for key, value in report["methodology"].items()]
    lines += ["", "## Coverage", ""]
    lines += [f"- {x['symbol']}: {x['status']}, {x.get('candles_15m', 0)} 15m candles"
              for x in coverage]
    with open(OUT_MD, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("[COMPARISON-SUMMARY] " + json.dumps(metrics, ensure_ascii=False))
    if report["symbols_with_sufficient_history"] < 20:
        raise SystemExit("Insufficient data coverage: fewer than 20 symbols completed comparison")


if __name__ == "__main__":
    main()
