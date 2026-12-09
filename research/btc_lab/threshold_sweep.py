#!/usr/bin/env python3
"""Small predeclared BTC rule grid; ranks on train and reports validation separately.

Only the first 80% of the price archive is used. Thresholds are ranked on the
earlier 75% of that permitted slice; the middle 20% is a validation check.
The last 20% is excluded from forecast origins and target labels.
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
from pathlib import Path

from research.btc_lab.btc_candidate_lab import (
    HOUR_MS, _load_timeframe, add_features, metrics,
)


def _donchian_levels(rows, lookback):
    highs, lows = [None] * len(rows), [None] * len(rows)
    for i in range(lookback, len(rows)):
        prior = rows[i - lookback:i]
        highs[i] = max(row["high"] for row in prior)
        lows[i] = min(row["low"] for row in prior)
    return highs, lows


def _direction(value):
    if value is None or value == 0:
        return "NEUTRAL"
    return "BULLISH" if value > 0 else "BEARISH"


def _candidate_predictions(row, lookback, filter_name, threshold):
    breakout = row[f"breakout_{lookback}"]
    if breakout not in ("BULLISH", "BEARISH"):
        return "NEUTRAL"
    if filter_name == "none":
        return breakout
    if filter_name == "ema4h":
        return breakout if breakout == row["ema4h"] else "NEUTRAL"
    if filter_name == "roc4h":
        value = row["roc4h_24h"]
        if value is None or abs(value) < threshold:
            return "NEUTRAL"
        return breakout if _direction(value) == breakout else "NEUTRAL"
    raise ValueError(f"unknown filter: {filter_name}")


def build_samples(data_dir, horizon, neutral_multiple=0.5):
    root = Path(data_dir)
    c15 = _load_timeframe(root, "15m")
    c1 = add_features(_load_timeframe(root, "1h"), "1h")
    c4 = add_features(_load_timeframe(root, "4h"), "4h")
    closes15 = [row["close_time_ms"] for row in c15]
    closes1 = [row["close_time_ms"] for row in c1]
    closes4 = [row["close_time_ms"] for row in c4]
    cutoff_index = int(len(c15) * 0.80) - 1
    cutoff_time = closes15[cutoff_index]

    levels = {}
    for lookback in (10, 20, 40, 55):
        levels[lookback] = _donchian_levels(c1, lookback)

    samples = []
    for i in range(0, cutoff_index + 1, horizon * 4):
        origin = closes15[i]
        target = bisect.bisect_left(closes15, origin + horizon * HOUR_MS)
        if target >= len(c15) or closes15[target] > cutoff_time:
            continue
        i1 = bisect.bisect_right(closes1, origin) - 1
        i4 = bisect.bisect_right(closes4, origin) - 1
        if i1 < 60 or i4 < 60:
            continue
        one, four = c1[i1], c4[i4]
        atr = one["atr14"]
        if atr is None or atr <= 0:
            continue

        price = c15[i]["close"]
        move = c15[target]["close"] - price
        boundary = neutral_multiple * atr * math.sqrt(horizon)
        actual = "BULLISH" if move > boundary else "BEARISH" if move < -boundary else "NEUTRAL"
        ema4 = _direction(
            four["ema20"] - four["ema50"]
            if four["ema20"] is not None and four["ema50"] is not None else None
        )
        row = {
            "origin_close_time_ms": origin,
            "actual": actual,
            "ema4h": ema4,
            "roc4h_24h": four["roc6"],
            "rsi1h": one["rsi14"],
        }
        for lookback, (highs, lows) in levels.items():
            row[f"breakout_{lookback}"] = (
                "BULLISH" if highs[i1] is not None and one["close"] > highs[i1]
                else "BEARISH" if lows[i1] is not None and one["close"] < lows[i1]
                else "NEUTRAL"
            )
        samples.append(row)
    return samples, cutoff_time


def sweep(data_dir, neutral_multiple=0.5):
    all_results = {}
    for horizon in (1, 4, 12):
        samples, cutoff_time = build_samples(data_dir, horizon, neutral_multiple)
        if len(samples) < 100:
            raise ValueError(f"too few samples for {horizon}h")
        split = int(len(samples) * 0.75)
        train, validation = samples[:split], samples[split:]
        actual_train = [row["actual"] for row in train]
        actual_validation = [row["actual"] for row in validation]

        candidates = {}
        for lookback in (10, 20, 40, 55):
            candidates[f"donchian{lookback}_none"] = (
                "none", lookback, 0.0
            )
            candidates[f"donchian{lookback}_ema4h"] = (
                "ema4h", lookback, 0.0
            )
            for threshold in (0.0, 0.0025, 0.005, 0.01):
                candidates[
                    f"donchian{lookback}_roc4h_{threshold:.4f}"
                ] = ("roc4h", lookback, threshold)

        for rsi_threshold in (50, 55, 60, 65, 70, 75):
            name = f"ema4h_rsi1h_{rsi_threshold}"
            candidates[name] = ("rsi", rsi_threshold, 0.0)

        scored = []
        for name, specification in candidates.items():
            filter_name, param, threshold = specification
            if filter_name == "rsi":
                def predict(row, threshold=param):
                    rsi = row["rsi1h"]
                    if rsi is None:
                        return "NEUTRAL"
                    if row["ema4h"] == "BULLISH" and rsi >= threshold:
                        return "BULLISH"
                    if row["ema4h"] == "BEARISH" and rsi <= 100 - threshold:
                        return "BEARISH"
                    return "NEUTRAL"
            else:
                def predict(row, lookback=param, gate=filter_name, cutoff=threshold):
                    return _candidate_predictions(row, lookback, gate, cutoff)

            train_predictions = [predict(row) for row in train]
            validation_predictions = [predict(row) for row in validation]
            train_metrics = metrics(train_predictions, actual_train)
            validation_metrics = metrics(validation_predictions, actual_validation)
            eligible = (
                train_metrics["signal_rate"] >= 0.02
                and (train_metrics["directional_event_coverage"] or 0.0) >= 0.05
            )
            scored.append({
                "name": name,
                "eligible_by_train_coverage": eligible,
                "selection_metrics_train": train_metrics,
                "validation_metrics": validation_metrics,
            })

        # Selection order is fixed before validation is read: training precision,
        # followed by training macro-F1, with signal-rate eligibility applied first.
        scored.sort(
            key=lambda item: (
                item["eligible_by_train_coverage"],
                item["selection_metrics_train"]["directional_precision_including_neutral_misses"] or 0.0,
                item["selection_metrics_train"]["macro_f1"],
            ),
            reverse=True,
        )
        all_results[f"{horizon}h"] = {
            "samples_first_80pct": len(samples),
            "train_samples": len(train),
            "validation_samples": len(validation),
            "train_period": {
                "start_ms": train[0]["origin_close_time_ms"],
                "end_ms": train[-1]["origin_close_time_ms"],
            },
            "validation_period": {
                "start_ms": validation[0]["origin_close_time_ms"],
                "end_ms": validation[-1]["origin_close_time_ms"],
            },
            "top_candidates_ranked_on_train": scored[:15],
            "always_neutral_validation": metrics(
                ["NEUTRAL"] * len(validation), actual_validation
            ),
        }
    return {
        "symbol": "BTCUSDT",
        "source": "binance_usdm",
        "neutral_multiple": neutral_multiple,
        "cutoff_ms": cutoff_time,
        "split": "first 80% only, 75/25 chronological train/validation; last 20% excluded",
        "selection": "predeclared Donchian 10/20/40/55, EMA4h filters, ROC4h thresholds 0/0.25/0.5/1%, RSI cutoffs 50/55/60/65/70/75; rank only on train",
        "minimum_train_coverage": "signal rate >=2% and correct directional-event coverage >=5%",
        "results": all_results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data/btc_usdm_history")
    parser.add_argument("--neutral-multiple", type=float, default=0.5)
    parser.add_argument("--output", default="reports/btc_candidate_threshold_sweep.json")
    args = parser.parse_args()
    report = sweep(args.data_dir, args.neutral_multiple)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for horizon, result in report["results"].items():
        print(
            f"{horizon}: train={result['train_samples']} "
            f"validation={result['validation_samples']}"
        )
        for row in result["top_candidates_ranked_on_train"][:8]:
            score = row["validation_metrics"]
            print(
                f"{row['name']} eligible={row['eligible_by_train_coverage']} "
                f"val_acc={score['accuracy']*100:.2f}% "
                f"base={score['always_neutral_accuracy']*100:.2f}% "
                f"delta={score['delta_vs_always_neutral_pp']:+.2f}pp "
                f"signal={score['signal_rate']*100:.1f}%"
            )
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
