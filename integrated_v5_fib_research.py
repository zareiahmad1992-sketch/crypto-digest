#!/usr/bin/env python3
"""Integrated 1H EMA/ADX + BTC confirmation + 15m two-of-three + OB/Fibonacci research.

Research-only. Fully closed candles, next-15m-open execution, fixed frozen cohort.
No live engine or order path is called.
"""
import argparse
import bisect
import csv
import json
import os
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

import futures_alerts as fa
import backtest_xt as bt
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
from strategy_experiments import atr as atr15, simulate_custom
from staged_signal_research import (
    regimes, closed_hour_index, agreed_side, entry_votes,
    in_study_window, evaluate_staged_acceptance_gate, staged_csv_fieldnames,
)
from htf1h_smc15m_research import resample_1h
from htf1h_ob_ichimoku_fib import (
    COHORT_15, atr as atr1h, latest_order_block, update_ob_lifecycle,
    structural_stop, stop_distance_ok, fibonacci_targets, fib_tp1_gate,
    entry_distance_ok,
)

IV = bt.IV
H1 = 3_600_000
COST_MULTIPLIERS = (1.0, 1.5, 2.0)
CANDLES = {}


def two_of_three_votes(votes, side):
    """Require any two of EMA20 pullback, Donchian breakout and relative volume."""
    keys = ("PULLBACK", "BREAKOUT", "VOLUME")
    return sum(bool(votes.get(f"{key}_{side}", False)) for key in keys) >= 2


def build_ob_state(h1, index, side):
    """Build the latest causal 1H OB and its impulse anchors using closed bars only."""
    history = h1[:index + 1]
    if len(history) < 80:
        return None
    ob = latest_order_block(
        history, side, lookback=40, atr_period=14,
        impulse_body_atr=1.8, min_impulse_bars=2, zone="full",
    )
    if ob is None:
        return None
    available_ms = int(history[ob["impulse_end_index"]]["time"] + H1)
    lifecycle = dict(ob)
    for candle in history[ob["index"] + 1:]:
        lifecycle = update_ob_lifecycle(lifecycle, candle)
        if lifecycle["invalidated"]:
            return None
    hourly_atr = atr1h(history, 14)
    if not hourly_atr:
        return None
    impulse = history[ob["impulse_start_index"]:ob["impulse_end_index"] + 1]
    if side == "LONG":
        swing_start = float(history[ob["index"]]["low"])
        swing_end = max(float(row["high"]) for row in impulse)
    else:
        swing_start = float(history[ob["index"]]["high"])
        swing_end = min(float(row["low"]) for row in impulse)
    if (side == "LONG" and swing_end <= swing_start) or (side == "SHORT" and swing_end >= swing_start):
        return None
    return {
        "ob": lifecycle,
        "ob_available_ms": available_ms,
        "atr_1h": hourly_atr,
        "swing_start": swing_start,
        "swing_end": swing_end,
        "impulse_start_ms": int(history[ob["impulse_start_index"]]["time"]),
        "impulse_end_ms": int(history[ob["impulse_end_index"]]["time"]),
    }


def run(days=292, end_ms=1796774400000,
        out="reports/integrated_ema_adx_twoofthree_fib.json",
        csv_path="reports/integrated_ema_adx_twoofthree_fib.csv"):
    global CANDLES
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end = int(end_ms)
    start = end - int(days) * 86_400_000
    symbols = list(COHORT_15)
    data_start = start - 120 * H1

    def download(symbol):
        return symbol, bt.fetch_klines_range(symbol, data_start, end)

    with ThreadPoolExecutor(max_workers=4) as pool:
        CANDLES = dict(pool.map(download, symbols))
    missing = [symbol for symbol in symbols if len(CANDLES.get(symbol, [])) < 500]
    if missing:
        raise SystemExit(f"Insufficient XT candles for frozen cohort: {missing}")

    fees, fee_diagnostics = load_fee_schedule(fa, CANDLES.keys())
    funding_records, funding_diagnostics = fetch_funding_universe(fa, CANDLES.keys(), start, end)

    hourly = {symbol: resample_1h(rows) for symbol, rows in CANDLES.items()}
    regime_map = {symbol: regimes(rows) for symbol, rows in hourly.items()}
    entry_map = {symbol: entry_votes(rows) for symbol, rows in CANDLES.items()}
    hour_ends = {symbol: [row["time"] + H1 for row in rows] for symbol, rows in hourly.items()}
    btc_hourly = hourly["btc_usdt"]
    btc_regimes = regime_map["btc_usdt"]
    btc_ends = hour_ends["btc_usdt"]

    trades_by_cost = {f"{m:.1f}x": [] for m in COST_MULTIPLIERS}
    rows_out = []
    counts = {
        "regime_pass": 0, "two_of_three_pass": 0, "valid_ob": 0,
        "prior_ob_touch": 0, "entry_distance_pass": 0,
        "stop_distance_pass": 0, "fib_tp1_gate_pass": 0,
    }
    rejects = {
        "no_regime_agreement": 0, "no_valid_ob": 0, "no_prior_ob_touch": 0,
        "entry_too_far_from_ob": 0, "invalid_or_out_of_range_stop": 0,
        "fib_tp1_net_rr_below_1.1_at_1.5x": 0,
        "invalid_fib_targets": 0,
    }
    ob_state_cache = {}
    touch_cache = {}

    for symbol, rows in CANDLES.items():
        h1 = hourly[symbol]
        rr = regime_map[symbol]
        ends = hour_ends[symbol]
        votes = entry_map[symbol]
        row_times = [row["time"] for row in rows]
        funding_diag = funding_diagnostics["per_symbol"].get(symbol, {})
        fee = fee_for_symbol(symbol, fees, fa.TAKER_FEE)

        for i in range(100, len(rows) - 1):
            decision_ms = int(rows[i]["time"] + IV)
            if not in_study_window(decision_ms, start, end):
                continue
            ai = closed_hour_index(ends, decision_ms)
            bi = closed_hour_index(btc_ends, decision_ms)
            if ai < 0 or bi < 0 or ai >= len(rr) or bi >= len(btc_regimes):
                continue

            side = agreed_side(
                rr[ai].get("EMA20_50"), rr[ai].get("ADX20_DI"),
                btc_regimes[bi].get("EMA20_50"), btc_regimes[bi].get("ADX20_DI"),
            )
            if side is None:
                rejects["no_regime_agreement"] += 1
                continue
            counts["regime_pass"] += 1
            if not two_of_three_votes(votes[i], side):
                continue
            counts["two_of_three_pass"] += 1

            state_key = (symbol, ai, side)
            if state_key not in ob_state_cache:
                ob_state_cache[state_key] = build_ob_state(h1, ai, side)
            state = ob_state_cache[state_key]
            if state is None:
                rejects["no_valid_ob"] += 1
                continue
            counts["valid_ob"] += 1

            ob = state["ob"]
            ob_key = (symbol, int(ob["time"]), int(state["ob_available_ms"]))
            if ob_key not in touch_cache:
                touch_cache[ob_key] = None
                first = bisect.bisect_left(row_times, state["ob_available_ms"])
                for j in range(first, i):
                    candle = rows[j]
                    if (float(candle["low"]) <= float(ob["high"])
                            and float(candle["high"]) >= float(ob["low"])):
                        touch_cache[ob_key] = int(candle["time"])
                        break
            prior_touch_ms = touch_cache[ob_key]
            # The current signal candle may establish a touch only for a later signal.
            current = rows[i]
            if (prior_touch_ms is None
                    and int(current["time"]) >= int(state["ob_available_ms"])
                    and float(current["low"]) <= float(ob["high"])
                    and float(current["high"]) >= float(ob["low"])):
                touch_cache[ob_key] = int(current["time"])
            if prior_touch_ms is None or prior_touch_ms >= int(current["time"]):
                rejects["no_prior_ob_touch"] += 1
                continue
            counts["prior_ob_touch"] += 1

            entry_bar = rows[i + 1]
            entry = float(entry_bar["open"])
            atr_15m = atr15(rows[max(0, i - 60):i + 1])
            if not atr_15m or entry <= 0:
                continue
            if not entry_distance_ok(entry, ob, side, atr_15m, 0.5):
                rejects["entry_too_far_from_ob"] += 1
                continue
            counts["entry_distance_pass"] += 1

            stop, stop_pct = structural_stop(
                entry, ob, side, state["atr_1h"], buffer_atr=0.25,
            )
            if ((side == "LONG" and stop >= entry)
                    or (side == "SHORT" and stop <= entry)
                    or not stop_distance_ok(stop_pct, 0.008, 0.035)):
                rejects["invalid_or_out_of_range_stop"] += 1
                continue
            counts["stop_distance_pass"] += 1

            targets_map = fibonacci_targets(state["swing_start"], state["swing_end"], side)
            targets = [targets_map[1.382], targets_map[1.500], targets_map[1.618]]
            sign = 1 if side == "LONG" else -1
            if (any(sign * (target - entry) <= 0 for target in targets)
                    or any(sign * (targets[k + 1] - targets[k]) <= 0 for k in range(2))):
                rejects["invalid_fib_targets"] += 1
                continue

            gate_ok, net_tp1_rr_15x = fib_tp1_gate(
                entry, stop, targets_map, side, fee, fa.SLIPPAGE_RESERVE,
                min_net_r=1.1, cost_multiplier=1.5,
            )
            if not gate_ok:
                rejects["fib_tp1_net_rr_below_1.1_at_1.5x"] += 1
                continue
            counts["fib_tp1_gate_pass"] += 1

            candidate = {
                "symbol": symbol, "side": side,
                "trigger_ms": decision_ms, "entry_ms": int(entry_bar["time"]),
                "entry": entry, "atr_15m": atr_15m,
                "adx_1h": rr[ai].get("adx"),
                "entry_type": "TWO_OF_THREE_PULLBACK_BREAKOUT_VOLUME",
            }
            metadata = {
                "regime_pair": "EMA20_50+ADX20_DI",
                "entry_votes": sum(bool(votes[i].get(f"{key}_{side}", False))
                                   for key in ("PULLBACK", "BREAKOUT", "VOLUME")),
                "ob_time": int(ob["time"]),
                "ob_available_ms": int(state["ob_available_ms"]),
                "prior_ob_touch_ms": int(prior_touch_ms),
                "swing_start": state["swing_start"],
                "swing_end": state["swing_end"],
                "stop_mode": "OB_ONLY_ATR_0.25",
                "stop_pct": stop_pct,
                "fib_1382": targets[0], "fib_1500": targets[1], "fib_1618": targets[2],
                "fib_tp1_net_rr_1_5x": net_tp1_rr_15x,
            }
            for multiplier in COST_MULTIPLIERS:
                trade = simulate_custom(
                    candidate, rows, fee, structural_stop_price=stop,
                    target_prices=targets, tp_count=3, tp1_fraction=0.5,
                    exit_policy="be_after_tp1", max_hold_hours=48,
                    cost_multiplier=multiplier,
                    funding_records=funding_records.get(symbol, []),
                    funding_coverage_complete=funding_diag.get("coverage_complete", False),
                )
                if trade:
                    trade.update(metadata)
                    trade["cost_scenario"] = f"{multiplier:.1f}x"
                    trades_by_cost[f"{multiplier:.1f}x"].append(trade)

    split = start + int((end - start) * 0.6)
    stats_by_cost = {}
    for cost_label, raw in trades_by_cost.items():
        trades = bt.non_overlapping(raw)
        train = [trade for trade in trades if trade["entry_ms"] < split]
        oos = [trade for trade in trades if trade["entry_ms"] >= split]
        capped = bt.portfolio_filter(oos, CANDLES, max_positions=fa.MAX_FULL_RISK_POSITIONS)
        stats_by_cost[cost_label] = {
            "all": bt.metrics(trades), "train": bt.metrics(train),
            "oos": bt.metrics(oos), "oos_corr_capped": bt.metrics(capped),
        }
        for trade in trades:
            rows_out.append({"variant": "INTEGRATED_EMA_ADX_2OF3_OB_FIB", **trade})

    funding_complete = all(
        funding_diagnostics["per_symbol"].get(symbol, {}).get("coverage_complete") is True
        for symbol in symbols
    )
    gate = evaluate_staged_acceptance_gate(stats_by_cost, funding_complete=funding_complete)
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "exchange": "XT USDT-M public futures",
        "study_start_ms": start, "study_end_ms": end, "split_timestamp_ms": split,
        "period_days": days, "universe": "frozen_15", "symbols": symbols,
        "funding_coverage_complete": funding_complete,
        "fee_schedule": fee_diagnostics, "funding_history": funding_diagnostics,
        "regime": "EMA20/EMA50 and ADX20/+DI/-DI must agree independently on asset and BTC; asset direction need not copy BTC",
        "entry": "Any two of EMA20 pullback, prior-20-bar breakout and 1.5x relative volume; enter next 15m open",
        "order_block": "Latest causal 1H BOS order block; require a 15m touch after OB availability and before signal candle",
        "stop": "OB distal edge plus 0.25x 1H ATR buffer; accept 0.8%-3.5% stop distance",
        "targets": "1.382/1.500/1.618 extensions from the OB-creating impulse; allocations 50/25/25; BE after TP1",
        "fib_tp1_gate": "Net TP1 reward/risk >=1.1 at 1.5x taker+slippage costs",
        "cost_scenarios": [f"{m:.1f}x" for m in COST_MULTIPLIERS],
        "acceptance_gate": gate,
        "counts": counts, "rejections": rejects,
        "candidate_count": counts["fib_tp1_gate_pass"],
        "stats_by_cost": stats_by_cost,
        "limitations": [
            "Research-only; no live engine, order path, Holdout or automation touched.",
            "This is an integrated development replay on a previously examined 292-day window, not independent final validation.",
            "All 1H regime values use fully closed hourly bars; 15m entries use the next candle open.",
            "The 15m signal requires exactly the user's two-of-three confirmation logic; volume threshold 1.5x and pullback/breakout definitions are explicit exploratory defaults.",
            "Funding coverage is mandatory for eligibility; no reserve fallback can pass the gate.",
            "Current historical OHLC cannot prove tick order or actual maker fill; no XT historical Mark Price series was available.",
        ],
    }
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=staged_csv_fieldnames(rows_out))
        writer.writeheader()
        writer.writerows(rows_out)
    print(json.dumps({"counts": counts, "rejections": rejects, "gate": gate,
                      "stats_by_cost": stats_by_cost, "report": out, "csv": csv_path},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=292)
    parser.add_argument("--end-ms", type=int, default=1796774400000)
    parser.add_argument("--out", default="reports/integrated_v5_fib_research.json")
    parser.add_argument("--csv", default="reports/integrated_v5_fib_research.csv")
    args = parser.parse_args()
    run(args.days, args.end_ms, args.out, args.csv)
