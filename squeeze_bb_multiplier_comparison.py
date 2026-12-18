#!/usr/bin/env python3
"""Controlled 1h Squeeze BB multiplier comparison; research-only, no Telegram/live path."""
import argparse
import csv
import json
import os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
import strategy_experiments as se
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
from tradingview_indicator_timeframe_backtest import (
    fetch_5m, resample, atr_series, MS, DAY
)

TIMEFRAME_MINUTES = 60
INTERVAL_MS = TIMEFRAME_MINUTES * MS


def squeeze_components(rows, bb_multiplier):
    """LazyBear-style squeeze state and 20-bar regression momentum.

    The original LazyBear source's effective BB deviation multiplier is 1.5
    (it reuses multKC in the deviation calculation); the corrected variant
    uses BB=2.0 while retaining KC=1.5. All other formulas are identical.
    """
    n = len(rows)
    closes = [r["close"] for r in rows]
    atr = atr_series(rows, 20)
    squeeze_on = [False] * n
    momentum = [None] * n
    for i in range(19, n):
        window = rows[i - 19:i + 1]
        close_window = closes[i - 19:i + 1]
        mean = sum(close_window) / 20
        sd = (sum((x - mean) ** 2 for x in close_window) / 20) ** 0.5
        av = atr[i]
        if av is not None:
            # BB uses the selected multiplier; KC remains fixed at 1.5 ATR.
            squeeze_on[i] = (
                mean - bb_multiplier * sd > mean - 1.5 * av
                and mean + bb_multiplier * sd < mean + 1.5 * av
            )
        highest = max(r["high"] for r in window)
        lowest = min(r["low"] for r in window)
        donchian_mid = (highest + lowest) / 2
        raw = closes[i] - (donchian_mid + mean) / 2
        vals = []
        for j in range(i - 19, i + 1):
            sub = rows[j - 19:j + 1]
            if len(sub) < 20:
                break
            sma = sum(x["close"] for x in sub) / 20
            don = (max(x["high"] for x in sub) + min(x["low"] for x in sub)) / 2
            vals.append(rows[j]["close"] - (don + sma) / 2)
        if len(vals) == 20:
            x_mean = 9.5
            y_mean = sum(vals) / 20
            denom = sum((k - x_mean) ** 2 for k in range(20))
            slope = sum((k - x_mean) * (v - y_mean) for k, v in enumerate(vals)) / denom
            momentum[i] = y_mean + slope * 9.5
    signals = {}
    for i in range(1, n - 1):
        if squeeze_on[i - 1] and not squeeze_on[i] and momentum[i] is not None and momentum[i - 1] is not None:
            if momentum[i] > 0 and momentum[i] > momentum[i - 1]:
                signals[i] = "LONG"
            elif momentum[i] < 0 and momentum[i] < momentum[i - 1]:
                signals[i] = "SHORT"
    return squeeze_on, momentum, signals


def summarize_variant(rows_by_symbol, start_ms, end_ms, split_ms, fees, fee_diag,
                      funding, funding_diag, bb_multiplier, label):
    trades = []
    symbol_rows = {}
    signal_counts = {}
    for symbol, rows in rows_by_symbol.items():
        if len(rows) < 250:
            continue
        _, _, signals = squeeze_components(rows, bb_multiplier)
        signal_counts[symbol] = len(signals)
        symbol_trades = []
        for i, side in signals.items():
            trigger_ms = rows[i]["time"] + INTERVAL_MS
            if trigger_ms < start_ms or trigger_ms >= end_ms or i + 1 >= len(rows):
                continue
            atr_value = se.atr(rows[max(0, i - 100):i + 1], 14)
            if not atr_value or atr_value <= 0:
                continue
            candidate = {
                "symbol": symbol,
                "side": side,
                "trigger_ms": trigger_ms,
                "entry_ms": rows[i + 1]["time"],
                "entry": rows[i + 1]["open"],
                "atr_15m": atr_value,
                "entry_type": label,
            }
            funding_status = funding_diag.get("per_symbol", {}).get(symbol, {})
            trade = se.simulate_custom(
                candidate, rows, fee_for_symbol(symbol, fees, fa.TAKER_FEE),
                stop_atr_mult=1.5, tp1_r=1, tp2_r=2, tp3_r=3,
                tp1_fraction=0.5, move_be=True, max_hold_hours=48,
                funding_records=funding.get(symbol, []),
                funding_coverage_complete=funding_status.get("coverage_complete", False),
            )
            if trade:
                trade["indicator"] = label
                trade["timeframe_minutes"] = TIMEFRAME_MINUTES
                trade["bb_multiplier"] = bb_multiplier
                trade["kc_multiplier"] = 1.5
                symbol_trades.append(trade)
        trades.extend(bt.non_overlapping(symbol_trades))
    trades = bt.non_overlapping(trades)
    train = [t for t in trades if t["entry_ms"] < split_ms]
    oos = [t for t in trades if t["entry_ms"] >= split_ms]
    sensitivity = bt.cost_sensitivity(oos)
    gate = all(
        sensitivity[k]["n"] >= 30
        and sensitivity[k]["expectancy_r"] > 0
        and sensitivity[k]["profit_factor"] >= 1.20
        for k in ("1.5x", "2.0x")
    )
    return {
        "label": label,
        "bb_multiplier": bb_multiplier,
        "kc_multiplier": 1.5,
        "signals_by_symbol": signal_counts,
        "signals_total": sum(signal_counts.values()),
        "all": bt.metrics(trades),
        "train": bt.metrics(train),
        "oos": bt.metrics(oos),
        "oos_cost_sensitivity": sensitivity,
        "acceptance_gate": gate,
    }, trades



def comparison_delta(original, corrected):
    """Return corrected-minus-original OOS metric deltas using bt.metrics keys."""
    return {
        "oos_trades": corrected["oos"]["n"] - original["oos"]["n"],
        "oos_expectancy_r": corrected["oos"]["expectancy_r"] - original["oos"]["expectancy_r"],
        "oos_profit_factor": corrected["oos"]["profit_factor"] - original["oos"]["profit_factor"],
        "oos_win_rate_pct": corrected["oos"]["win_rate_pct"] - original["oos"]["win_rate_pct"],
    }


def run(days=90, symbols_count=29):
    fa.CAPITAL_USD = float(os.getenv("ACCOUNT_EQUITY_USD", "200"))
    end_ms = fa.now_ms()
    start_ms = end_ms - days * DAY
    data_start = start_ms - 8 * DAY
    symbols = fa.get_liquid_symbols(symbols_count)[:symbols_count]
    if "btc_usdt" not in symbols and symbols:
        symbols[-1] = "btc_usdt"
    with ThreadPoolExecutor(max_workers=4) as pool:
        loaded = list(pool.map(lambda s: (s, fetch_5m(s, data_start, end_ms)), symbols))
    raw_data = dict(loaded)
    rows_by_symbol = {s: resample(raw, TIMEFRAME_MINUTES) for s, raw in raw_data.items()}

    fees, fee_diag = load_fee_schedule(fa, raw_data.keys())
    funding, funding_diag = fetch_funding_universe(fa, raw_data.keys(), start_ms, end_ms)

    # Explicitly set the simulator interval to 1h for both variants.
    old_interval = bt.IV
    bt.IV = INTERVAL_MS
    try:
        split_ms = start_ms + int((end_ms - start_ms) * 0.6)
        original, original_trades = summarize_variant(
            rows_by_symbol, start_ms, end_ms, split_ms, fees, fee_diag,
            funding, funding_diag, 1.5, "LazyBear_original_effective_BB_1.5"
        )
        corrected, corrected_trades = summarize_variant(
            rows_by_symbol, start_ms, end_ms, split_ms, fees, fee_diag,
            funding, funding_diag, 2.0, "Corrected_BB_2.0_KC_1.5"
        )
    finally:
        bt.IV = old_interval

    all_trades = original_trades + corrected_trades
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "exchange": "XT USDT-M public futures",
        "requested_days": days,
        "symbols_requested": symbols_count,
        "symbols_downloaded": len(raw_data),
        "symbols": list(raw_data),
        "bar_counts_5m": {s: len(v) for s, v in raw_data.items()},
        "bar_counts_1h": {s: len(v) for s, v in rows_by_symbol.items()},
        "timeframe_minutes": 60,
        "chronological_split": "60% train / 40% OOS; same timestamp boundary for both variants",
        "variant_definitions": {
            "original": "BB effective multiplier 1.5 (original LazyBear source behavior), KC multiplier 1.5",
            "corrected": "BB multiplier 2.0, KC multiplier 1.5",
        },
        "common_execution": "Closed 1h signal; next 1h open entry; ATR(14)*1.5 stop; TP1/2/3 at 1R/2R/3R with 50/25/25 scale-out; BE after TP1; stop-first; 48h max hold; XT taker fees, slippage reserve, funding when coverage complete.",
        "cost_stress": "1.0x, 1.5x, 2.0x; same fee/funding/exit assumptions for both variants.",
        "acceptance_gate": "At least 30 OOS trades, positive net expectancy and PF >=1.20 at both 1.5x and 2.0x costs. Untouched holdout still required.",
        "fee_schedule": fee_diag,
        "funding_history": funding_diag,
        "comparison": {
            "original": original,
            "corrected": corrected,
            "delta_corrected_minus_original": comparison_delta(original, corrected),,
        },
        "limitations": [
            "Current liquid-symbol universe may introduce survivorship bias.",
            "The two variants differ only in BB squeeze-width multiplier; momentum and all execution assumptions are identical.",
            "No portfolio concurrency/capital allocation cap is modeled.",
            "No production strategy, Telegram message, or live order is modified.",
        ],
    }
    os.makedirs("reports", exist_ok=True)
    with open("reports/squeeze_bb_multiplier_comparison.json", "w") as f:
        json.dump(report, f, indent=2)
    fields = sorted({key for trade in all_trades for key in trade})
    with open("reports/squeeze_bb_multiplier_trades.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(all_trades)
    print(json.dumps({
        "symbols_downloaded": len(raw_data),
        "original": {"oos": original["oos"], "1.5x": original["oos_cost_sensitivity"]["1.5x"],
                     "2.0x": original["oos_cost_sensitivity"]["2.0x"], "gate": original["acceptance_gate"]},
        "corrected": {"oos": corrected["oos"], "1.5x": corrected["oos_cost_sensitivity"]["1.5x"],
                      "2.0x": corrected["oos_cost_sensitivity"]["2.0x"], "gate": corrected["acceptance_gate"]},
        "delta": report["comparison"]["delta_corrected_minus_original"],
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--symbols", type=int, default=29)
    args = parser.parse_args()
    run(args.days, args.symbols)
