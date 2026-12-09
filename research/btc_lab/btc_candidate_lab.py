#!/usr/bin/env python3
"""Explore fixed BTCUSDT direction hypotheses using only the first 80% of history.

The final 20% is excluded from both forecast origins and forward labels. This is
exploratory train/validation work, not a blind holdout or deployment test.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
from pathlib import Path

LABELS = ("BULLISH", "BEARISH", "NEUTRAL")
HOUR_MS = 3_600_000


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"empty candle archive: {path}")
    for row in rows:
        row["open_time_ms"] = int(row["open_time_ms"])
        row["close_time_ms"] = int(row["close_time_ms"])
        for key in ("open", "high", "low", "close", "volume"):
            if key in row:
                row[key] = float(row[key])
    return rows


def ema(values, period):
    out = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    value = sum(values[:period]) / period
    out[period - 1] = value
    alpha = 2.0 / (period + 1.0)
    for i in range(period, len(values)):
        value = alpha * values[i] + (1.0 - alpha) * value
        out[i] = value
    return out


def atr_wilder(rows, period=14):
    true_ranges = []
    for i, row in enumerate(rows):
        if i == 0:
            true_ranges.append(row["high"] - row["low"])
        else:
            previous_close = rows[i - 1]["close"]
            true_ranges.append(max(
                row["high"] - row["low"],
                abs(row["high"] - previous_close),
                abs(row["low"] - previous_close),
            ))
    out = [None] * len(rows)
    if len(true_ranges) < period:
        return out
    value = sum(true_ranges[:period]) / period
    out[period - 1] = value
    for i in range(period, len(true_ranges)):
        value = ((period - 1) * value + true_ranges[i]) / period
        out[i] = value
    return out


def rsi_wilder(values, period=14):
    out = [None] * len(values)
    if len(values) <= period:
        return out
    deltas = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains = [max(value, 0.0) for value in deltas]
    losses = [max(-value, 0.0) for value in deltas]
    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    def calculate(gain, loss):
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        return 100.0 - 100.0 / (1.0 + gain / loss)

    out[period] = calculate(average_gain, average_loss)
    for i in range(period + 1, len(values)):
        j = i - 1
        average_gain = ((period - 1) * average_gain + gains[j]) / period
        average_loss = ((period - 1) * average_loss + losses[j]) / period
        out[i] = calculate(average_gain, average_loss)
    return out


def roc(values, lookback):
    out = [None] * len(values)
    for i in range(lookback, len(values)):
        previous = values[i - lookback]
        if previous:
            out[i] = values[i] / previous - 1.0
    return out


def donchian(rows, lookback=20):
    highs, lows = [None] * len(rows), [None] * len(rows)
    for i in range(lookback, len(rows)):
        window = rows[i - lookback:i]  # current candle is intentionally excluded
        highs[i] = max(row["high"] for row in window)
        lows[i] = min(row["low"] for row in window)
    return highs, lows


def add_features(rows, timeframe):
    closes = [row["close"] for row in rows]
    ema20, ema50 = ema(closes, 20), ema(closes, 50)
    for i, row in enumerate(rows):
        row["ema20"], row["ema50"] = ema20[i], ema50[i]

    if timeframe == "4h":
        roc6, roc18 = roc(closes, 6), roc(closes, 18)
        for i, row in enumerate(rows):
            row["roc6"], row["roc18"] = roc6[i], roc18[i]
    elif timeframe == "1h":
        roc3, roc12, roc24 = roc(closes, 3), roc(closes, 12), roc(closes, 24)
        don_high, don_low = donchian(rows, 20)
        rsi = rsi_wilder(closes, 14)
        atr = atr_wilder(rows, 14)
        for i, row in enumerate(rows):
            row.update({
                "roc3": roc3[i], "roc12": roc12[i], "roc24": roc24[i],
                "don_high20": don_high[i], "don_low20": don_low[i],
                "rsi14": rsi[i], "atr14": atr[i],
            })
    return rows


def _label(value):
    if value is None or value == 0:
        return "NEUTRAL"
    return "BULLISH" if value > 0 else "BEARISH"


def metrics(predictions, actuals):
    n = len(actuals)
    if not n:
        return {"n": 0}
    correct = sum(p == a for p, a in zip(predictions, actuals))
    neutral_baseline = sum(a == "NEUTRAL" for a in actuals) / n
    signal_indices = [i for i, p in enumerate(predictions) if p in ("BULLISH", "BEARISH")]
    directional_indices = [i for i, a in enumerate(actuals) if a in ("BULLISH", "BEARISH")]
    correct_directional = sum(predictions[i] == actuals[i] for i in signal_indices)
    directional_calls_with_directional_outcome = [
        i for i in signal_indices if actuals[i] in ("BULLISH", "BEARISH")
    ]
    directional_sign_hits = sum(
        predictions[i] == actuals[i]
        for i in directional_calls_with_directional_outcome
    )
    confusion = {
        predicted: {
            actual: sum(p == predicted and a == actual for p, a in zip(predictions, actuals))
            for actual in LABELS
        }
        for predicted in LABELS
    }
    recalls, f1_scores = [], []
    for label in LABELS:
        actual_count = sum(a == label for a in actuals)
        predicted_count = sum(p == label for p in predictions)
        true_positive = confusion[label][label]
        recall = true_positive / actual_count if actual_count else 0.0
        precision = true_positive / predicted_count if predicted_count else 0.0
        recalls.append(recall)
        f1_scores.append(
            2 * precision * recall / (precision + recall)
            if precision + recall else 0.0
        )
    return {
        "n": n,
        "accuracy": correct / n,
        "always_neutral_accuracy": neutral_baseline,
        "delta_vs_always_neutral_pp": 100 * (correct / n - neutral_baseline),
        "signal_rate": len(signal_indices) / n,
        "directional_precision_including_neutral_misses": (
            correct_directional / len(signal_indices) if signal_indices else None
        ),
        "sign_accuracy_when_outcome_is_directional": (
            directional_sign_hits / len(directional_calls_with_directional_outcome)
            if directional_calls_with_directional_outcome else None
        ),
        "directional_event_coverage": (
            directional_sign_hits / len(directional_indices) if directional_indices else None
        ),
        "balanced_accuracy": sum(recalls) / len(recalls),
        "macro_f1": sum(f1_scores) / len(f1_scores),
        "confusion": confusion,
    }


def _load_timeframe(root, interval):
    path = root / f"binance_btcusdt_{interval}.csv"
    rows = read_csv(path)
    if any(row.get("symbol") != "BTCUSDT" or row.get("source") != "binance_usdm"
           or row.get("interval") != interval for row in rows):
        raise ValueError(f"mixed source/product/timeframe in {path}")
    return rows


def evaluate(data_dir, neutral_multiple=0.5):
    if not math.isfinite(float(neutral_multiple)) or neutral_multiple < 0:
        raise ValueError("neutral_multiple must be finite and non-negative")
    root = Path(data_dir)
    candles15 = _load_timeframe(root, "15m")
    candles1 = add_features(_load_timeframe(root, "1h"), "1h")
    candles4 = add_features(_load_timeframe(root, "4h"), "4h")
    closes15 = [row["close_time_ms"] for row in candles15]
    closes1 = [row["close_time_ms"] for row in candles1]
    closes4 = [row["close_time_ms"] for row in candles4]

    cutoff_index = int(len(candles15) * 0.80) - 1
    cutoff_time = closes15[cutoff_index]
    results = {}

    model_names = (
        "always_neutral", "4h_24h_momentum", "4h_72h_momentum",
        "1h_12h_momentum", "1h_donchian20", "4h_ema_trend", "1h_ema_trend",
        "ema_4h_1h_agreement", "4h_momentum_plus_1h_breakout",
        "ema_plus_rsi_1h", "mean_reversion_1h_3h", "roc_24h_alignment",
        "roc_24h_plus_breakout",
    )

    for horizon in (1, 4, 12):
        predictions = {name: [] for name in model_names}
        actuals, origins = [], []
        stride = horizon * 4  # four 15m candles per hour
        for i in range(0, cutoff_index + 1, stride):
            origin = closes15[i]
            target = bisect.bisect_left(closes15, origin + horizon * HOUR_MS)
            # The label also must finish before the 80% cutoff.
            if target >= len(candles15) or closes15[target] > cutoff_time:
                continue
            i1 = bisect.bisect_right(closes1, origin) - 1
            i4 = bisect.bisect_right(closes4, origin) - 1
            if i1 < 60 or i4 < 60:
                continue
            one_hour, four_hour = candles1[i1], candles4[i4]
            atr = one_hour["atr14"]
            if atr is None or atr <= 0:
                continue

            entry = candles15[i]["close"]
            move = candles15[target]["close"] - entry
            boundary = neutral_multiple * atr * math.sqrt(horizon)
            actual = (
                "BULLISH" if move > boundary
                else "BEARISH" if move < -boundary
                else "NEUTRAL"
            )
            ema4 = _label(
                four_hour["ema20"] - four_hour["ema50"]
                if four_hour["ema20"] is not None and four_hour["ema50"] is not None
                else None
            )
            ema1 = _label(
                one_hour["ema20"] - one_hour["ema50"]
                if one_hour["ema20"] is not None and one_hour["ema50"] is not None
                else None
            )
            mom24, mom72 = _label(four_hour["roc6"]), _label(four_hour["roc18"])
            mom12 = _label(one_hour["roc12"])
            breakout = "NEUTRAL"
            if one_hour["don_high20"] is not None and one_hour["close"] > one_hour["don_high20"]:
                breakout = "BULLISH"
            elif one_hour["don_low20"] is not None and one_hour["close"] < one_hour["don_low20"]:
                breakout = "BEARISH"
            ema_agreement = ema4 if ema4 == ema1 else "NEUTRAL"
            momentum_breakout = (
                breakout if breakout in ("BULLISH", "BEARISH") and breakout == mom24
                else "NEUTRAL"
            )
            rsi_signal = (
                "BULLISH" if ema1 == "BULLISH" and one_hour["rsi14"] is not None and one_hour["rsi14"] >= 55
                else "BEARISH" if ema1 == "BEARISH" and one_hour["rsi14"] is not None and one_hour["rsi14"] <= 45
                else "NEUTRAL"
            )
            mean_reversion = _label(one_hour["roc3"])
            mean_reversion = (
                "BEARISH" if mean_reversion == "BULLISH"
                else "BULLISH" if mean_reversion == "BEARISH"
                else "NEUTRAL"
            )
            roc_alignment = (
                _label(four_hour["roc6"])
                if four_hour["roc6"] is not None and one_hour["roc24"] is not None
                and four_hour["roc6"] * one_hour["roc24"] > 0
                else "NEUTRAL"
            )
            roc_breakout = (
                breakout if breakout in ("BULLISH", "BEARISH") and breakout == roc_alignment
                else "NEUTRAL"
            )
            row_predictions = {
                "always_neutral": "NEUTRAL",
                "4h_24h_momentum": mom24,
                "4h_72h_momentum": mom72,
                "1h_12h_momentum": mom12,
                "1h_donchian20": breakout,
                "4h_ema_trend": ema4,
                "1h_ema_trend": ema1,
                "ema_4h_1h_agreement": ema_agreement,
                "4h_momentum_plus_1h_breakout": momentum_breakout,
                "ema_plus_rsi_1h": rsi_signal,
                "mean_reversion_1h_3h": mean_reversion,
                "roc_24h_alignment": roc_alignment,
                "roc_24h_plus_breakout": roc_breakout,
            }
            origins.append(origin)
            actuals.append(actual)
            for name, prediction in row_predictions.items():
                predictions[name].append(prediction)

        if len(actuals) < 100:
            raise ValueError(f"too few samples for horizon {horizon}h: {len(actuals)}")
        split = int(len(actuals) * 0.75)
        results[f"{horizon}h"] = {
            "samples_first_80pct": len(actuals),
            "train_period": {"start_ms": origins[0], "end_ms": origins[split - 1]},
            "validation_period": {"start_ms": origins[split], "end_ms": origins[-1]},
            "train": {
                name: metrics(values[:split], actuals[:split])
                for name, values in predictions.items()
            },
            "validation": {
                name: metrics(values[split:], actuals[split:])
                for name, values in predictions.items()
            },
        }
    return {
        "symbol": "BTCUSDT",
        "source": "binance_usdm",
        "dvol_used": False,
        "neutral_multiple": neutral_multiple,
        "data_cutoff_ms": cutoff_time,
        "split": (
            "First 80% of archive only; chronological 75/25 train/validation. "
            "Last 20% excluded from both origins and forward labels."
        ),
        "no_lookahead": (
            "1h/4h candles selected by close_time_ms <= 15m origin; Donchian "
            "levels exclude current candle; future label must end before cutoff."
        ),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data/btc_usdm_history")
    parser.add_argument("--neutral-multiple", type=float, default=0.5)
    parser.add_argument("--output", default="reports/btc_candidate_lab.json")
    args = parser.parse_args()
    report = evaluate(args.data_dir, args.neutral_multiple)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for horizon, result in report["results"].items():
        print(
            f"{horizon}: train={result['train']['always_neutral']['n']} "
            f"validation={result['validation']['always_neutral']['n']}"
        )
        for name, score in result["validation"].items():
            print(
                f"{name}: acc={score['accuracy']*100:.2f}% "
                f"baseline={score['always_neutral_accuracy']*100:.2f}% "
                f"delta={score['delta_vs_always_neutral_pp']:+.2f}pp "
                f"signals={score['signal_rate']*100:.1f}% "
                f"precision={score['directional_precision_including_neutral_misses']}"
            )
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
