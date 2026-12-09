"""No-lookahead BTCUSDT USD-M direction replay; research metrics only."""
from __future__ import annotations

import argparse
import bisect
import json
import math
from pathlib import Path

from btc_binance_data import load_candles_csv, validate_candle_sequence
from btc_three_stage import analyze_btc

HOUR_MS = 60 * 60 * 1000
BAR_15M_MS = 15 * 60 * 1000
LABELS = ("BULLISH", "BEARISH", "NEUTRAL")


def classify_forward_return(entry_price, exit_price, atr_1h, horizon_hours,
                            neutral_atr_multiple=0.5):
    """Classify movement with a configurable sqrt-time ATR neutral band."""
    values = (entry_price, exit_price, atr_1h, neutral_atr_multiple)
    if not all(math.isfinite(float(value)) for value in values):
        raise ValueError("prices, ATR and neutral multiplier must be finite")
    entry_price, exit_price, atr_1h, neutral_atr_multiple = map(float, values)
    if entry_price <= 0 or exit_price <= 0 or atr_1h < 0 or horizon_hours <= 0:
        raise ValueError("prices/horizon must be positive and ATR non-negative")
    if neutral_atr_multiple < 0:
        raise ValueError("neutral_atr_multiple must be non-negative")
    move = exit_price - entry_price
    threshold = atr_1h * neutral_atr_multiple * math.sqrt(horizon_hours)
    label = "BULLISH" if move > threshold else "BEARISH" if move < -threshold else "NEUTRAL"
    return {
        "label": label,
        "forward_return_pct": 100.0 * move / entry_price,
        "neutral_band_abs": threshold,
        "move_abs": move,
    }


def _score_rows(rows):
    confusion = {prediction: {actual: 0 for actual in LABELS} for prediction in LABELS}
    for row in rows:
        confusion[row["prediction"]][row["actual"]] += 1
    n = len(rows)
    exact = sum(confusion[label][label] for label in LABELS)
    directional_predictions = sum(
        sum(confusion[prediction].values()) for prediction in ("BULLISH", "BEARISH")
    )
    directional_hits = (
        confusion["BULLISH"]["BULLISH"] + confusion["BEARISH"]["BEARISH"]
    )
    directional_outcomes = sum(
        confusion[prediction][actual]
        for prediction in LABELS for actual in ("BULLISH", "BEARISH")
    )
    return {
        "samples": n,
        "exact_three_class_accuracy": exact / n if n else None,
        "directional_precision": (
            directional_hits / directional_predictions if directional_predictions else None
        ),
        "directional_recall": (
            directional_hits / directional_outcomes if directional_outcomes else None
        ),
        "prediction_counts": {
            label: sum(confusion[label].values()) for label in LABELS
        },
        "outcome_counts": {
            label: sum(confusion[prediction][label] for prediction in LABELS)
            for label in LABELS
        },
        "confusion_matrix": confusion,
    }


def _ema_dmi_direction(analysis, timeframe):
    ema20 = analysis.get(f"ema20_{timeframe}")
    ema50 = analysis.get(f"ema50_{timeframe}")
    dmi = analysis.get(f"dmi_{timeframe}")
    if ema20 is None or ema50 is None or not dmi:
        return "UNKNOWN"
    if ema20 > ema50 and dmi["plus_di"] > dmi["minus_di"]:
        return "BULLISH"
    if ema20 < ema50 and dmi["minus_di"] > dmi["plus_di"]:
        return "BEARISH"
    return "NEUTRAL"


def _canonical_label(value):
    return value if value in LABELS else "NEUTRAL"


def _chronological_diagnostic_slices(rows):
    """Score fixed rules on chronological 60/20/20 slices; no parameter fitting."""
    ordered = sorted(rows, key=lambda row: row["origin_close_time_ms"])
    n = len(ordered)
    train_end = int(n * 0.60)
    validation_end = int(n * 0.80)
    partitions = {
        "earlier_60pct": ordered[:train_end],
        "middle_20pct": ordered[train_end:validation_end],
        "latest_20pct_holdout": ordered[validation_end:],
    }
    report = {}
    for name, subset in partitions.items():
        model = _score_rows(subset)
        baseline = _score_rows([
            {"prediction": "NEUTRAL", "actual": row["actual"]} for row in subset
        ])
        report[name] = {
            "samples": model["samples"],
            "start_time_ms": subset[0]["origin_close_time_ms"] if subset else None,
            "end_time_ms": subset[-1]["origin_close_time_ms"] if subset else None,
            "exact_three_class_accuracy": model["exact_three_class_accuracy"],
            "always_neutral_baseline_accuracy": baseline["exact_three_class_accuracy"],
            "accuracy_delta_vs_always_neutral": (
                model["exact_three_class_accuracy"] - baseline["exact_three_class_accuracy"]
                if model["exact_three_class_accuracy"] is not None else None
            ),
            "directional_precision": model["directional_precision"],
            "directional_recall": model["directional_recall"],
            "prediction_counts": model["prediction_counts"],
            "outcome_counts": model["outcome_counts"],
        }
    return {
        "split_definition": "chronological 60% / 20% / latest 20%; fixed model, no tuning",
        "slices": report,
    }


def replay_direction(candles_4h, candles_1h, candles_15m, *,
                     horizons=(1, 4, 12), neutral_atr_multiple=0.5,
                     rolling_bars=120):
    """Replay closed-bar forecasts without using any candle after forecast time.

    Each horizon is sampled at non-overlapping intervals equal to that horizon.
    Trend inputs are capped to rolling_bars to keep CPU bounded. The future label
    uses the first 15m candle close at or after the requested horizon.
    """
    validate_candle_sequence(candles_4h, "4h")
    validate_candle_sequence(candles_1h, "1h")
    validate_candle_sequence(candles_15m, "15m")
    if rolling_bars < 60:
        raise ValueError("rolling_bars must be at least 60")
    horizons = tuple(sorted(set(int(value) for value in horizons)))
    if not horizons or any(value <= 0 for value in horizons):
        raise ValueError("horizons must contain positive whole hours")
    neutral_atr_multiple = float(neutral_atr_multiple)
    if not math.isfinite(neutral_atr_multiple) or neutral_atr_multiple < 0:
        raise ValueError("neutral_atr_multiple must be finite and non-negative")

    closes4 = [int(candle["close_time_ms"]) for candle in candles_4h]
    closes1 = [int(candle["close_time_ms"]) for candle in candles_1h]
    closes15 = [int(candle["close_time_ms"]) for candle in candles_15m]
    rows_by_horizon = {horizon: [] for horizon in horizons}
    skipped = {horizon: {"insufficient_history": 0, "no_forward_candle": 0}
               for horizon in horizons}
    first_usable = max(
        (horizon * HOUR_MS + BAR_15M_MS - 1) // BAR_15M_MS for horizon in horizons
    )

    for horizon in horizons:
        stride = horizon * HOUR_MS // BAR_15M_MS
        for index15 in range(first_usable, len(candles_15m), stride):
            origin = candles_15m[index15]
            origin_time = int(origin["close_time_ms"])
            end_index = bisect.bisect_left(closes15, origin_time + horizon * HOUR_MS)
            if end_index >= len(candles_15m):
                skipped[horizon]["no_forward_candle"] += 1
                continue

            end4 = bisect.bisect_right(closes4, origin_time)
            end1 = bisect.bisect_right(closes1, origin_time)
            start15 = max(0, index15 - rolling_bars + 1)
            if end4 < 60 or end1 < 60 or index15 - start15 + 1 < 60:
                skipped[horizon]["insufficient_history"] += 1
                continue

            history4 = candles_4h[max(0, end4 - rolling_bars):end4]
            history1 = candles_1h[max(0, end1 - rolling_bars):end1]
            history15 = candles_15m[start15:index15 + 1]
            if history4[-1]["close_time_ms"] > origin_time or history1[-1]["close_time_ms"] > origin_time:
                raise AssertionError("lookahead guard: future HTF candle selected")

            analysis = analyze_btc(history4, history1, history15)
            atr1 = analysis["movement"]["atr_1h"]
            actual = classify_forward_return(
                origin["close"], candles_15m[end_index]["close"], atr1,
                horizon, neutral_atr_multiple,
            )
            rows_by_horizon[horizon].append({
                "origin_close_time_ms": origin_time,
                "outcome_close_time_ms": int(candles_15m[end_index]["close_time_ms"]),
                "prediction": analysis["trend"],
                "trend_4h": analysis.get("trend_4h", "UNKNOWN"),
                "trend_1h": analysis.get("trend_1h", "UNKNOWN"),
                "structure_4h": analysis.get("structure_4h", "UNKNOWN"),
                "structure_1h": analysis.get("structure_1h", "UNKNOWN"),
                "ema_dmi_4h": _ema_dmi_direction(analysis, "4h"),
                "ema_dmi_1h": _ema_dmi_direction(analysis, "1h"),
                "past_horizon_momentum": classify_forward_return(
                    candles_15m[index15 - stride]["close"],
                    origin["close"], atr1, horizon, neutral_atr_multiple,
                )["label"],
                "actual": actual["label"],
                "entry_close": float(origin["close"]),
                "outcome_close": float(candles_15m[end_index]["close"]),
                "forward_return_pct": actual["forward_return_pct"],
                "neutral_band_abs": actual["neutral_band_abs"],
                "atr_1h": atr1,
            })

    results = {}
    variant_fields = {
        "combined_4h_1h": "prediction",
        "4h_full_vote": "trend_4h",
        "1h_full_vote": "trend_1h",
        "4h_structure_only": "structure_4h",
        "1h_structure_only": "structure_1h",
        "4h_ema_dmi_only": "ema_dmi_4h",
        "1h_ema_dmi_only": "ema_dmi_1h",
        "past_horizon_momentum": "past_horizon_momentum",
    }
    for horizon, rows in rows_by_horizon.items():
        baseline = _score_rows([
            {"prediction": "NEUTRAL", "actual": row["actual"]} for row in rows
        ])
        variants = {}
        for name, field in variant_fields.items():
            variants[name] = _score_rows([
                {"prediction": _canonical_label(row[field]), "actual": row["actual"]}
                for row in rows
            ])
        both_ema_dmi = []
        for row in rows:
            left, right = row["ema_dmi_4h"], row["ema_dmi_1h"]
            combined = left if left == right and left in ("BULLISH", "BEARISH") else "NEUTRAL"
            both_ema_dmi.append({"prediction": combined, "actual": row["actual"]})
        variants["ema_dmi_4h_1h_agreement"] = _score_rows(both_ema_dmi)
        stage_diagnostics = {}
        for field in ("trend_4h", "trend_1h", "structure_4h", "structure_1h",
                      "ema_dmi_4h", "ema_dmi_1h", "prediction"):
            stage_diagnostics[field] = {
                label: sum(_canonical_label(row[field]) == label for row in rows)
                for label in LABELS
            }
        current_metrics = _score_rows(rows)
        results[f"{horizon}h"] = {
            **current_metrics,
            "always_neutral_baseline_accuracy": baseline["exact_three_class_accuracy"],
            "accuracy_delta_vs_always_neutral": (
                current_metrics["exact_three_class_accuracy"] - baseline["exact_three_class_accuracy"]
                if current_metrics["exact_three_class_accuracy"] is not None else None
            ),
            "variant_scores": variants,
            "stage_diagnostics": stage_diagnostics,
            "chronological_diagnostic_slices": _chronological_diagnostic_slices(rows),
            "skipped": skipped[horizon],
            "sampling": f"one observation every {horizon}h; horizons are non-overlapping",
            "neutral_atr_multiple": float(neutral_atr_multiple),
            "rows": rows,
        }
    return {
        "symbol": "BTCUSDT",
        "source": "binance_usdm",
        "method": "closed candles only; no-lookahead HTF alignment",
        "rolling_bars": rolling_bars,
        "results": results,
    }


def _parse_ints(value):
    try:
        return tuple(int(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected comma-separated whole hours") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default="data/btc_usdm_history")
    parser.add_argument("--horizons", type=_parse_ints, default=(1, 4, 12))
    parser.add_argument("--neutral-atr-multiple", type=float, default=0.5)
    parser.add_argument("--rolling-bars", type=int, default=120)
    parser.add_argument("--output", default="reports/btc_direction_replay.json")
    args = parser.parse_args()
    root = Path(args.data_dir)
    datasets = {
        interval: load_candles_csv(root / f"binance_btcusdt_{interval}.csv", interval)
        for interval in ("15m", "1h", "4h")
    }
    report = replay_direction(
        datasets["4h"], datasets["1h"], datasets["15m"],
        horizons=args.horizons,
        neutral_atr_multiple=args.neutral_atr_multiple,
        rolling_bars=args.rolling_bars,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    for horizon, metrics in report["results"].items():
        print(
            f"{horizon}: n={metrics['samples']} "
            f"3-way_accuracy={metrics['exact_three_class_accuracy']} "
            f"directional_precision={metrics['directional_precision']} "
            f"directional_recall={metrics['directional_recall']} "
            f"predictions={metrics['prediction_counts']} "
            f"outcomes={metrics['outcome_counts']} skipped={metrics['skipped']}"
        )
    print(f"Report: {output}")


if __name__ == "__main__":
    main()
