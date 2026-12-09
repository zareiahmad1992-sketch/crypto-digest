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
FROZEN_FORWARD_START_MS = 1_796_774_400_000
CANDLES = {}


def study_boundaries(days, end_ms, forward_start_ms=None, forward_only=False):
    """Return isolated study bounds; forward mode has no Train/OOS re-split."""
    end = int(end_ms)
    if forward_only:
        if forward_start_ms is not None and int(forward_start_ms) != FROZEN_FORWARD_START_MS:
            raise ValueError("forward_start_ms must match the registered freeze timestamp")
        start = FROZEN_FORWARD_START_MS
    else:
        if forward_start_ms is not None:
            raise ValueError("forward_start_ms is only valid with forward_only=True")
        start = end - int(days) * 86_400_000
    if start >= end:
        raise ValueError("study start must be earlier than study end")
    split = start if forward_only else start + int((end - start) * 0.6)
    return start, split


def touch_belongs_to_validation_window(first_touch_ms, study_start_ms, forward_only):
    """Warm-up touches may form state, but cannot start a frozen forward candidate."""
    if not forward_only:
        return True
    if first_touch_ms is None:
        return False
    return int(first_touch_ms) >= int(study_start_ms)


def two_of_three_votes(votes, side):
    """Require any two of EMA20 pullback, Donchian breakout and relative volume."""
    keys = ("PULLBACK", "BREAKOUT", "VOLUME")
    return sum(bool(votes.get(f"{key}_{side}", False)) for key in keys) >= 2


def full_trade_horizon_within_cutoff(entry_ms, cutoff_ms, max_hold_hours=48):
    """Require the entire simulated trade horizon to finish before a data-split cutoff."""
    if float(max_hold_hours) < 0:
        return False
    return int(entry_ms) + int(float(max_hold_hours) * H1) <= int(cutoff_ms)


def within_first_touch_confirmation_window(first_touch_ms, signal_ms, max_bars=1):
    """Return true when the confirmation closes on the touch candle or next N 15m bars."""
    if first_touch_ms is None or int(max_bars) < 0:
        return False
    elapsed = int(signal_ms) - int(first_touch_ms)
    return 0 <= elapsed <= int(max_bars) * IV and elapsed % IV == 0


def entry_distance_metrics(entry, signal_close, ob, side, atr_15m):
    """Describe next-open and signal-close distance from the OB proximal edge in ATR units."""
    if atr_15m <= 0:
        raise ValueError("atr_15m must be positive")
    direction = 1 if side.upper() == "LONG" else -1
    edge = float(ob["high"]) if side.upper() == "LONG" else float(ob["low"])
    signed_entry = (float(entry) - edge) * direction / float(atr_15m)
    signed_close = (float(signal_close) - edge) * direction / float(atr_15m)
    return {
        "ob_edge_price": edge,
        "entry_edge_distance_atr": abs(signed_entry),
        "entry_edge_signed_distance_atr": signed_entry,
        "signal_close_edge_distance_atr": abs(signed_close),
        "signal_close_edge_signed_distance_atr": signed_close,
        "next_open_gap_atr": (float(entry) - float(signal_close)) * direction / float(atr_15m),
        "ob_width_atr15": (float(ob["high"]) - float(ob["low"])) / float(atr_15m),
    }


def _nearest_quantile(values, q):
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    index = int(round((len(ordered) - 1) * q))
    return ordered[index]


def train_entry_distance_summary(rows):
    """Summarize Train-only prior-touch candidates; no thresholds are optimized here."""
    distances = [row["entry_edge_distance_atr"] for row in rows]
    buckets = {
        "<=0.25": sum(value <= 0.25 for value in distances),
        "0.25-0.50": sum(0.25 < value <= 0.50 for value in distances),
        "0.50-1.00": sum(0.50 < value <= 1.00 for value in distances),
        "1.00-2.00": sum(1.00 < value <= 2.00 for value in distances),
        ">2.00": sum(value > 2.00 for value in distances),
    }

    def grouped(key):
        result = {}
        for group in sorted({str(row[key]) for row in rows}):
            values = [row["entry_edge_distance_atr"] for row in rows if str(row[key]) == group]
            result[group] = {
                "n": len(values),
                "median_distance_atr": _nearest_quantile(values, 0.50),
                "p90_distance_atr": _nearest_quantile(values, 0.90),
                "current_0_5_atr_pass_n": sum(value <= 0.50 for value in values),
            }
        return result

    return {
        "sample_n": len(rows),
        "current_0_5_atr_pass_n": sum(row["entry_distance_pass"] for row in rows),
        "current_0_5_atr_reject_n": sum(not row["entry_distance_pass"] for row in rows),
        "distance_quantiles_atr": {
            "p50": _nearest_quantile(distances, 0.50),
            "p75": _nearest_quantile(distances, 0.75),
            "p90": _nearest_quantile(distances, 0.90),
            "p95": _nearest_quantile(distances, 0.95),
        },
        "distance_buckets_atr": buckets,
        "by_side": grouped("side"),
        "by_symbol": grouped("symbol"),
        "mean_prior_touch_to_signal_bars": (
            sum(row["prior_touch_to_signal_bars"] for row in rows) / len(rows) if rows else None
        ),
        "mean_ob_age_at_signal_bars": (
            sum(row["ob_age_at_signal_bars"] for row in rows) / len(rows) if rows else None
        ),
    }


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
        csv_path="reports/integrated_ema_adx_twoofthree_fib.csv",
        diagnostic_csv_path="reports/integrated_v5_train_entry_distance_diagnostics.csv",
        retest_csv_path="reports/integrated_v5_train_ob_retest_candidates.csv",
        retest_trades_csv_path="reports/integrated_v5_train_ob_retest_trades.csv",
        oos_retest_csv_path="reports/integrated_v5_oos_ob_retest_candidates.csv",
        oos_retest_trades_csv_path="reports/integrated_v5_oos_ob_retest_trades.csv",
        forward_start_ms=None, forward_only=False):
    global CANDLES
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end = int(end_ms)
    start, split = study_boundaries(
        days, end, forward_start_ms=forward_start_ms, forward_only=forward_only,
    )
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
    train_entry_diagnostics = []
    train_same_bar_touch_diagnostics = []
    train_retest_candidate_rows = []
    train_retest_seen_ob_keys = set()
    train_retest_counts = {
        "first_confirmation_within_one_bar": 0,
        "excluded_near_train_boundary": 0,
        "valid_stop": 0,
        "valid_fib_targets": 0,
        "tp1_gate_pass": 0,
        "simulated_no_distance_gate": 0,
        "simulated_strict_0_5_atr": 0,
    }
    train_retest_trades = {
        "within_one_bar_no_distance_gate": {f"{m:.1f}x": [] for m in COST_MULTIPLIERS},
        "within_one_bar_strict_0_5_atr": {f"{m:.1f}x": [] for m in COST_MULTIPLIERS},
    }
    oos_retest_candidate_rows = []
    oos_retest_seen_ob_keys = set()
    oos_retest_counts = {
        "first_confirmation_within_one_bar": 0,
        "excluded_near_oos_boundary": 0,
        "valid_stop": 0,
        "valid_fib_targets": 0,
        "tp1_gate_pass": 0,
        "simulated": 0,
    }
    oos_retest_trades = {f"{m:.1f}x": [] for m in COST_MULTIPLIERS}
    train_stage_counts = {
        "regime_pass": 0, "two_of_three_pass": 0, "valid_ob": 0,
        "prior_ob_touch": 0, "first_touch_on_signal_bar": 0, "atr_available": 0,
    }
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
            entry_ms = int(rows[i + 1]["time"])
            is_train_event = entry_ms < split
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
            if is_train_event:
                train_stage_counts["regime_pass"] += 1
            if not two_of_three_votes(votes[i], side):
                continue
            counts["two_of_three_pass"] += 1
            if is_train_event:
                train_stage_counts["two_of_three_pass"] += 1

            state_key = (symbol, ai, side)
            if state_key not in ob_state_cache:
                ob_state_cache[state_key] = build_ob_state(h1, ai, side)
            state = ob_state_cache[state_key]
            if state is None:
                rejects["no_valid_ob"] += 1
                continue
            counts["valid_ob"] += 1
            if is_train_event:
                train_stage_counts["valid_ob"] += 1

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
            # Preserve the original prior-touch rule for the base strategy, but separately
            # record the exact first-touch candle when it also carries a two-of-three signal.
            current = rows[i]
            current_touches_ob = (
                int(current["time"]) >= int(state["ob_available_ms"])
                and float(current["low"]) <= float(ob["high"])
                and float(current["high"]) >= float(ob["low"])
            )
            same_bar_first_touch = prior_touch_ms is None and current_touches_ob
            if same_bar_first_touch:
                touch_cache[ob_key] = int(current["time"])

            # Train-only hypothesis diagnostic: take the first 2-of-3 confirmation
            # on the first OB-touch candle or the immediately following 15m candle.
            # Keep one candidate per OB, use a full 48h exit horizon inside Train,
            # and report both the no-distance-gate sensitivity and the unchanged 0.5 ATR gate.
            first_touch_ms = int(current["time"]) if same_bar_first_touch else prior_touch_ms
            if (is_train_event and ob_key not in train_retest_seen_ob_keys
                    and within_first_touch_confirmation_window(first_touch_ms, current["time"], 1)):
                entry_bar = rows[i + 1]
                retest_entry = float(entry_bar["open"])
                retest_atr = atr15(rows[max(0, i - 60):i + 1])
                if retest_atr and retest_entry > 0:
                    train_retest_seen_ob_keys.add(ob_key)
                    train_retest_counts["first_confirmation_within_one_bar"] += 1
                    distance = entry_distance_metrics(
                        retest_entry, float(current["close"]), ob, side, retest_atr,
                    )
                    distance_pass = entry_distance_ok(retest_entry, ob, side, retest_atr, 0.5)
                    row = {
                        "symbol": symbol,
                        "side": side,
                        "entry_ms": entry_ms,
                        "entry_utc": datetime.fromtimestamp(entry_ms / 1000, tz=timezone.utc).isoformat(),
                        "signal_ms": int(current["time"]),
                        "first_touch_ms": int(first_touch_ms),
                        "touch_to_signal_bars": (int(current["time"]) - int(first_touch_ms)) / IV,
                        "ob_time_ms": int(ob["time"]),
                        "ob_available_ms": int(state["ob_available_ms"]),
                        "ob_age_at_signal_bars": (int(current["time"]) - int(state["ob_available_ms"])) / IV,
                        "signal_close": float(current["close"]),
                        "next_open": retest_entry,
                        "atr_15m": float(retest_atr),
                        "atr_1h": float(state["atr_1h"]),
                        "adx_1h": rr[ai].get("adx"),
                        "pullback_vote": bool(votes[i].get(f"PULLBACK_{side}", False)),
                        "breakout_vote": bool(votes[i].get(f"BREAKOUT_{side}", False)),
                        "volume_vote": bool(votes[i].get(f"VOLUME_{side}", False)),
                        "entry_vote_count": sum(bool(votes[i].get(f"{key}_{side}", False))
                                                 for key in ("PULLBACK", "BREAKOUT", "VOLUME")),
                        **distance,
                        "entry_distance_pass": distance_pass,
                        "stop_pct": None,
                        "fib_tp1_net_rr_1_5x": None,
                        "candidate_status": "PENDING",
                    }
                    # Require the full 48h trade-resolution horizon to end before Train cutoff.
                    if not full_trade_horizon_within_cutoff(entry_ms, split, 48):
                        row["candidate_status"] = "EXCLUDED_TRAIN_BOUNDARY_NO_FULL_48H"
                        train_retest_counts["excluded_near_train_boundary"] += 1
                    else:
                        stop, stop_pct = structural_stop(
                            retest_entry, ob, side, state["atr_1h"], buffer_atr=0.25,
                        )
                        row["stop_pct"] = stop_pct
                        if ((side == "LONG" and stop >= retest_entry)
                                or (side == "SHORT" and stop <= retest_entry)
                                or not stop_distance_ok(stop_pct, 0.008, 0.035)):
                            row["candidate_status"] = "REJECTED_STOP_DISTANCE"
                        else:
                            train_retest_counts["valid_stop"] += 1
                            targets_map = fibonacci_targets(
                                state["swing_start"], state["swing_end"], side,
                            )
                            targets = [targets_map[1.382], targets_map[1.500], targets_map[1.618]]
                            sign = 1 if side == "LONG" else -1
                            targets_valid = (
                                all(sign * (target - retest_entry) > 0 for target in targets)
                                and all(sign * (targets[k + 1] - targets[k]) > 0 for k in range(2))
                            )
                            if not targets_valid:
                                row["candidate_status"] = "REJECTED_FIB_TARGETS"
                            else:
                                train_retest_counts["valid_fib_targets"] += 1
                                gate_ok, net_tp1_rr = fib_tp1_gate(
                                    retest_entry, stop, targets_map, side, fee,
                                    fa.SLIPPAGE_RESERVE, min_net_r=1.1, cost_multiplier=1.5,
                                )
                                row["fib_tp1_net_rr_1_5x"] = net_tp1_rr
                                if not gate_ok:
                                    row["candidate_status"] = "REJECTED_TP1_NET_RR"
                                else:
                                    train_retest_counts["tp1_gate_pass"] += 1
                                    row["candidate_status"] = "SIMULATED_TRAIN_ONLY"
                                    retest_candidate = {
                                        "symbol": symbol,
                                        "side": side,
                                        "trigger_ms": decision_ms,
                                        "entry_ms": entry_ms,
                                        "entry": retest_entry,
                                        "atr_15m": retest_atr,
                                        "adx_1h": rr[ai].get("adx"),
                                        "entry_type": "FIRST_OB_TOUCH_2OF3_WITHIN_1BAR",
                                    }
                                    metadata = {
                                        "ob_time": int(ob["time"]),
                                        "ob_available_ms": int(state["ob_available_ms"]),
                                        "first_touch_ms": int(first_touch_ms),
                                        "touch_to_signal_bars": (int(current["time"]) - int(first_touch_ms)) / IV,
                                        "entry_edge_distance_atr": distance["entry_edge_distance_atr"],
                                        "entry_distance_pass": distance_pass,
                                        "stop_mode": "OB_ONLY_ATR_0.25",
                                        "stop_pct": stop_pct,
                                        "fib_1382": targets[0],
                                        "fib_1500": targets[1],
                                        "fib_1618": targets[2],
                                        "fib_tp1_net_rr_1_5x": net_tp1_rr,
                                    }
                                    train_rows_only = [c for c in rows if int(c["time"]) < split]
                                    for multiplier in COST_MULTIPLIERS:
                                        trade = simulate_custom(
                                            retest_candidate, train_rows_only, fee,
                                            structural_stop_price=stop,
                                            target_prices=targets, tp_count=3,
                                            tp1_fraction=0.5,
                                            exit_policy="be_after_tp1",
                                            max_hold_hours=48,
                                            cost_multiplier=multiplier,
                                            funding_records=funding_records.get(symbol, []),
                                            funding_coverage_complete=funding_diag.get("coverage_complete", False),
                                        )
                                        if trade:
                                            trade.update(metadata)
                                            trade["cost_scenario"] = f"{multiplier:.1f}x"
                                            trade["diagnostic_lane"] = "within_one_bar_no_distance_gate"
                                            train_retest_trades["within_one_bar_no_distance_gate"][f"{multiplier:.1f}x"].append(trade)
                                            if distance_pass:
                                                strict_trade = dict(trade)
                                                strict_trade["diagnostic_lane"] = "within_one_bar_strict_0_5_atr"
                                                train_retest_trades["within_one_bar_strict_0_5_atr"][f"{multiplier:.1f}x"].append(strict_trade)
                                    train_retest_counts["simulated_no_distance_gate"] += 1 if any(
                                        any(t["entry_ms"] == entry_ms and t["symbol"] == symbol
                                            for t in train_retest_trades["within_one_bar_no_distance_gate"][f"{m:.1f}x"])
                                        for m in COST_MULTIPLIERS
                                    ) else 0
                                    if distance_pass:
                                        train_retest_counts["simulated_strict_0_5_atr"] += 1 if any(
                                            any(t["entry_ms"] == entry_ms and t["symbol"] == symbol
                                                for t in train_retest_trades["within_one_bar_strict_0_5_atr"][f"{m:.1f}x"])
                                            for m in COST_MULTIPLIERS
                                        ) else 0
                    train_retest_candidate_rows.append(row)

            # One-time OOS sanity check of the frozen Train-derived hypothesis:
            # first 2-of-3 confirmation on the first OB-touch candle or next 15m bar,
            # with the distance gate removed. This does not enter the formal base gate,
            # is not used for tuning, and is not independent final validation because
            # this historical OOS window was already examined for the baseline strategy.
            if (not is_train_event
                    and in_study_window(entry_ms, split, end)
                    and touch_belongs_to_validation_window(first_touch_ms, start, forward_only)
                    and ob_key not in oos_retest_seen_ob_keys
                    and within_first_touch_confirmation_window(first_touch_ms, current["time"], 1)):
                entry_bar = rows[i + 1]
                oos_entry = float(entry_bar["open"])
                oos_atr = atr15(rows[max(0, i - 60):i + 1])
                if oos_atr and oos_entry > 0:
                    oos_retest_seen_ob_keys.add(ob_key)
                    oos_retest_counts["first_confirmation_within_one_bar"] += 1
                    oos_distance = entry_distance_metrics(
                        oos_entry, float(current["close"]), ob, side, oos_atr,
                    )
                    oos_row = {
                        "symbol": symbol,
                        "side": side,
                        "entry_ms": entry_ms,
                        "entry_utc": datetime.fromtimestamp(entry_ms / 1000, tz=timezone.utc).isoformat(),
                        "signal_ms": int(current["time"]),
                        "first_touch_ms": int(first_touch_ms),
                        "touch_to_signal_bars": (int(current["time"]) - int(first_touch_ms)) / IV,
                        "ob_time_ms": int(ob["time"]),
                        "ob_available_ms": int(state["ob_available_ms"]),
                        "ob_age_at_signal_bars": (int(current["time"]) - int(state["ob_available_ms"])) / IV,
                        "signal_close": float(current["close"]),
                        "next_open": oos_entry,
                        "atr_15m": float(oos_atr),
                        "atr_1h": float(state["atr_1h"]),
                        "adx_1h": rr[ai].get("adx"),
                        "pullback_vote": bool(votes[i].get(f"PULLBACK_{side}", False)),
                        "breakout_vote": bool(votes[i].get(f"BREAKOUT_{side}", False)),
                        "volume_vote": bool(votes[i].get(f"VOLUME_{side}", False)),
                        "entry_vote_count": sum(bool(votes[i].get(f"{key}_{side}", False))
                                                 for key in ("PULLBACK", "BREAKOUT", "VOLUME")),
                        **oos_distance,
                        "candidate_status": "PENDING",
                        "stop_pct": None,
                        "fib_tp1_net_rr_1_5x": None,
                    }
                    if not full_trade_horizon_within_cutoff(entry_ms, end, 48):
                        oos_row["candidate_status"] = "EXCLUDED_OOS_BOUNDARY_NO_FULL_48H"
                        oos_retest_counts["excluded_near_oos_boundary"] += 1
                    else:
                        oos_stop, oos_stop_pct = structural_stop(
                            oos_entry, ob, side, state["atr_1h"], buffer_atr=0.25,
                        )
                        oos_row["stop_pct"] = oos_stop_pct
                        if ((side == "LONG" and oos_stop >= oos_entry)
                                or (side == "SHORT" and oos_stop <= oos_entry)
                                or not stop_distance_ok(oos_stop_pct, 0.008, 0.035)):
                            oos_row["candidate_status"] = "REJECTED_STOP_DISTANCE"
                        else:
                            oos_retest_counts["valid_stop"] += 1
                            oos_targets_map = fibonacci_targets(
                                state["swing_start"], state["swing_end"], side,
                            )
                            oos_targets = [
                                oos_targets_map[1.382],
                                oos_targets_map[1.500],
                                oos_targets_map[1.618],
                            ]
                            sign = 1 if side == "LONG" else -1
                            targets_valid = (
                                all(sign * (target - oos_entry) > 0 for target in oos_targets)
                                and all(sign * (oos_targets[k + 1] - oos_targets[k]) > 0 for k in range(2))
                            )
                            if not targets_valid:
                                oos_row["candidate_status"] = "REJECTED_FIB_TARGETS"
                            else:
                                oos_retest_counts["valid_fib_targets"] += 1
                                gate_ok, oos_tp1_rr = fib_tp1_gate(
                                    oos_entry, oos_stop, oos_targets_map, side, fee,
                                    fa.SLIPPAGE_RESERVE, min_net_r=1.1, cost_multiplier=1.5,
                                )
                                oos_row["fib_tp1_net_rr_1_5x"] = oos_tp1_rr
                                if not gate_ok:
                                    oos_row["candidate_status"] = "REJECTED_TP1_NET_RR"
                                else:
                                    oos_retest_counts["tp1_gate_pass"] += 1
                                    oos_row["candidate_status"] = "SIMULATED_FROZEN_OOS_SANITY_ONLY"
                                    oos_candidate = {
                                        "symbol": symbol,
                                        "side": side,
                                        "trigger_ms": decision_ms,
                                        "entry_ms": entry_ms,
                                        "entry": oos_entry,
                                        "atr_15m": oos_atr,
                                        "adx_1h": rr[ai].get("adx"),
                                        "entry_type": "FIRST_OB_TOUCH_2OF3_WITHIN_1BAR",
                                    }
                                    oos_metadata = {
                                        "ob_time": int(ob["time"]),
                                        "ob_available_ms": int(state["ob_available_ms"]),
                                        "first_touch_ms": int(first_touch_ms),
                                        "touch_to_signal_bars": (int(current["time"]) - int(first_touch_ms)) / IV,
                                        "entry_edge_distance_atr": oos_distance["entry_edge_distance_atr"],
                                        "entry_distance_pass": entry_distance_ok(oos_entry, ob, side, oos_atr, 0.5),
                                        "stop_mode": "OB_ONLY_ATR_0.25",
                                        "stop_pct": oos_stop_pct,
                                        "fib_1382": oos_targets[0],
                                        "fib_1500": oos_targets[1],
                                        "fib_1618": oos_targets[2],
                                        "fib_tp1_net_rr_1_5x": oos_tp1_rr,
                                    }
                                    for multiplier in COST_MULTIPLIERS:
                                        trade = simulate_custom(
                                            oos_candidate, rows, fee,
                                            structural_stop_price=oos_stop,
                                            target_prices=oos_targets, tp_count=3,
                                            tp1_fraction=0.5,
                                            exit_policy="be_after_tp1",
                                            max_hold_hours=48,
                                            cost_multiplier=multiplier,
                                            funding_records=funding_records.get(symbol, []),
                                            funding_coverage_complete=funding_diag.get("coverage_complete", False),
                                        )
                                        if trade:
                                            trade.update(oos_metadata)
                                            trade["cost_scenario"] = f"{multiplier:.1f}x"
                                            trade["diagnostic_lane"] = "frozen_first_touch_one_bar_no_distance_gate"
                                            oos_retest_trades[f"{multiplier:.1f}x"].append(trade)
                                    oos_retest_counts["simulated"] += 1 if any(
                                        any(t["entry_ms"] == entry_ms and t["symbol"] == symbol
                                            for t in oos_retest_trades[f"{m:.1f}x"])
                                        for m in COST_MULTIPLIERS
                                    ) else 0
                    oos_retest_candidate_rows.append(oos_row)

            if prior_touch_ms is None or prior_touch_ms >= int(current["time"]):
                if same_bar_first_touch and is_train_event:
                    entry_bar = rows[i + 1]
                    same_bar_entry = float(entry_bar["open"])
                    same_bar_atr = atr15(rows[max(0, i - 60):i + 1])
                    if same_bar_atr and same_bar_entry > 0:
                        distance = entry_distance_metrics(
                            same_bar_entry, float(current["close"]), ob, side, same_bar_atr,
                        )
                        train_same_bar_touch_diagnostics.append({
                            "touch_context": "FIRST_TOUCH_ON_SIGNAL_BAR",
                            "symbol": symbol,
                            "side": side,
                            "entry_ms": entry_ms,
                            "entry_utc": datetime.fromtimestamp(entry_ms / 1000, tz=timezone.utc).isoformat(),
                            "signal_close": float(current["close"]),
                            "next_open": same_bar_entry,
                            "atr_15m": float(same_bar_atr),
                            "atr_1h": float(state["atr_1h"]),
                            "ob_time_ms": int(ob["time"]),
                            "ob_available_ms": int(state["ob_available_ms"]),
                            "prior_touch_ms": int(current["time"]),
                            "prior_touch_to_signal_bars": 0.0,
                            "ob_age_at_signal_bars": (int(current["time"]) - int(state["ob_available_ms"])) / IV,
                            "adx_1h": rr[ai].get("adx"),
                            "pullback_vote": bool(votes[i].get(f"PULLBACK_{side}", False)),
                            "breakout_vote": bool(votes[i].get(f"BREAKOUT_{side}", False)),
                            "volume_vote": bool(votes[i].get(f"VOLUME_{side}", False)),
                            "entry_vote_count": sum(bool(votes[i].get(f"{key}_{side}", False))
                                                     for key in ("PULLBACK", "BREAKOUT", "VOLUME")),
                            **distance,
                            "entry_distance_pass": entry_distance_ok(
                                same_bar_entry, ob, side, same_bar_atr, 0.5,
                            ),
                        })
                        train_stage_counts["first_touch_on_signal_bar"] += 1
                        train_stage_counts["atr_available"] += 1
                rejects["no_prior_ob_touch"] += 1
                continue
            counts["prior_ob_touch"] += 1
            if is_train_event:
                train_stage_counts["prior_ob_touch"] += 1

            entry_bar = rows[i + 1]
            entry = float(entry_bar["open"])
            atr_15m = atr15(rows[max(0, i - 60):i + 1])
            if not atr_15m or entry <= 0:
                continue
            if is_train_event:
                train_stage_counts["atr_available"] += 1
                distance = entry_distance_metrics(
                    entry, float(current["close"]), ob, side, atr_15m,
                )
                entry_distance_pass = entry_distance_ok(entry, ob, side, atr_15m, 0.5)
                train_entry_diagnostics.append({
                    "symbol": symbol,
                    "side": side,
                    "entry_ms": entry_ms,
                    "entry_utc": datetime.fromtimestamp(entry_ms / 1000, tz=timezone.utc).isoformat(),
                    "signal_close": float(current["close"]),
                    "next_open": entry,
                    "atr_15m": float(atr_15m),
                    "atr_1h": float(state["atr_1h"]),
                    "ob_time_ms": int(ob["time"]),
                    "ob_available_ms": int(state["ob_available_ms"]),
                    "prior_touch_ms": int(prior_touch_ms),
                    "prior_touch_to_signal_bars": (int(current["time"]) - int(prior_touch_ms)) / IV,
                    "ob_age_at_signal_bars": (int(current["time"]) - int(state["ob_available_ms"])) / IV,
                    "adx_1h": rr[ai].get("adx"),
                    "pullback_vote": bool(votes[i].get(f"PULLBACK_{side}", False)),
                    "breakout_vote": bool(votes[i].get(f"BREAKOUT_{side}", False)),
                    "volume_vote": bool(votes[i].get(f"VOLUME_{side}", False)),
                    "entry_vote_count": sum(bool(votes[i].get(f"{key}_{side}", False))
                                             for key in ("PULLBACK", "BREAKOUT", "VOLUME")),
                    **distance,
                    "entry_distance_pass": entry_distance_pass,
                })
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

    train_retest_stats = {}
    train_retest_trade_rows = []
    for lane, scenarios in train_retest_trades.items():
        train_retest_stats[lane] = {}
        for cost_label, raw in scenarios.items():
            chosen = bt.non_overlapping(raw)
            capped_train = bt.portfolio_filter(
                chosen, CANDLES, max_positions=fa.MAX_FULL_RISK_POSITIONS,
            )
            train_retest_stats[lane][cost_label] = {
                "raw_train": bt.metrics(raw),
                "non_overlapping_train": bt.metrics(chosen),
                "portfolio_capped_train": bt.metrics(capped_train),
            }
            for trade in raw:
                train_retest_trade_rows.append({
                    "variant": "TRAIN_ONLY_OB_RETEST_DIAGNOSTIC",
                    "diagnostic_lane": lane,
                    **trade,
                })

    oos_retest_stats = {}
    oos_retest_trade_rows = []
    for cost_label, raw in oos_retest_trades.items():
        chosen = bt.non_overlapping(raw)
        capped_oos = bt.portfolio_filter(
            chosen, CANDLES, max_positions=fa.MAX_FULL_RISK_POSITIONS,
        )
        oos_retest_stats[cost_label] = {
            "raw_oos": bt.metrics(raw),
            "non_overlapping_oos": bt.metrics(chosen),
            "portfolio_capped_oos": bt.metrics(capped_oos),
        }
        for trade in raw:
            oos_retest_trade_rows.append({
                "variant": "FROZEN_OOS_RETEST_SANITY_DIAGNOSTIC",
                **trade,
            })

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
    frozen_forward_gate = None
    if forward_only:
        forward_gate_input = {
            cost_label: {
                "oos_corr_capped": oos_retest_stats.get(cost_label, {}).get("portfolio_capped_oos")
            }
            for cost_label in ("1.5x", "2.0x")
        }
        frozen_forward_gate = evaluate_staged_acceptance_gate(
            forward_gate_input, funding_complete=funding_complete,
        )
    limitations = [
        "Research-only; no live engine, order path, Holdout or automation touched.",
        "All 1H regime values use fully closed hourly bars; 15m entries use the next candle open.",
        "The 15m signal requires exactly the user's two-of-three confirmation logic; volume threshold 1.5x and pullback/breakout definitions are explicit exploratory defaults.",
        "Funding coverage is mandatory for eligibility; no reserve fallback can pass the gate.",
        "The entry-distance diagnostic CSV contains only Train-period prior-touch candidates; a separate diagnostic lane captures first-touch-on-signal-bar events. OOS candidate diagnostics are deliberately omitted and no thresholds are selected from OOS.",
        "The first-touch-on-signal-bar and first-confirmation-within-one-bar lanes are Train-only diagnostics; they do not add trades to base strategy metrics or alter the base prior-touch or 0.5 ATR gates.",
        "Train-only retest diagnostic trades are excluded when a full 48h resolution horizon would cross the Train/OOS split; no OOS candle is used to score these candidates.",
        "The no-distance-gate retest lane is a Train-only sensitivity diagnostic, not a proposed live entry rule. The strict lane retains the current 0.5 ATR distance gate.",
        "A single frozen historical OOS sanity check is separate from the base gate and must not be used for further tuning.",
        "The diagnostic rows describe rejected and accepted entry candidates, not executed trades or realized outcomes; candidate signals may share the same OB and are not independent observations.",
        "Current historical OHLC cannot prove tick order or actual maker fill; no XT historical Mark Price series was available.",
    ]
    if forward_only:
        limitations = [
            item for item in limitations
            if not item.startswith((
                "The entry-distance diagnostic CSV",
                "The first-touch-on-signal-bar and first-confirmation",
                "Train-only retest diagnostic trades",
                "The no-distance-gate retest lane is a Train-only",
                "A single frozen historical OOS sanity check",
            ))
        ]
        limitations.extend([
            "Historical Train-only diagnostics are omitted in forward-only mode; only candidate events after the registered freeze timestamp can be scored.",
            "Forward-only validation begins at the frozen start timestamp; pre-freeze candles are used only for indicator/OB warmup, never as scored entries or exit outcomes.",
            "A full 48h trade horizon must finish before the forward evaluation end. Incomplete boundary candidates are not scored.",
            "The frozen-candidate acceptance gate is applied only to the forward-only retest lane; base-strategy statistics are diagnostic context only.",
            "Forward results are research-only and do not authorize deployment, live orders, automation or Holdout access.",
        ])
    else:
        limitations.append(
            "This is an integrated development replay on a previously examined 292-day window, not independent final validation."
        )
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "exchange": "XT USDT-M public futures",
        "study_start_ms": start, "study_end_ms": end, "split_timestamp_ms": split,
        "period_days": round((end - start) / 86_400_000, 6),
        "validation_mode": "FROZEN_FORWARD_ONLY" if forward_only else "HISTORICAL_TRAIN_OOS",
        "forward_only": bool(forward_only),
        "universe": "frozen_15", "symbols": symbols,
        "funding_coverage_complete": funding_complete,
        "fee_schedule": fee_diagnostics, "funding_history": funding_diagnostics,
        "regime": "EMA20/EMA50 and ADX20/+DI/-DI must agree independently on asset and BTC; asset direction need not copy BTC",
        "entry": "Any two of EMA20 pullback, prior-20-bar breakout and 1.5x relative volume; enter next 15m open",
        "order_block": "Latest causal 1H BOS order block; require a 15m touch after OB availability and before signal candle",
        "stop": "OB distal edge plus 0.25x 1H ATR buffer; accept 0.8%-3.5% stop distance",
        "targets": "1.382/1.500/1.618 extensions from the OB-creating impulse; allocations 50/25/25; BE after TP1",
        "fib_tp1_gate": "Net TP1 reward/risk >=1.1 at 1.5x taker+slippage costs",
        "cost_scenarios": [f"{m:.1f}x" for m in COST_MULTIPLIERS],
        "acceptance_gate": None if forward_only else gate,
        "base_context_acceptance_gate": gate if forward_only else None,
        "counts": counts, "rejections": rejects,
        "candidate_count": counts["fib_tp1_gate_pass"],
        "train_only_entry_distance_diagnostics": train_entry_distance_summary(train_entry_diagnostics),
        "train_only_first_touch_on_signal_bar": train_entry_distance_summary(train_same_bar_touch_diagnostics),
        "train_only_funnel_counts": train_stage_counts,
        "train_only_ob_retest_confirmation_counts": train_retest_counts,
        "train_only_ob_retest_confirmation_stats": train_retest_stats,
        "frozen_oos_retest_sanity_check": None if forward_only else {
            "hypothesis": "first two-of-three 15m confirmation on first OB-touch bar or immediately following bar; no entry-distance gate; existing stop, Fibonacci, TP1 net-RR, costs and 48h exit rules unchanged",
            "historical_oos_window_previously_examined_for_baseline": True,
            "independent_final_validation": False,
            "used_for_tuning": False,
            "formal_acceptance_gate_applied": False,
            "counts": oos_retest_counts,
            "stats_by_cost": oos_retest_stats,
        },
        "frozen_forward_validation": {
            "freeze_start_ms": FROZEN_FORWARD_START_MS,
            "candidate": "first 2-of-3 confirmation on first causal OB-touch candle or immediately following 15m candle; no entry-distance gate",
            "full_48h_trade_horizon_required": True,
            "formal_acceptance_gate": frozen_forward_gate,
            "counts": oos_retest_counts,
            "stats_by_cost": oos_retest_stats,
        } if forward_only else None,
        "stats_by_cost": stats_by_cost,
        "limitations": limitations,
    }
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(csv_path) or ".", exist_ok=True)
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=staged_csv_fieldnames(rows_out))
        writer.writeheader()
        writer.writerows(rows_out)
    os.makedirs(os.path.dirname(diagnostic_csv_path) or ".", exist_ok=True)
    diagnostic_rows = [
        {**row, "touch_context": "PRIOR_TOUCH_BEFORE_SIGNAL"}
        for row in train_entry_diagnostics
    ] + train_same_bar_touch_diagnostics
    diagnostic_fields = sorted({
        key for row in diagnostic_rows for key in row
    }) or [
        "touch_context", "symbol", "side", "entry_ms", "entry_utc", "signal_close", "next_open",
        "atr_15m", "atr_1h", "ob_time_ms", "ob_available_ms", "prior_touch_ms",
        "prior_touch_to_signal_bars", "ob_age_at_signal_bars", "adx_1h",
        "pullback_vote", "breakout_vote", "volume_vote", "entry_vote_count",
        "ob_edge_price", "entry_edge_distance_atr", "entry_edge_signed_distance_atr",
        "signal_close_edge_distance_atr", "signal_close_edge_signed_distance_atr",
        "next_open_gap_atr", "ob_width_atr15", "entry_distance_pass",
    ]
    with open(diagnostic_csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=diagnostic_fields)
        writer.writeheader()
        writer.writerows(diagnostic_rows)
    os.makedirs(os.path.dirname(retest_csv_path) or ".", exist_ok=True)
    retest_fields = sorted({
        key for row in train_retest_candidate_rows for key in row
    }) or [
        "symbol", "side", "entry_ms", "entry_utc", "signal_ms", "first_touch_ms",
        "touch_to_signal_bars", "ob_time_ms", "ob_available_ms", "ob_age_at_signal_bars",
        "signal_close", "next_open", "atr_15m", "atr_1h", "adx_1h",
        "pullback_vote", "breakout_vote", "volume_vote", "entry_vote_count",
        "ob_edge_price", "entry_edge_distance_atr", "entry_edge_signed_distance_atr",
        "signal_close_edge_distance_atr", "signal_close_edge_signed_distance_atr",
        "next_open_gap_atr", "ob_width_atr15", "entry_distance_pass",
        "stop_pct", "fib_tp1_net_rr_1_5x", "candidate_status",
    ]
    with open(retest_csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=retest_fields)
        writer.writeheader()
        writer.writerows(train_retest_candidate_rows)
    os.makedirs(os.path.dirname(retest_trades_csv_path) or ".", exist_ok=True)
    with open(retest_trades_csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=staged_csv_fieldnames(train_retest_trade_rows),
        )
        writer.writeheader()
        writer.writerows(train_retest_trade_rows)
    os.makedirs(os.path.dirname(oos_retest_csv_path) or ".", exist_ok=True)
    oos_fields = sorted({key for row in oos_retest_candidate_rows for key in row}) or [
        "symbol", "side", "entry_ms", "entry_utc", "signal_ms", "first_touch_ms",
        "touch_to_signal_bars", "ob_time_ms", "ob_available_ms", "ob_age_at_signal_bars",
        "signal_close", "next_open", "atr_15m", "atr_1h", "adx_1h",
        "pullback_vote", "breakout_vote", "volume_vote", "entry_vote_count",
        "ob_edge_price", "entry_edge_distance_atr", "entry_edge_signed_distance_atr",
        "signal_close_edge_distance_atr", "signal_close_edge_signed_distance_atr",
        "next_open_gap_atr", "ob_width_atr15", "candidate_status",
        "stop_pct", "fib_tp1_net_rr_1_5x",
    ]
    with open(oos_retest_csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=oos_fields)
        writer.writeheader()
        writer.writerows(oos_retest_candidate_rows)
    os.makedirs(os.path.dirname(oos_retest_trades_csv_path) or ".", exist_ok=True)
    with open(oos_retest_trades_csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=staged_csv_fieldnames(oos_retest_trade_rows),
        )
        writer.writeheader()
        writer.writerows(oos_retest_trade_rows)
    print(json.dumps({"counts": counts, "rejections": rejects, "gate": gate,
                      "train_only_entry_distance_diagnostics": train_entry_distance_summary(train_entry_diagnostics),
                      "train_only_first_touch_on_signal_bar": train_entry_distance_summary(train_same_bar_touch_diagnostics),
                      "train_only_funnel_counts": train_stage_counts,
                      "train_only_ob_retest_confirmation_counts": train_retest_counts,
                      "train_only_ob_retest_confirmation_stats": train_retest_stats,
                      "stats_by_cost": stats_by_cost, "report": out, "csv": csv_path,
                      "diagnostic_csv": diagnostic_csv_path,
                      "retest_csv": retest_csv_path,
                      "retest_trades_csv": retest_trades_csv_path,
                      "frozen_oos_retest_sanity_check": {
                          "counts": oos_retest_counts,
                          "stats_by_cost": oos_retest_stats,
                      },
                      "oos_retest_csv": oos_retest_csv_path,
                      "oos_retest_trades_csv": oos_retest_trades_csv_path},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=292)
    parser.add_argument("--end-ms", type=int, default=1796774400000)
    parser.add_argument("--out", default="reports/integrated_v5_fib_research.json")
    parser.add_argument("--csv", default="reports/integrated_v5_fib_research.csv")
    parser.add_argument("--diagnostic-csv", default="reports/integrated_v5_train_entry_distance_diagnostics.csv")
    parser.add_argument("--retest-csv", default="reports/integrated_v5_train_ob_retest_candidates.csv")
    parser.add_argument("--retest-trades-csv", default="reports/integrated_v5_train_ob_retest_trades.csv")
    parser.add_argument("--oos-retest-csv", default="reports/integrated_v5_oos_ob_retest_candidates.csv")
    parser.add_argument("--oos-retest-trades-csv", default="reports/integrated_v5_oos_ob_retest_trades.csv")
    parser.add_argument("--forward-start-ms", type=int, default=None)
    parser.add_argument("--forward-only", action="store_true")
    args = parser.parse_args()
    run(args.days, args.end_ms, args.out, args.csv, args.diagnostic_csv,
        args.retest_csv, args.retest_trades_csv, args.oos_retest_csv,
        args.oos_retest_trades_csv,
        forward_start_ms=args.forward_start_ms, forward_only=args.forward_only)
