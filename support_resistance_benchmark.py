#!/usr/bin/env python3
"""Out-of-sample comparison of adaptive S/R zones vs the current scanner baseline."""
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
LIMIT = 500
START_INDEX = 100
HORIZON = 18
STEP = 24
TRAIN_FRACTION = 0.65
CONFIGS = [
    {"name": f"tol{tol}_zone{zone}", "min_touches": 1, "min_score": 0,
     "tolerance_atr": tol, "zone_atr": zone, "min_tick_pct": 0.001}
    for tol in (0.20, 0.25, 0.35)
    for zone in (0.12, 0.18, 0.25)
] + [
    {"name": "tol0.25_zone0.18_retest2", "min_touches": 2, "min_score": 0,
     "tolerance_atr": 0.25, "zone_atr": 0.18, "min_tick_pct": 0.001},
    {"name": "tol0.25_zone0.18_retest2_score40", "min_touches": 2, "min_score": 40,
     "tolerance_atr": 0.25, "zone_atr": 0.18, "min_tick_pct": 0.001},
    {"name": "tol0.25_zone0.18_retest2_score50", "min_touches": 2, "min_score": 50,
     "tolerance_atr": 0.25, "zone_atr": 0.18, "min_tick_pct": 0.001},
]
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "crypto-digest-sr-stage1-benchmark/1.1"})


def fetch_candles(symbol, timeframe):
    for attempt in range(3):
        try:
            response = SESSION.get(
                API + "/future/market/v1/public/q/kline",
                params={"symbol": symbol, "interval": timeframe, "limit": LIMIT},
                timeout=20,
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
            if len(closed) < START_INDEX + HORIZON * 2 + 5:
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
    """Reproduce current scanner: confirmed pivots, ATR merge, nearest S/R."""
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


def evaluate_range(rows, detector, start, end, min_score=0):
    """Use only prefix candles for levels and later candles for outcome labels."""
    observations = []
    snapshots = 0
    stop = min(end - HORIZON, len(rows) - HORIZON)
    for index in range(start, stop, STEP):
        prefix = rows[:index + 1]
        snapshot = detector(prefix)
        snapshots += 1
        volatility = float(snapshot.get("atr") or 0)
        if volatility <= 0:
            continue
        future = rows[index + 1:index + 1 + HORIZON]
        nearest = {}
        for level in snapshot.get("levels", []):
            if level.get("status", "ACTIVE") != "ACTIVE":
                continue
            if float(level.get("score", 100)) < min_score:
                continue
            role = level["role"]
            distance = float(level.get("distance_atr", 0))
            if role not in nearest or distance < float(nearest[role].get("distance_atr", 0)):
                nearest[role] = level
        for level in nearest.values():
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
    }


def aggregate(items):
    touched = sum(item["touched_observations"] for item in items)
    reactions = sum(item["reactions"] for item in items)
    breaks = sum(item["breaks"] for item in items)
    return {
        "markets_tested": len(items),
        "snapshots": sum(item["snapshots"] for item in items),
        "level_observations": sum(item["level_observations"] for item in items),
        "touched_observations": touched,
        "reactions": reactions,
        "breaks": breaks,
        "unresolved_touches": sum(item["unresolved_touches"] for item in items),
        "no_touch": sum(item["no_touch"] for item in items),
        "reaction_rate_on_touches": reactions / touched if touched else None,
        "break_rate_on_touches": breaks / touched if touched else None,
    }


def adaptive_detector(timeframe, config):
    return lambda prefix: detect_support_resistance(
        prefix, left=3, right=3, atr_period=14,
        tolerance_atr=config["tolerance_atr"], zone_atr=config["zone_atr"],
        min_tick_pct=config["min_tick_pct"],
        min_touches=config["min_touches"], max_levels=12,
        timeframe=timeframe,
    )


def timeframe_metrics(market_results, timeframe, period, config_name=None):
    metrics = []
    for market in market_results:
        if market["timeframe"] != timeframe:
            continue
        if config_name is None:
            metrics.append(market["baseline"][period])
        else:
            metrics.append(market["adaptive_configs"][config_name][period])
    return aggregate(metrics)


def main():
    datasets, skipped = [], []
    symbol_limit = min(len(SYMBOLS), max(1, int(os.getenv("SR_BENCHMARK_SYMBOL_LIMIT", "30"))))
    for symbol in SYMBOLS[:symbol_limit]:
        for timeframe in TIMEFRAMES:
            candles = fetch_candles(symbol, timeframe)
            if not candles:
                skipped.append({"symbol": symbol, "timeframe": timeframe, "reason": "stale_or_insufficient_data"})
                continue
            datasets.append({"symbol": symbol, "timeframe": timeframe, "candles": candles})
            print(f"[DATA] {symbol} {timeframe} closed_bars={len(candles)}")
            time.sleep(0.12)

    train_rows = {config["name"]: [] for config in CONFIGS}
    test_rows = {config["name"]: [] for config in CONFIGS}
    baseline_train, baseline_test, market_results = [], [], []
    for dataset in datasets:
        rows = dataset["candles"]
        split = max(START_INDEX + HORIZON + 1, int(len(rows) * TRAIN_FRACTION))
        base_detector = baseline_levels
        base_train = evaluate_range(rows, base_detector, START_INDEX, split)
        base_test = evaluate_range(rows, base_detector, split, len(rows))
        baseline_train.append(base_train)
        baseline_test.append(base_test)
        config_results = {}
        for config in CONFIGS:
            detector = adaptive_detector(dataset["timeframe"], config)
            train = evaluate_range(rows, detector, START_INDEX, split, config["min_score"])
            test = evaluate_range(rows, detector, split, len(rows), config["min_score"])
            train_rows[config["name"]].append(train)
            test_rows[config["name"]].append(test)
            config_results[config["name"]] = {"train": train, "test": test}
        market_results.append({
            "symbol": dataset["symbol"], "timeframe": dataset["timeframe"],
            "closed_bars": len(rows), "train_test_split_index": split,
            "baseline": {"train": base_train, "test": base_test},
            "adaptive_configs": config_results,
        })

    train_summary = {name: aggregate(items) for name, items in train_rows.items()}
    test_summary = {name: aggregate(items) for name, items in test_rows.items()}
    eligible = [
        (metrics["reaction_rate_on_touches"], name)
        for name, metrics in train_summary.items()
        if metrics["touched_observations"] >= 100 and metrics["reaction_rate_on_touches"] is not None
    ]
    selected_name = max(eligible)[1] if eligible else None
    selected_test = test_summary.get(selected_name) if selected_name else None
    baseline_train_summary = aggregate(baseline_train)
    baseline_test_summary = aggregate(baseline_test)

    # Choose the detector per timeframe using training data only. If no adaptive
    # configuration beats the baseline on the training segment, keep the baseline.
    timeframe_policy = {}
    hybrid_test_items = []
    for timeframe in TIMEFRAMES:
        base_train = timeframe_metrics(market_results, timeframe, "train")
        candidates = []
        for config in CONFIGS:
            metric = timeframe_metrics(market_results, timeframe, "train", config["name"])
            if metric["touched_observations"] >= 60 and metric["reaction_rate_on_touches"] is not None:
                # Tie-break toward the baseline's ATR merge tolerance and avoid
                # preferring an arbitrary string-sorted configuration.
                candidates.append((
                    metric["reaction_rate_on_touches"],
                    -abs(config["tolerance_atr"] - 0.25),
                    -abs(config["zone_atr"] - 0.18),
                    metric["touched_observations"],
                    config["name"],
                ))
        best = max(candidates) if candidates else None
        if best and base_train["reaction_rate_on_touches"] is not None and best[0] > base_train["reaction_rate_on_touches"]:
            chosen = best[4]
            chosen_test = timeframe_metrics(market_results, timeframe, "test", chosen)
            timeframe_policy[timeframe] = {
                "detector": "adaptive", "config": chosen,
                "training_reaction_rate": best[0],
                "baseline_training_reaction_rate": base_train["reaction_rate_on_touches"],
                "test": chosen_test,
            }
        else:
            chosen = None
            chosen_test = timeframe_metrics(market_results, timeframe, "test")
            timeframe_policy[timeframe] = {
                "detector": "baseline", "config": None,
                "training_reaction_rate": None,
                "baseline_training_reaction_rate": base_train["reaction_rate_on_touches"],
                "test": chosen_test,
            }
        for market in market_results:
            if market["timeframe"] != timeframe:
                continue
            hybrid_test_items.append(
                market["baseline"]["test"] if chosen is None
                else market["adaptive_configs"][chosen]["test"]
            )
    hybrid_test_summary = aggregate(hybrid_test_items)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "methodology": {
            "universe": SYMBOLS[:symbol_limit],
            "timeframes": list(TIMEFRAMES),
            "requested_candles_per_market": LIMIT, "compared_levels_per_snapshot": "nearest active support and nearest active resistance only",
            "start_index": START_INDEX, "snapshot_step": STEP,
            "future_horizon_bars": HORIZON,
            "train_fraction": TRAIN_FRACTION,
            "split": "chronological; detector parameters and timeframe policy selected only on training period",
            "labeling": "future-only; first confirmed reaction or two-close break; overlapping observations are not independent trades",
            "comparison": "adaptive causal zones vs current scanner's confirmed-pivot nearest-level baseline",
        },
        "training": {
            "baseline": baseline_train_summary,
            "adaptive_configs": train_summary,
            "selected_config": selected_name,
            "selection_rule": "highest training reaction rate among configs with at least 100 touched observations; ties prefer baseline ATR tolerance and narrower parameter departure",
        },
        "out_of_sample_test": {
            "baseline": baseline_test_summary,
            "selected_adaptive_config": selected_name,
            "selected_adaptive": selected_test,
            "default_adaptive": test_summary["tol0.25_zone0.25"],
            "all_configs": test_summary,
            "training_selected_timeframe_policy": timeframe_policy,
            "hybrid_test": hybrid_test_summary,
        },
        "markets": market_results,
        "skipped": skipped,
        "limitations": [
            "This is a level-quality evaluation, not a strategy PnL or win-rate backtest.",
            "Overlapping snapshots can observe the same zone and are not statistically independent.",
            "The detector uses only currently available XT history; check the returned candle count before interpreting sample size.",
            "Parameters are selected on the earlier chronological segment and evaluated on the later segment.",
        ],
    }
    os.makedirs("artifacts", exist_ok=True)
    with open("artifacts/sr_stage1_benchmark.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print("[TRAIN] " + json.dumps(report["training"], ensure_ascii=False))
    print("[OUT_OF_SAMPLE] " + json.dumps(report["out_of_sample_test"], ensure_ascii=False))
    print(f"[DONE] markets={len(datasets)} skipped={len(skipped)} selected={selected_name} report=artifacts/sr_stage1_benchmark.json")
    if not datasets:
        raise SystemExit("No market/timeframe produced enough fresh closed candles")


if __name__ == "__main__":
    main()
