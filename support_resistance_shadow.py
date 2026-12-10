#!/usr/bin/env python3
"""Read-only shadow comparison of production S/R levels and the research detector.

No Telegram credentials are read, no messages are sent, and no orders are possible.
One snapshot is recorded per newly closed candle for each market/timeframe.
Outcomes are labeled only after the full forward horizon has elapsed.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

from support_resistance import detect_support_resistance
from support_resistance_benchmark import (
    HORIZON, SYMBOLS, TIMEFRAMES, baseline_levels, fetch_candles,
)
from support_resistance_walk_forward import _label

STATE_PATH = "data/sr_shadow_state.json"
REPORT_PATH = "artifacts/sr_shadow_report.json"
REACTION_ATR = 0.5
BREAK_ATR = 0.2
BREAK_CONFIRMATIONS = 2
MIN_TICK_PCT = 0.001

# Chosen only from the chronological training segment of the completed benchmark.
POLICY = {
    "4h": {"tolerance_atr": 0.20, "zone_atr": 0.25},
    "1h": {"tolerance_atr": 0.20, "zone_atr": 0.25},
    "30m": {"tolerance_atr": 0.25, "zone_atr": 0.25},
}


def _load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as handle:
            value = json.load(handle)
        if isinstance(value, dict) and value.get("version") == 1:
            return value
    except (OSError, ValueError):
        pass
    return {
        "version": 1,
        "pending": [],
        "last_snapshot": {},
        "summary": {},
        "runs": 0,
    }


def _nearest_by_role(levels, current_price):
    result = {}
    for level in levels:
        if level.get("status", "ACTIVE") != "ACTIVE":
            continue
        role = level.get("role")
        center = float(level["center"])
        # Match production semantics: support must be below price and
        # resistance must be above price; do not report already-crossed levels.
        if role == "SUPPORT" and center >= current_price:
            continue
        if role == "RESISTANCE" and center <= current_price:
            continue
        if role not in ("SUPPORT", "RESISTANCE"):
            continue
        distance = float(level.get("distance_atr", 0))
        if role not in result or distance < float(result[role].get("distance_atr", 0)):
            result[role] = {
                "role": role,
                "center": float(level["center"]),
                "low": float(level["low"]),
                "high": float(level["high"]),
                "distance_atr": distance,
                "score": float(level.get("score", 0)),
                "status": "ACTIVE",
            }
    return result


def _summary_key(detector, timeframe, role):
    return f"{detector}|{timeframe}|{role}"


def _record_label(summary, item, label):
    key = _summary_key(item["detector"], item["timeframe"], item["role"])
    stats = summary.setdefault(key, {
        "observations": 0, "touched_observations": 0, "reactions": 0,
        "breaks": 0, "unresolved_touches": 0, "no_touch": 0,
    })
    stats["observations"] += 1
    stats["touched_observations"] += int(bool(label["touched"]))
    stats["reactions"] += int(label["outcome"] == "REACTION")
    stats["breaks"] += int(label["outcome"] == "BREAK")
    stats["unresolved_touches"] += int(label["outcome"] == "UNRESOLVED")
    stats["no_touch"] += int(label["outcome"] == "NO_TOUCH")


def _finalize_summary(summary):
    result = {}
    for key, values in summary.items():
        row = dict(values)
        touched = row["touched_observations"]
        row["reaction_rate_on_touches"] = row["reactions"] / touched if touched else None
        row["break_rate_on_touches"] = row["breaks"] / touched if touched else None
        result[key] = row
    return result


def _mature_pending(state, candles_by_market):
    still_pending = []
    matured = 0
    for item in state["pending"]:
        rows = candles_by_market.get((item["symbol"], item["timeframe"]), [])
        future = [row for row in rows if row["time"] > item["snapshot_time"]]
        if len(future) < HORIZON:
            still_pending.append(item)
            continue
        label = _label(
            item["level"], future[:HORIZON], HORIZON, item["atr"],
            REACTION_ATR, BREAK_ATR, BREAK_CONFIRMATIONS,
        )
        _record_label(state["summary"], item, label)
        matured += 1
    state["pending"] = still_pending
    return matured


def _make_pending(symbol, timeframe, snapshot_time, atr, detector, levels):
    pending = []
    for role, level in levels.items():
        pending.append({
            "symbol": symbol,
            "timeframe": timeframe,
            "snapshot_time": snapshot_time,
            "atr": float(atr),
            "detector": detector,
            "role": role,
            "level": {
                "role": role, "center": level["center"],
                "low": level["low"], "high": level["high"],
            },
        })
    return pending


def run_shadow():
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    state = _load_state()
    state["runs"] += 1
    candles_by_market = {}
    current_snapshots = []
    pending_added = 0
    fetched = 0
    failed = []

    for symbol in SYMBOLS:
        for timeframe in TIMEFRAMES:
            rows = fetch_candles(symbol, timeframe)
            time.sleep(0.10)
            if not rows:
                failed.append(f"{symbol}:{timeframe}")
                continue
            fetched += 1
            candles_by_market[(symbol, timeframe)] = rows
            latest_time = int(rows[-1]["time"])
            state_key = f"{symbol}|{timeframe}"
            if int(state["last_snapshot"].get(state_key, 0)) >= latest_time:
                continue

            baseline = baseline_levels(rows)
            policy = POLICY[timeframe]
            adaptive = detect_support_resistance(
                rows, left=3, right=3, atr_period=14,
                tolerance_atr=policy["tolerance_atr"],
                zone_atr=policy["zone_atr"],
                min_tick_pct=MIN_TICK_PCT,
                min_touches=1, max_levels=12, timeframe=timeframe,
            )
            baseline_levels_by_role = _nearest_by_role(baseline.get("levels", []), rows[-1]["close"])
            adaptive_levels_by_role = _nearest_by_role(adaptive.get("levels", []), rows[-1]["close"])
            baseline_atr = float(baseline.get("atr") or 0)
            adaptive_atr = float(adaptive.get("atr") or 0)

            for detector, levels, atr in (
                ("baseline", baseline_levels_by_role, baseline_atr),
                ("adaptive", adaptive_levels_by_role, adaptive_atr),
            ):
                if atr <= 0:
                    continue
                additions = _make_pending(
                    symbol, timeframe, latest_time, atr, detector, levels
                )
                state["pending"].extend(additions)
                pending_added += len(additions)

            current_snapshots.append({
                "symbol": symbol,
                "timeframe": timeframe,
                "closed_candle_time": latest_time,
                "close": float(rows[-1]["close"]),
                "policy": policy,
                "baseline": baseline_levels_by_role,
                "adaptive": adaptive_levels_by_role,
            })
            state["last_snapshot"][state_key] = latest_time

    matured = _mature_pending(state, candles_by_market)
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    report = {
        "generated_at": state["updated_at"],
        "mode": "shadow_read_only",
        "telegram_enabled": False,
        "orders_enabled": False,
        "run_number": state["runs"],
        "universe_size": len(SYMBOLS),
        "timeframes": list(TIMEFRAMES),
        "markets_fetched": fetched,
        "markets_failed": failed,
        "new_snapshots": len(current_snapshots),
        "pending_added": pending_added,
        "labels_matured_this_run": matured,
        "pending_observations": len(state["pending"]),
        "selected_policy": POLICY,
        "performance": _finalize_summary(state["summary"]),
        "current_snapshots": current_snapshots,
        "methodology": (
            "One snapshot per newly closed candle; baseline and adaptive nearest active "
            "support/resistance are recorded together; outcomes use only the following "
            f"{HORIZON} closed candles. Overlapping observations are not independent trades."
        ),
    }
    with open(STATE_PATH + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(STATE_PATH + ".tmp", STATE_PATH)
    with open(REPORT_PATH, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(json.dumps({
        "run": state["runs"], "fetched": fetched, "failed": len(failed),
        "new_snapshots": len(current_snapshots), "pending_added": pending_added,
        "matured": matured, "pending": len(state["pending"]),
        "performance": report["performance"],
    }, ensure_ascii=False))
    if fetched == 0:
        raise RuntimeError("Shadow scan fetched no valid markets")


if __name__ == "__main__":
    run_shadow()
