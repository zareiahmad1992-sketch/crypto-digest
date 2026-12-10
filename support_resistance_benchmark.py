#!/usr/bin/env python3
"""Compare adaptive S/R zones with the production baseline on closed XT candles.

This is a level-quality study, not a trading strategy or a trade win-rate test.
Every detector snapshot receives only candles available at that snapshot.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import requests

from support_resistance import atr_values, confirmed_pivots, detect_support_resistance
from support_resistance_walk_forward import _label

API = "https://fapi.xt.com"
SYMBOLS = [
    "btc_usdt", "eth_usdt", "bnb_usdt", "xrp_usdt", "sol_usdt",
    "ada_usdt", "doge_usdt", "trx_usdt", "ton_usdt", "link_usdt",
    "avax_usdt", "ltc_usdt", "bch_usdt", "dot_usdt", "uni_usdt",
    "aave_usdt", "etc_usdt", "xlm_usdt", "hbar_usdt", "atom_usdt",
    "near_usdt", "apt_usdt", "arb_usdt", "op_usdt", "inj_usdt",
    "sui_usdt", "fil_usdt", "icp_usdt", "render_usdt", "stx_usdt",
]
TIMEFRAMES = {"4h": 4 * 3600_000, "1h": 3600_000, "30m": 1800_000}
LIMIT = 160
START_INDEX = 80
HORIZON = 12
STEP = 4
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "crypto-digest-sr-stage1-benchmark/1.0"})


def fetch_candles(symbol, timeframe):
    for attempt in range(3):
        try:
            response = SESSION.get(
                API + "/future/market/v1/public/q/kline",
                params={"symbol": symbol, "interval": timeframe, "limit": LIMIT},
                timeout=15,
            )
            if response.status_code == 429:
                time.sleep(2 + attempt * 2)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or payload.get("returnCode") != 0:
                return []
            now_ms = int(time.time() * 1000)
            interval = TIMEFRAMES[timeframe]
            rows = []
            for row in payload.get("result") or []:
                try:
                    stamp = int(row.get("t", 0))
                    if stamp < 10**11:
                        stamp *= 1000
                    candle = {
                        "time": stamp,
                        "open": float(row["o"]), "high": float(row["h"]),
                        "low": float(row["l"]), "close": float(row["c"]),
                        "volume": float(row.get("v", 0) or 0),
                    }
                    if stamp > 0 and candle["low"] > 0 and candle["high"] >= candle["low"]:
                        rows.append(candle)
                except (KeyError, TypeError, ValueError):
                    continue
            rows.sort(key=lambda item: item["time"])
            unique = {item["time"]: item for item in rows}
            closed = [unique[k] for k in sorted(unique) if k + interval <= now_ms]
            if len(closed) < START_INDEX + HORIZON + 5:
                return []
            if now_ms - (closed[-1]["time"] + interval) > 2 * interval:
                return []
            return closed
        except (requests.RequestException, ValueError):
            if attempt < 2:
                time.sleep(1 + attempt)
    return []


def _clusters(prices, tolerance):
    groups = []
    for price in sorted(prices):
        if not groups or price - groups[-1][-1] > tolerance:
            groups.append([price])
        else:
            groups[-1].append(price)
    return [sum(group) / len(group) for group in groups]


def baseline_levels(prefix):
    """Reproduce the current scanner's confirmed-pivot + fixed ATR clustering."""
    if len(prefix) < 55:
        return {"atr": 0, "levels": []}
    atr_series = atr_values(prefix, 14)
    volatility = atr_series[-1]
    if not volatility or volatility <= 0:
        return {"atr": 0, "levels": []}
    price = float(prefix[-1]["close"])
    highs, lows = [], []
    for _, _, pivot_price, side in confirmed_pivots(prefix[-120:], left=3, right=3):
        (highs if side == "HIGH" else lows).append(pivot_price)
    tolerance = max(volatility * 0.25, price * 0.001)
    supports = [x for x in _clusters(lows, tolerance) if x < price]
    resistances = [x for x in _clusters(highs, tolerance) if x > price]
    selected = []
    if supports:
        selected.append(("SUPPORT", max(supports)))
    if resistances:
        selected.append(("RESISTANCE", min(resistances)))
    levels = []
    for role, center in selected:
        width = max(volatility * 0.18, center * 0.0005)
        levels.append({
            "role": role, "status": "ACTIVE", "center": center,
            "low": center - width, "high": center + width,
            "distance_atr": abs(price - center) / volatility,
        })
    return {"atr": volatility, "levels": levels}


def evaluate(rows, detector):
    observations = []
    snapshots = 0
    for index in range(START_INDEX, len(rows) - HORIZON, STEP):
        prefix = rows[:index + 1]
        snapshot = detector(prefix)
        snapshots += 1
        volatility = float(snapshot.get("atr") or 0)
        if volatility <= 0:
            continue
        future = rows[index + 1:index + 1 + HORIZON]
        for level in snapshot.get("levels", []):
            if level.get("status", "ACTIVE") not in ("ACTIVE",):
                continue
            label = _label(level, future, HORIZON, volatility, 0.5, 0.2, 2)
            observations.append({
                "role": level["role"],
                "distance_atr": float(level.get("distance_atr", 0)),
                **label,
            })
    touched = [item for item in observations if item["touched"]]
    reactions = sum(item["outcome"] == "REACTION" for item in touched)
    breaks = sum(item["outcome"] == "BREAK" for item in touched)
    return {
        "snapshots": snapshots,
        "level_observations": len(observations),
        "touched_observations": len(touched),
        "reactions": reactions,
        "breaks": breaks,
        "unresolved_touches": sum(item["outcome"] == "UNRESOLVED" for item in touched),
        "no_touch": sum(item["outcome"] == "NO_TOUCH" for item in observations),
        "reaction_rate_on_touches": reactions / len(touched) if touched else None,
        "break_rate_on_touches": breaks / len(touched) if touched else None,
        "observations": observations,
    }


def main():
    results = []
    skipped = []
    symbol_limit = min(len(SYMBOLS), max(1, int(os.getenv("SR_BENCHMARK_SYMBOL_LIMIT", "30"))))
    for symbol in SYMBOLS[:symbol_limit]:
        for timeframe in TIMEFRAMES:
            candles = fetch_candles(symbol, timeframe)
            if not candles:
                skipped.append({"symbol": symbol, "timeframe": timeframe, "reason": "stale_or_insufficient_data"})
                continue
            adaptive = evaluate(
                candles,
                lambda prefix: detect_support_resistance(
                    prefix, left=3, right=3, atr_period=14,
                    tolerance_atr=0.35, zone_atr=0.18,
                    min_touches=1, max_levels=12, timeframe=timeframe,
                ),
            )
            baseline = evaluate(candles, baseline_levels)
            results.append({
                "symbol": symbol, "timeframe": timeframe,
                "candles": len(candles),
                "adaptive": adaptive, "baseline": baseline,
            })
            print(
                f"[RESULT] {symbol} {timeframe} bars={len(candles)} "
                f"adaptive_touch={adaptive['touched_observations']} "
                f"adaptive_reaction={adaptive['reaction_rate_on_touches']} "
                f"baseline_touch={baseline['touched_observations']} "
                f"baseline_reaction={baseline['reaction_rate_on_touches']}"
            )
            time.sleep(0.12)

    def aggregate(key):
        groups = [row[key] for row in results]
        touched = sum(item["touched_observations"] for item in groups)
        reactions = sum(item["reactions"] for item in groups)
        breaks = sum(item["breaks"] for item in groups)
        return {
            "markets_tested": len(results),
            "snapshots": sum(item["snapshots"] for item in groups),
            "level_observations": sum(item["level_observations"] for item in groups),
            "touched_observations": touched,
            "reactions": reactions,
            "breaks": breaks,
            "unresolved_touches": sum(item["unresolved_touches"] for item in groups),
            "no_touch": sum(item["no_touch"] for item in groups),
            "reaction_rate_on_touches": reactions / touched if touched else None,
            "break_rate_on_touches": breaks / touched if touched else None,
        }

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "methodology": {
            "universe": SYMBOLS[:symbol_limit],
            "timeframes": list(TIMEFRAMES),
            "candles_per_market": LIMIT,
            "start_index": START_INDEX,
            "snapshot_step": STEP,
            "future_horizon_bars": HORIZON,
            "labeling": "future-only; first confirmed reaction or two-close break; overlapping level observations are not independent trades",
            "comparison": "adaptive causal zones vs current scanner's confirmed-pivot nearest-level baseline",
        },
        "summary": {
            "adaptive": aggregate("adaptive"),
            "baseline": aggregate("baseline"),
        },
        "markets": results,
        "skipped": skipped,
        "limitations": [
            "This is a historical level-quality evaluation, not a strategy PnL or win-rate backtest.",
            "Overlapping snapshots can observe the same price zone and are not statistically independent.",
            "Only current available XT history is used; results may vary with data availability.",
        ],
    }
    os.makedirs("artifacts", exist_ok=True)
    with open("artifacts/sr_stage1_benchmark.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print("[SUMMARY] " + json.dumps(report["summary"], ensure_ascii=False))
    print(f"[DONE] markets={len(results)} skipped={len(skipped)} report=artifacts/sr_stage1_benchmark.json")
    if not results:
        raise SystemExit("No market/timeframe produced enough fresh closed candles")


if __name__ == "__main__":
    main()
