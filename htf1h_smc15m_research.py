#!/usr/bin/env python3
"""Fixed-cohort XT 1H OB pullback + 15m Ichimoku/BOS + Fib extension research.

Only fully closed candles are used for signals. Entry is the next 15m open.
No live orders are created. Holdout is not read or used.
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
from strategy_experiments import simulate_custom
from xt_fee_schedule import load_fee_schedule, fee_for_symbol
from xt_funding_history import fetch_funding_universe
from htf1h_ob_ichimoku_fib import (
    COHORT_15, atr, confirmed_swings, latest_order_block, update_ob_lifecycle,
    ichimoku_filter_1h, ichimoku_filter_15m, volume_confirmed, local_bos_15m,
    entry_distance_ok, confirm_15m_entry, structural_stop, stop_distance_ok,
    fibonacci_targets, fib_tp1_gate, excursion_metrics, path_event_metrics,
)

COHORT = list(COHORT_15)
IV = bt.IV
H1 = 3_600_000
COST_MULTIPLIERS = (1.0, 1.5)
MIN_NET_TP1_R = 1.1
STRATEGY_PREROLL_MS = 220 * IV
SNAPSHOT_MARGIN_H1 = 120
SNAPSHOT_PREROLL_MS = (SNAPSHOT_MARGIN_H1 + 55) * H1


def strategy_rows_for_backtest(rows, start_ms):
    """Keep the exact historical 55h strategy warm-up window.

    Snapshot-only extra pre-roll stays in downloaded memory and is not fed into
    the strategy, preserving the original signal/backtest input window.
    """
    cutoff = int(start_ms) - STRATEGY_PREROLL_MS
    return [row for row in rows if int(row["time"]) >= cutoff]


def candle_snapshot_enabled():
    return os.environ.get("CANDLE_SNAPSHOT_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on"
    }


def resolve_end_ms():
    """Use a fixed UTC cutoff when supplied; otherwise use current exchange time."""
    configured = os.environ.get("BACKTEST_END_MS", "").strip()
    return int(configured) if configured else fa.now_ms()




def trendline_filter_enabled():
    """Keep the frozen trendline gate on unless an isolated ablation opts out."""
    value = os.environ.get("TRENDLINE_FILTER_ENABLED", "true").strip().lower()
    return value not in {"0", "false", "no", "off"}


def resolve_stop_mode():
    """Return the selected research stop mode; production baseline remains S/R."""
    value = os.environ.get("STOP_MODE", "sr").strip().lower()
    if value not in {"sr", "ob"}:
        raise ValueError("STOP_MODE must be 'sr' or 'ob'")
    return value


def universe_history_requirement(days):
    """Describe the actual requested study window, not a hard-coded 360 days."""
    return (
        f"Requested study window: {int(days)} days. Symbol eligibility requires "
        "at least 90% candle coverage plus first/last-bar checks within the "
        "10% window-edge tolerance; insufficient symbols remain explicitly "
        "reported and are not replaced after results are observed."
    )


def trendline_definition(enabled):
    if enabled:
        return (
            "LONG requires the latest two already-confirmed 1H swing lows to form "
            "a rising support line and latest close above its projected value. "
            "SHORT requires the latest two already-confirmed 1H swing highs to "
            "form a falling resistance line and latest close below its projected value."
        )
    return (
        "Trendline geometry is still calculated for diagnostics, but the trendline "
        "eligibility gate is DISABLED for this explicitly labeled ablation."
    )


def selected_stop_definition(mode):
    if mode == "sr":
        return (
            "LONG stop = min(OB low, latest confirmed 1H swing support) - "
            "0.25*ATR14(1H). SHORT stop = max(OB high, latest confirmed 1H "
            "swing resistance) + 0.25*ATR14(1H). If the relevant confirmed "
            "S/R is unavailable, no setup is eligible."
        )
    if mode == "ob":
        return (
            "OB-only diagnostic stop: LONG = OB low - 0.25*ATR14(1H); "
            "SHORT = OB high + 0.25*ATR14(1H). Confirmed S/R does not alter "
            "the stop in this ablation."
        )
    raise ValueError("stop mode must be 'sr' or 'ob'")


def structural_stop_for_mode(entry, ob, side, atr_1h, support=None, resistance=None, mode=None):
    """Calculate either the frozen OB+S/R stop or the isolated OB-only stop."""
    selected = resolve_stop_mode() if mode is None else str(mode).strip().lower()
    if selected not in {"sr", "ob"}:
        raise ValueError("stop mode must be 'sr' or 'ob'")
    if selected == "ob":
        support = resistance = None
    return structural_stop(entry, ob, side, atr_1h, buffer_atr=0.25,
                           support=support, resistance=resistance)


def resample_1h(rows):
    """Build only complete 1H bars from four consecutive closed 15m bars."""
    buckets = {}
    for row in rows:
        bucket = (row["time"] // H1) * H1
        buckets.setdefault(bucket, []).append(row)
    result = []
    for timestamp, group in sorted(buckets.items()):
        group.sort(key=lambda x: x["time"])
        expected = [timestamp + k * IV for k in range(4)]
        if len(group) != 4 or [x["time"] for x in group] != expected:
            continue
        result.append({
            "time": timestamp,
            "open": group[0]["open"],
            "high": max(x["high"] for x in group),
            "low": min(x["low"] for x in group),
            "close": group[-1]["close"],
            "volume": sum(x["volume"] for x in group),
        })
    return result


def last_confirmed_sr(h1, index):
    """Latest confirmed swing S/R; pivots are usable only after right bars close."""
    offset = max(0, index - 79)
    recent = h1[offset:index + 1]
    highs, lows = confirmed_swings(recent, 2, 2)
    highs = [p for p in highs if p[2] <= len(recent) - 1]
    lows = [p for p in lows if p[2] <= len(recent) - 1]
    return (highs[-1][1] if highs else None,
            lows[-1][1] if lows else None)


def confirmed_trendline(h1, index, side):
    """Use the last two already-confirmed rising lows / falling highs."""
    offset = max(0, index - 79)
    recent = h1[offset:index + 1]
    highs, lows = confirmed_swings(recent, 2, 2)
    eligible_highs = [p for p in highs if p[2] <= len(recent) - 1]
    eligible_lows = [p for p in lows if p[2] <= len(recent) - 1]
    side = side.upper()
    pivots = eligible_lows if side == "LONG" else eligible_highs
    if len(pivots) < 2:
        return None
    first, second = pivots[-2], pivots[-1]
    if second[0] <= first[0]:
        return None
    slope = (second[1] - first[1]) / (second[0] - first[0])
    if (side == "LONG" and slope <= 0) or (side == "SHORT" and slope >= 0):
        return None
    projected = second[1] + slope * ((len(recent) - 1) - second[0])
    close = float(recent[-1]["close"])
    if (side == "LONG" and close <= projected) or (side == "SHORT" and close >= projected):
        return None
    return {
        "kind": "rising_support" if side == "LONG" else "falling_resistance",
        "start_ms": int(recent[first[0]]["time"]),
        "end_ms": int(recent[second[0]]["time"]),
        "start_price": float(first[1]),
        "end_price": float(second[1]),
        "projected_price": float(projected),
        "slope_per_bar": float(slope),
    }


def build_h1_state(h1, index):
    """Return a closed-1H directional regime and its latest still-valid OB."""
    history = h1[:index + 1]
    if len(history) < 80:
        return None
    if ichimoku_filter_1h(history, "LONG"):
        side = "LONG"
    elif ichimoku_filter_1h(history, "SHORT"):
        side = "SHORT"
    else:
        return None

    ob = latest_order_block(history, side, lookback=40, atr_period=14,
                            impulse_body_atr=1.8, min_impulse_bars=2, zone="full")
    if ob is None:
        return None

    # The OB is knowable only after its displacement/BOS candle has closed.
    ob_available_ms = int(history[ob["impulse_end_index"]]["time"] + H1)
    lifecycle = dict(ob)
    for candle in history[ob["index"] + 1:]:
        lifecycle = update_ob_lifecycle(lifecycle, candle)
        if lifecycle["invalidated"]:
            return None

    atr1 = atr(history, 14)
    if not atr1:
        return None
    resistance, support = last_confirmed_sr(h1, index)
    trendline = confirmed_trendline(h1, index, side)
    impulse = history[ob["impulse_start_index"]:ob["impulse_end_index"] + 1]
    if side == "LONG":
        swing_start = float(history[ob["index"]]["low"])
        swing_end = max(float(x["high"]) for x in impulse)
    else:
        swing_start = float(history[ob["index"]]["high"])
        swing_end = min(float(x["low"]) for x in impulse)

    if (side == "LONG" and swing_end <= swing_start) or (side == "SHORT" and swing_end >= swing_start):
        return None

    return {
        "side": side,
        "ob": lifecycle,
        "ob_available_ms": ob_available_ms,
        "atr_1h": atr1,
        "support_1h": support,
        "resistance_1h": resistance,
        "trendline_1h": trendline,
        "swing_start": swing_start,
        "swing_end": swing_end,
        "impulse_start_ms": int(history[ob["impulse_start_index"]]["time"]),
        "impulse_end_ms": int(history[ob["impulse_end_index"]]["time"]),
    }


def empty_metrics():
    return bt.metrics([])


def summarize_rows(rows):
    return bt.metrics(rows)


def overlap_diagnostics(trades):
    """Summarize true position overlap after de-duplicating cost-scenario copies."""
    unique = {}
    for trade in trades:
        key = (trade.get("setup_id") or
               f"{trade.get('symbol')}:{trade.get('side')}:{trade.get('entry_ms')}")
        unique[key] = trade
    rows = list(unique.values())
    events = []
    for trade in rows:
        events.append((int(trade["entry_ms"]), 1, trade))
        events.append((int(trade["close_ms"]), -1, trade))
    # Close events are processed before opens at the same timestamp.
    events.sort(key=lambda item: (item[0], item[1]))
    active = {}
    max_active = 0
    overlap_pairs = []
    for timestamp, kind, trade in events:
        key = trade.get("setup_id") or f"{trade.get('symbol')}:{trade.get('entry_ms')}"
        if kind < 0:
            active.pop(key, None)
            continue
        for other_key, other in active.items():
            start = max(int(other["entry_ms"]), int(trade["entry_ms"]))
            end = min(int(other["close_ms"]), int(trade["close_ms"]))
            if end > start:
                overlap_pairs.append({
                    "symbol_a": other.get("symbol"), "side_a": other.get("side"),
                    "symbol_b": trade.get("symbol"), "side_b": trade.get("side"),
                    "overlap_start_ms": start, "overlap_end_ms": end,
                    "overlap_minutes": round((end - start) / 60000, 2),
                    "same_direction": other.get("side") == trade.get("side"),
                })
        active[key] = trade
        max_active = max(max_active, len(active))
    return {
        "unique_trades": len(rows),
        "max_concurrent_positions": max_active,
        "overlap_pair_count": len(overlap_pairs),
        "overlap_pairs": overlap_pairs,
    }


def make_entry_variant(candidate, rows, model, wait_bars=4, stop_mode="sr"):
    """Create a causal execution variant from one already-approved signal setup."""
    times = [int(r["time"]) for r in rows]
    start = bisect.bisect_left(times, int(candidate["entry_ms"]))
    if start >= len(rows) or times[start] != int(candidate["entry_ms"]):
        return None, "missing_entry_bar", 0
    side = candidate["side"]
    if model == "B_delay_1bar":
        idx = start + 1
        if idx >= len(rows):
            return None, "no_delayed_bar", 0
        bar = rows[idx]
        wait_bar = rows[start]
        ob = candidate["ob"]
        pending_stop, _ = structural_stop_for_mode(
            candidate["entry"], ob, side, candidate["atr_1h"],
            support=candidate.get("support_1h"), resistance=candidate.get("resistance_1h"),
            mode=stop_mode,
        )
        # The first candle is the waiting period; only its range can invalidate
        # the delayed entry before the next candle opens.
        stop_touched = (float(wait_bar["low"]) <= pending_stop) if side == "LONG" else (float(wait_bar["high"]) >= pending_stop)
        if stop_touched:
            return None, "cancelled_stop_touched", 1
        h1 = resample_1h(rows)
        invalidated = any(
            int(hour["time"]) + H1 > int(candidate["entry_ms"])
            and int(hour["time"]) + H1 <= int(bar["time"])
            and ((side == "LONG" and float(hour["close"]) < float(ob["low"]))
                 or (side == "SHORT" and float(hour["close"]) > float(ob["high"])))
            for hour in h1
        )
        if invalidated:
            return None, "cancelled_ob_invalidated", 1
        variant = dict(candidate)
        variant.update(entry_ms=int(bar["time"]), entry=float(bar["open"]),
                       entry_type=model, entry_wait_bars=1)
        return variant, "filled", 1
    if model != "C_OB_limit":
        raise ValueError("unknown entry model")
    ob = candidate["ob"]
    limit_price = float(ob["high"] if side == "LONG" else ob["low"])
    h1 = resample_1h(rows)
    for offset in range(wait_bars):
        idx = start + offset
        if idx >= len(rows):
            break
        bar = rows[idx]
        pending_stop, _ = structural_stop_for_mode(
            limit_price, ob, side, candidate["atr_1h"],
            support=candidate.get("support_1h"), resistance=candidate.get("resistance_1h"),
            mode=stop_mode,
        )
        opened = float(bar["open"])
        # A stop-level touch before or in the same candle as a limit touch cancels
        # the order; OHLC cannot establish a favorable intrabar sequence.
        stop_touched = (float(bar["low"]) <= pending_stop) if side == "LONG" else (float(bar["high"]) >= pending_stop)
        if stop_touched:
            return None, "cancelled_stop_touched", offset
        invalidated = any(
            int(hour["time"]) + H1 > int(candidate["entry_ms"])
            and int(hour["time"]) + H1 <= int(bar["time"])
            and ((side == "LONG" and float(hour["close"]) < float(ob["low"]))
                 or (side == "SHORT" and float(hour["close"]) > float(ob["high"])))
            for hour in h1
        )
        if invalidated:
            return None, "cancelled_ob_invalidated", offset
        if side == "LONG":
            touched = float(bar["low"]) <= limit_price
            fill = min(opened, limit_price) if opened <= limit_price else limit_price
        else:
            touched = float(bar["high"]) >= limit_price
            fill = max(opened, limit_price) if opened >= limit_price else limit_price
        if touched:
            variant = dict(candidate)
            filled_at_open = (opened <= limit_price) if side == "LONG" else (opened >= limit_price)
            variant.update(entry_ms=int(bar["time"]), entry=fill,
                           entry_type=model, entry_wait_bars=offset, limit_price=limit_price,
                           limit_filled_at_open=filled_at_open)
            return variant, "filled", offset
    return None, "unfilled_timeout", wait_bars


def run(days=360, out="reports/htf1h_smc15m_research.json",
        csv_path="reports/htf1h_smc15m_trades.csv"):
    fa.COINGLASS_MARKET_MAP, fa.TABDEAL_MARKET_MAP = {}, {}
    end_ms = resolve_end_ms()
    start_ms = end_ms - int(days) * 86_400_000

    snapshot_enabled = candle_snapshot_enabled()
    use_trendline_filter = trendline_filter_enabled()
    selected_stop_mode = resolve_stop_mode()
    download_preroll_ms = SNAPSHOT_PREROLL_MS if snapshot_enabled else STRATEGY_PREROLL_MS

    def download(symbol):
        return symbol, bt.fetch_klines_range(symbol, start_ms - download_preroll_ms, end_ms)

    with ThreadPoolExecutor(max_workers=5) as pool:
        downloaded = dict(pool.map(download, COHORT))
    expected_bars = int(days * 24 * 4)
    minimum_coverage = 0.90
    history_coverage = {}
    available = {}
    for symbol, rows in downloaded.items():
        in_period = [x for x in rows if start_ms <= int(x["time"]) < end_ms]
        coverage = len(in_period) / max(1, expected_bars)
        first_ok = bool(in_period) and int(in_period[0]["time"]) <= start_ms + int(days * 86400000 * 0.10)
        last_ok = bool(in_period) and int(in_period[-1]["time"]) + IV >= end_ms - int(days * 86400000 * 0.10)
        eligible = coverage >= minimum_coverage and first_ok and last_ok
        history_coverage[symbol] = {
            "bars_in_period": len(in_period), "expected_bars": expected_bars,
            "coverage_ratio": round(coverage, 6), "first_bar_ms": int(in_period[0]["time"]) if in_period else None,
            "last_bar_ms": int(in_period[-1]["time"]) if in_period else None,
            "eligible_90pct": eligible,
        }
        if eligible:
            # Keep the strategy's original 55h pre-roll even when an opt-in
            # snapshot download fetched additional earlier candles.
            available[symbol] = (
                strategy_rows_for_backtest(rows, start_ms) if snapshot_enabled else rows
            )
    missing = [s for s in COHORT if s not in available]
    if "btc_usdt" not in available:
        raise SystemExit("Insufficient XT BTC history")

    fees, fee_diagnostics = load_fee_schedule(fa, available.keys())
    funding, funding_diagnostics = fetch_funding_universe(fa, available.keys(), start_ms, end_ms)

    candidates = []
    counts = {
        "closed_1h_regime": 0, "valid_1h_ob": 0, "trendline_sr_pass": 0,
        "prior_15m_ob_touch": 0,
        "15m_prior_touch": 0, "15m_ichimoku_pass": 0,
        "15m_volume_pass": 0, "15m_bos_pass": 0,
        "15m_ichimoku_bos_volume": 0, "entry_distance_pass": 0,
        "stop_distance_pass": 0, "fib_rr_gate_pass": 0,
    }
    rejects = {
        "no_regime_or_ob": 0, "no_1h_trendline_or_sr": 0,
        "no_prior_ob_touch": 0, "no_15m_trigger": 0,
        "entry_too_far": 0, "invalid_stop": 0, "stop_outside_0.8_3.5pct": 0,
        "wrong_side_or_ordered_targets": 0, "net_tp1_rr_below_1.1_at_1.5x": 0,
        "simulation_rejected": 0, "no_15m_ichimoku": 0,
        "no_15m_volume": 0, "no_15m_bos": 0,
    }

    for symbol, rows in available.items():
        h1 = resample_1h(rows)
        ends = [x["time"] + H1 for x in h1]
        state_cache = {}
        row_times = [int(x["time"]) for x in rows]
        touch_cache = {}

        # i is the just-closed 15m signal candle; i+1 open is the executable entry.
        for i in range(240, len(rows) - 1):
            decision_ms = rows[i]["time"] + IV
            if decision_ms < start_ms:
                continue
            hi = bisect.bisect_right(ends, decision_ms) - 1
            if hi < 80:
                continue
            if hi not in state_cache:
                state_cache[hi] = build_h1_state(h1, hi)
            state = state_cache[hi]
            if state is None:
                rejects["no_regime_or_ob"] += 1
                continue
            counts["closed_1h_regime"] += 1
            counts["valid_1h_ob"] += 1
            if ((use_trendline_filter and not state.get("trendline_1h"))
                    or (selected_stop_mode == "sr" and state["side"] == "LONG" and state.get("support_1h") is None)
                    or (selected_stop_mode == "sr" and state["side"] == "SHORT" and state.get("resistance_1h") is None)):
                rejects["no_1h_trendline_or_sr"] += 1
                continue
            counts["trendline_sr_pass"] += 1

            entry_bar = rows[i + 1]
            entry = float(entry_bar["open"])
            side = state["side"]
            atr15 = atr(rows, 14, i)
            if not atr15:
                rejects["no_15m_trigger"] += 1
                continue

            # confirm_15m_entry requires a prior touch (not the BOS candle),
            # only after the OB became knowable, and uses only closed bars <= i.
            ob_key = (int(state["ob"]["time"]), int(state["ob_available_ms"]))
            if ob_key not in touch_cache:
                touch_cache[ob_key] = None
                first_possible = bisect.bisect_left(row_times, state["ob_available_ms"])
                for j in range(first_possible, i):
                    candle = rows[j]
                    if (float(candle["low"]) <= float(state["ob"]["high"])
                            and float(candle["high"]) >= float(state["ob"]["low"])):
                        touch_cache[ob_key] = int(candle["time"])
                        break

            prior_touch_time = touch_cache[ob_key]
            recent_15m = rows[max(0, i - 79):i + 1]
            signal = None
            if prior_touch_time is not None:
                counts["15m_prior_touch"] += 1
                if not ichimoku_filter_15m(recent_15m, side):
                    rejects["no_15m_ichimoku"] += 1
                else:
                    counts["15m_ichimoku_pass"] += 1
                    if not volume_confirmed(recent_15m, 1.1, 20):
                        rejects["no_15m_volume"] += 1
                    else:
                        counts["15m_volume_pass"] += 1
                        bos_ok, _ = local_bos_15m(recent_15m, side)
                        if not bos_ok:
                            rejects["no_15m_bos"] += 1
                        else:
                            counts["15m_bos_pass"] += 1
                            if not entry_distance_ok(entry, state["ob"], side, atr15, 0.5):
                                rejects["entry_too_far"] += 1
                            else:
                                counts["15m_ichimoku_bos_volume"] += 1
                                signal = confirm_15m_entry(
                                    recent_15m, state["ob"], side, entry, atr15,
                                    volume_multiple=1.1, volume_period=20,
                                    valid_from_ms=state["ob_available_ms"],
                                    prior_touch_time=prior_touch_time,
                                )
            # The current signal candle's touch may only qualify a later BOS candle.
            current = rows[i]
            if (touch_cache[ob_key] is None
                    and int(current["time"]) >= int(state["ob_available_ms"])
                    and float(current["low"]) <= float(state["ob"]["high"])
                    and float(current["high"]) >= float(state["ob"]["low"])):
                touch_cache[ob_key] = int(current["time"])

            if signal is None:
                if prior_touch_time is None:
                    rejects["no_prior_ob_touch"] += 1
                # With a prior touch, the precise failed 15m stage was
                # already counted above; do not double-count it generically.
                continue
            counts["prior_15m_ob_touch"] += 1
            counts["entry_distance_pass"] += 1

            stop, stop_pct = structural_stop_for_mode(
                entry, state["ob"], side, state["atr_1h"],
                support=state["support_1h"], resistance=state["resistance_1h"],
                mode=selected_stop_mode,
            )
            if (side == "LONG" and stop >= entry) or (side == "SHORT" and stop <= entry):
                rejects["invalid_stop"] += 1
                continue
            if not stop_distance_ok(stop_pct, 0.008, 0.035):
                rejects["stop_outside_0.8_3.5pct"] += 1
                continue
            counts["stop_distance_pass"] += 1

            targets_map = fibonacci_targets(
                state["swing_start"], state["swing_end"], side
            )
            targets = [targets_map[1.382], targets_map[1.5], targets_map[1.618]]
            sign = 1 if side == "LONG" else -1
            if (any(sign * (target - entry) <= 0 for target in targets)
                    or any(sign * (targets[k + 1] - targets[k]) <= 0 for k in range(2))):
                rejects["wrong_side_or_ordered_targets"] += 1
                continue

            fee = fee_for_symbol(symbol, fees, fa.TAKER_FEE)
            gate_ok, net_rr_1x = fib_tp1_gate(
                entry, stop, targets_map, side, fee, fa.SLIPPAGE_RESERVE,
                min_net_r=MIN_NET_TP1_R, cost_multiplier=1.0,
            )
            gate_ok_15, net_rr_15x = fib_tp1_gate(
                entry, stop, targets_map, side, fee, fa.SLIPPAGE_RESERVE,
                min_net_r=MIN_NET_TP1_R, cost_multiplier=1.5,
            )
            # Use the stricter 1.5x gate so both cost scenarios share identical entries.
            if not gate_ok_15:
                rejects["net_tp1_rr_below_1.1_at_1.5x"] += 1
                continue
            counts["fib_rr_gate_pass"] += 1

            candidates.append({
                "symbol": symbol, "side": side,
                "trigger_ms": decision_ms, "entry_ms": int(entry_bar["time"]),
                "entry": entry, "atr_15m": atr15,
                "entry_type": "1H_OB_PULLBACK_15M_ICHIMOKU_BOS_VOLUME",
                "structural_stop": stop,
                "fib_tp1": targets[0], "fib_tp2": targets[1], "fib_tp3": targets[2],
                "net_tp1_rr_1x": net_rr_1x, "net_tp1_rr_1_5x": net_rr_15x,
                "ob": dict(state["ob"]), "ob_available_ms": state["ob_available_ms"],
                "atr_1h": state["atr_1h"], "support_1h": state["support_1h"],
                "resistance_1h": state["resistance_1h"],
                "trendline_1h": state["trendline_1h"],
                "swing_start": state["swing_start"], "swing_end": state["swing_end"],
                "impulse_start_ms": state["impulse_start_ms"],
                "impulse_end_ms": state["impulse_end_ms"],
                "bos_level_15m": signal["bos_level"],
                "zone_touch_time": signal["zone_touch_time"],
                "entry_edge_distance_atr": signal["entry_edge_distance_atr"],
            })

    # Same candidate stream for both cost scenarios; only costs are repriced.
    trades_by_cost = {f"{m:.1f}x": [] for m in COST_MULTIPLIERS}
    for candidate in candidates:
        symbol = candidate["symbol"]
        rows = available[symbol]
        fee = fee_for_symbol(symbol, fees, fa.TAKER_FEE)
        funding_diag = funding_diagnostics["per_symbol"].get(symbol, {})
        for multiplier in COST_MULTIPLIERS:
            trade = simulate_custom(
                candidate, rows, fee, stop_atr_mult=1.5,
                tp1_r=1.0, tp2_r=2.0, tp3_r=3.0, tp_count=3,
                tp1_fraction=0.5, exit_policy="be_after_tp1",
                max_hold_hours=48, cost_multiplier=multiplier,
                funding_records=funding.get(symbol, []),
                funding_coverage_complete=funding_diag.get("coverage_complete", False),
                structural_stop_price=candidate["structural_stop"],
                target_prices=[candidate["fib_tp1"], candidate["fib_tp2"], candidate["fib_tp3"]],
                min_stop_pct=0.008,
            )
            if trade is None:
                rejects["simulation_rejected"] += 1
                continue
            trade.update(excursion_metrics(
                rows, candidate["entry"], candidate["structural_stop"],
                candidate["side"], candidate["entry_ms"], trade["close_ms"],
            ))
            trade.update(path_event_metrics(
                rows, candidate["entry"], candidate["structural_stop"], candidate["side"],
                candidate["entry_ms"], trade["close_ms"],
                [candidate["fib_tp1"], candidate["fib_tp2"], candidate["fib_tp3"]],
            ))
            trade.update({
                "initial_stop_price": candidate["structural_stop"],
                "fib_tp1": candidate["fib_tp1"], "fib_tp2": candidate["fib_tp2"],
                "fib_tp3": candidate["fib_tp3"],
                "ob_low_1h": candidate["ob"]["low"], "ob_high_1h": candidate["ob"]["high"],
                "ob_time_1h": candidate["ob"]["time"],
                "ob_available_ms": candidate["ob_available_ms"],
                "support_1h": candidate["support_1h"], "resistance_1h": candidate["resistance_1h"],
                "trendline_1h": candidate["trendline_1h"],
                "fib_swing_start": candidate["swing_start"], "fib_swing_end": candidate["swing_end"],
                "fib_impulse_start_ms": candidate["impulse_start_ms"],
                "fib_impulse_end_ms": candidate["impulse_end_ms"],
                "bos_level_15m": candidate["bos_level_15m"],
                "zone_touch_time": candidate["zone_touch_time"],
                "entry_edge_distance_atr": candidate["entry_edge_distance_atr"],
                "net_tp1_rr_1x": candidate["net_tp1_rr_1x"],
                "net_tp1_rr_1_5x": candidate["net_tp1_rr_1_5x"],
                "entry_model": "A_next_open", "setup_id": f"{symbol}:{candidate['trigger_ms']}",
                "trigger_ms": candidate["trigger_ms"],
                "entry_wait_bars": 0,
            })
            trades_by_cost[f"{multiplier:.1f}x"].append(trade)

    candle_snapshot_results = []
    if snapshot_enabled:
        from candle_memory_snapshot import build_trade_snapshot

        snapshot_dir = os.environ.get("CANDLE_SNAPSHOT_DIR", "reports/candle_snapshots")
        run_id = os.environ.get("GITHUB_RUN_ID", "local")
        backtest_commit = os.environ.get("GITHUB_SHA", "unknown")
        snapshot_commit = os.environ.get("CANDLE_SNAPSHOT_COMMIT", backtest_commit)
        for trade in trades_by_cost["1.0x"]:
            candle_snapshot_results.append(build_trade_snapshot(
                downloaded=downloaded,
                available={},
                symbol=trade["symbol"],
                ob_time_1h_ms=int(trade["ob_time_1h"]),
                trade_end_ms=int(trade["close_ms"]),
                out_dir=snapshot_dir,
                resample_1h_fn=resample_1h,
                run_id=run_id,
                backtest_commit=backtest_commit,
                snapshot_commit=snapshot_commit,
                setup_id=trade.get("setup_id"),
            ))

    split_ms = start_ms + int((end_ms - start_ms) * 0.6)
    all_trades_for_csv = []
    variant_models = ("A_next_open", "B_delay_1bar", "C_OB_limit")
    variant_stats = {m: {"setups": len(candidates), "filled": 0, "unfilled": 0,
                         "cancelled_ob_invalidated": 0, "cancelled_stop_touched": 0, "rejected_stop_distance": 0,
                         "rejected_tp1_rr": 0, "simulated": 0, "wait_bars": []}
                     for m in variant_models}
    variant_trades = {m: {f"{cost:.1f}x": [] for cost in COST_MULTIPLIERS}
                      for m in variant_models}
    for candidate in candidates:
        symbol = candidate["symbol"]
        rows = available[symbol]
        fee = fee_for_symbol(symbol, fees, fa.TAKER_FEE)
        funding_diag = funding_diagnostics["per_symbol"].get(symbol, {})
        for model in ("B_delay_1bar", "C_OB_limit"):
            variant, status, wait_bars = make_entry_variant(candidate, rows, model, wait_bars=4, stop_mode=selected_stop_mode)
            if status != "filled" or variant is None:
                if status == "cancelled_ob_invalidated":
                    variant_stats[model]["cancelled_ob_invalidated"] += 1
                elif status == "cancelled_stop_touched":
                    variant_stats[model]["cancelled_stop_touched"] += 1
                else:
                    variant_stats[model]["unfilled"] += 1
                continue
            variant_stats[model]["filled"] += 1
            variant_stats[model]["wait_bars"].append(wait_bars)
            new_stop, new_stop_pct = structural_stop_for_mode(
                variant["entry"], variant["ob"], variant["side"], variant["atr_1h"],
                support=variant.get("support_1h"), resistance=variant.get("resistance_1h"),
                mode=selected_stop_mode,
            )
            if not stop_distance_ok(new_stop_pct, 0.008, 0.035):
                variant_stats[model]["rejected_stop_distance"] += 1
                continue
            targets_map = {1.382: variant["fib_tp1"], 1.500: variant["fib_tp2"], 1.618: variant["fib_tp3"]}
            _, net_rr_1x = fib_tp1_gate(variant["entry"], new_stop, targets_map, variant["side"],
                                        fee, fa.SLIPPAGE_RESERVE, min_net_r=MIN_NET_TP1_R, cost_multiplier=1.0)
            gate_ok_15, net_rr_15x = fib_tp1_gate(variant["entry"], new_stop, targets_map, variant["side"],
                                                  fee, fa.SLIPPAGE_RESERVE, min_net_r=MIN_NET_TP1_R, cost_multiplier=1.5)
            if not gate_ok_15:
                variant_stats[model]["rejected_tp1_rr"] += 1
                continue
            variant.update({"structural_stop": new_stop, "net_tp1_rr_1x": net_rr_1x,
                            "net_tp1_rr_1_5x": net_rr_15x, "entry_model": model,
                            "setup_id": f"{symbol}:{candidate['trigger_ms']}", "entry_wait_bars": wait_bars})
            sim_rows = rows
            if model == "C_OB_limit" and not variant.get("limit_filled_at_open", False):
                # The fill candle's favorable extreme may have occurred before the limit fill.
                # Preserve adverse extreme for stop-first risk, suppress same-bar favorable credit.
                sim_rows = [dict(bar) for bar in rows]
                fill_idx = bisect.bisect_left([int(bar["time"]) for bar in sim_rows], int(variant["entry_ms"]))
                if fill_idx < len(sim_rows):
                    if variant["side"] == "LONG":
                        sim_rows[fill_idx]["high"] = min(float(sim_rows[fill_idx]["high"]), float(variant["entry"]))
                    else:
                        sim_rows[fill_idx]["low"] = max(float(sim_rows[fill_idx]["low"]), float(variant["entry"]))
            for multiplier in COST_MULTIPLIERS:
                trade = simulate_custom(
                    variant, sim_rows, fee, stop_atr_mult=1.5, tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                    tp_count=3, tp1_fraction=0.5, exit_policy="be_after_tp1", max_hold_hours=48,
                    cost_multiplier=multiplier, funding_records=funding.get(symbol, []),
                    funding_coverage_complete=funding_diag.get("coverage_complete", False),
                    structural_stop_price=new_stop,
                    target_prices=[variant["fib_tp1"], variant["fib_tp2"], variant["fib_tp3"]],
                    min_stop_pct=0.008,
                )
                if trade is None:
                    continue
                trade.update(excursion_metrics(sim_rows, variant["entry"], new_stop, variant["side"],
                                               variant["entry_ms"], trade["close_ms"]))
                trade.update(path_event_metrics(sim_rows, variant["entry"], new_stop, variant["side"],
                                                variant["entry_ms"], trade["close_ms"],
                                                [variant["fib_tp1"], variant["fib_tp2"], variant["fib_tp3"]]))
                trade.update({"entry_model": model, "setup_id": variant["setup_id"],
                              "entry_wait_bars": wait_bars, "limit_price": variant.get("limit_price"),
                              "ob_available_ms": variant["ob_available_ms"],
                              "trigger_ms": candidate["trigger_ms"],
                              "fib_tp1": variant["fib_tp1"], "fib_tp2": variant["fib_tp2"],
                              "fib_tp3": variant["fib_tp3"], "initial_stop_price": new_stop,
                              "net_tp1_rr_1x": net_rr_1x, "net_tp1_rr_1_5x": net_rr_15x})
                variant_trades[model][f"{multiplier:.1f}x"].append(trade)
                if multiplier == 1.0:
                    variant_stats[model]["simulated"] += 1
                all_trades_for_csv.append({**trade, "cost_scenario": f"{multiplier:.1f}x"})

    variant_stats["A_next_open"].update({"filled": len(candidates), "simulated": len(trades_by_cost["1.0x"])})
    for model in variant_models:
        variant_stats[model]["fill_rate_pct"] = round(100.0 * variant_stats[model]["filled"] / max(1, variant_stats[model]["setups"]), 2)
        variant_stats[model]["mean_wait_bars"] = (sum(variant_stats[model]["wait_bars"]) / len(variant_stats[model]["wait_bars"])) if variant_stats[model]["wait_bars"] else None
    entry_model_comparison = {}
    for model in variant_models:
        by_cost = {}
        for cost in COST_MULTIPLIERS:
            label = f"{cost:.1f}x"
            raw = trades_by_cost[label] if model == "A_next_open" else variant_trades[model][label]
            selected = bt.non_overlapping(raw)
            train = [x for x in selected if x["entry_ms"] < split_ms]
            oos = [x for x in selected if x["entry_ms"] >= split_ms]
            capped = bt.portfolio_filter(oos, available, max_positions=fa.MAX_FULL_RISK_POSITIONS)
            by_cost[label] = {"all": summarize_rows(selected), "train": summarize_rows(train),
                              "oos_uncapped": summarize_rows(oos), "oos_corr_capped": summarize_rows(capped),
                              "oos_mae_mfe": bt.excursion_summary(capped),
                              "oos_overlap": overlap_diagnostics(capped)}
        entry_model_comparison[model] = {"execution": variant_stats[model], "by_cost": by_cost}

    # Diagnostic-only exit-policy comparison on the exact same A-entry candidates.
    # This does not alter the frozen Fibonacci production/research baseline.
    exit_policy_comparison = {}
    fixed_r_ladders = {
        "FIXED_R_1_0_1_5_2_0": (1.0, 1.5, 2.0),
        "FIXED_R_1_5_2_0_2_5": (1.5, 2.0, 2.5),
    }
    for policy_name, ladder in fixed_r_ladders.items():
        policy_by_cost = {}
        for multiplier in COST_MULTIPLIERS:
            policy_trades = []
            for candidate in candidates:
                symbol = candidate["symbol"]
                rows = available[symbol]
                fee = fee_for_symbol(symbol, fees, fa.TAKER_FEE)
                funding_diag = funding_diagnostics["per_symbol"].get(symbol, {})
                risk = abs(float(candidate["entry"]) - float(candidate["structural_stop"]))
                direction = 1.0 if candidate["side"] == "LONG" else -1.0
                targets = [float(candidate["entry"]) + direction * risk * r for r in ladder]
                trade = simulate_custom(
                    candidate, rows, fee, stop_atr_mult=1.5, tp1_r=1.0, tp2_r=2.0, tp3_r=3.0,
                    tp_count=3, tp1_fraction=0.5, exit_policy="be_after_tp1",
                    max_hold_hours=48, cost_multiplier=multiplier,
                    funding_records=funding.get(symbol, []),
                    funding_coverage_complete=funding_diag.get("coverage_complete", False),
                    structural_stop_price=candidate["structural_stop"],
                    target_prices=targets, min_stop_pct=0.008,
                )
                if trade is None:
                    continue
                trade.update({
                    "symbol": symbol, "side": candidate["side"],
                    "entry_ms": candidate["entry_ms"], "setup_id": f"{symbol}:{candidate['trigger_ms']}",
                    "entry_model": "A_next_open", "exit_policy": policy_name,
                })
                policy_trades.append(trade)
            selected = bt.non_overlapping(policy_trades)
            train = [x for x in selected if x["entry_ms"] < split_ms]
            oos = [x for x in selected if x["entry_ms"] >= split_ms]
            capped = bt.portfolio_filter(oos, available, max_positions=fa.MAX_FULL_RISK_POSITIONS)
            policy_by_cost[f"{multiplier:.1f}x"] = {
                "all": summarize_rows(selected), "train": summarize_rows(train),
                "oos_uncapped": summarize_rows(oos), "oos_corr_capped": summarize_rows(capped),
                "oos_overlap": overlap_diagnostics(capped),
            }
        exit_policy_comparison[policy_name] = {
            "diagnostic_only": True,
            "targets_in_R": list(ladder),
            "allocation": [0.50, 0.25, 0.25],
            "break_even_after_tp1": True,
            "by_cost": policy_by_cost,
        }

    portfolio_summary = {}
    symbol_summary = {}
    for cost_label, raw_trades in trades_by_cost.items():
        selected = bt.non_overlapping(raw_trades)
        train = [t for t in selected if t["entry_ms"] < split_ms]
        oos = [t for t in selected if t["entry_ms"] >= split_ms]
        capped = bt.portfolio_filter(
            oos, available, max_positions=fa.MAX_FULL_RISK_POSITIONS
        )
        all_trades_for_csv.extend([{**t, "cost_scenario": cost_label} for t in selected])

        portfolio_summary[cost_label] = {
            "all": summarize_rows(selected),
            "train": summarize_rows(train),
            "oos_uncapped": summarize_rows(oos),
            "oos_corr_capped": summarize_rows(capped),
            "corr_threshold": float(fa.CORRELATION_THRESHOLD),
            "max_concurrent_positions": int(fa.MAX_FULL_RISK_POSITIONS),
            "mae_mfe_oos_corr_capped": bt.excursion_summary(capped),
        }
        per_symbol = {}
        for symbol in COHORT:
            rows_uncapped = [t for t in oos if t["symbol"] == symbol]
            rows_capped = [t for t in capped if t["symbol"] == symbol]
            per_symbol[symbol] = {
                "oos_uncapped": summarize_rows(rows_uncapped),
                "oos_corr_capped": summarize_rows(rows_capped),
            }
        symbol_summary[cost_label] = per_symbol

    # A pass requires the same OOS quality after portfolio caps at both cost levels.
    pass_by_symbol = {}
    for symbol in COHORT:
        m1 = symbol_summary["1.0x"][symbol]["oos_corr_capped"]
        m15 = symbol_summary["1.5x"][symbol]["oos_corr_capped"]
        passed = all(
            m["n"] >= 30 and m["expectancy_r"] > 0 and m["profit_factor"] >= 1.2
            for m in (m1, m15)
        )
        pass_by_symbol[symbol] = "PASS" if passed else "FAIL"

    portfolio_gate = all(
        portfolio_summary[f"{cost:.1f}x"]["oos_corr_capped"]["n"] >= 30
        and portfolio_summary[f"{cost:.1f}x"]["oos_corr_capped"]["expectancy_r"] > 0
        and portfolio_summary[f"{cost:.1f}x"]["oos_corr_capped"]["profit_factor"] >= 1.2
        for cost in COST_MULTIPLIERS
    )

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_id": os.environ.get("GITHUB_RUN_ID", "local"),
        "source_commit_sha": os.environ.get("GITHUB_SHA", "unknown"),
        "study_start_ms": int(start_ms),
        "study_end_ms": int(end_ms),
        "exchange": "XT USDT-M public futures",
        "period_days": days,
        "split": {"train_pct": 60, "oos_pct": 40, "split_timestamp_ms": split_ms,
                  "holdout_accessed": False},
        "frozen_cohort": COHORT,
        "universe_selection": {
            "method": "Ex-ante fixed large-cap, established XT USDT-M perpetual cohort; no post-OOS substitutions.",
            "selection_criteria": [
                "Major assets selected for large market capitalization and sustained exchange liquidity, not recent strategy performance.",
                "Active XT USDT-M perpetual contract and symbol support in the existing exchange universe.",
                universe_history_requirement(days),
                "Universe is frozen before this run to avoid survivorship/selection changes within the experiment."
            ],
            "selection_snapshot": "2026-12-08",
        },
        "symbols_downloaded": len(available),
        "symbols_missing_or_insufficient_history": missing,
        "history_coverage": history_coverage,
        "candle_snapshot": {
            "enabled": snapshot_enabled,
            "trade_count": len(candle_snapshot_results),
            "margin_1h_candles": SNAPSHOT_MARGIN_H1,
            "download_preroll_hours": download_preroll_ms // H1,
            "strategy_preroll_hours": STRATEGY_PREROLL_MS // H1,
            "manifests": [item["manifest_file"] for item in candle_snapshot_results],
        },
        "minimum_history_coverage_ratio": minimum_coverage,
        "cost_scenarios": list(COST_MULTIPLIERS),
        "entry_stream_identical_across_cost_scenarios": True,
        "conservative_rr_gate_cost_multiplier": 1.5,
        "minimum_net_tp1_rr": MIN_NET_TP1_R,
        "signal_counts": counts,
        "rejections": rejects,
        "candidate_count_before_execution_simulation": len(candidates),
        "portfolio_summary": portfolio_summary,
        "symbol_summary": symbol_summary,
        "symbol_status_both_costs": pass_by_symbol,
        "portfolio_gate_both_costs": "PASS" if portfolio_gate else "FAIL",
        "fee_schedule": fee_diagnostics,
        "funding_history": funding_diagnostics,
        "funding_coverage_summary": {
            "requested_symbols": len(COHORT),
            "complete_symbols": funding_diagnostics.get("symbols_with_complete_coverage", 0),
            "fallback_symbols": funding_diagnostics.get("symbols_using_reserve_fallback", []),
            "per_symbol": {
                sym: {
                    "coverage_complete": funding_diagnostics.get("per_symbol", {}).get(sym, {}).get("coverage_complete", False),
                    "records_in_requested_window": funding_diagnostics.get("per_symbol", {}).get(sym, {}).get("records_in_requested_window", 0),
                    "coverage_start_ms": funding_diagnostics.get("per_symbol", {}).get(sym, {}).get("coverage_start_ms"),
                    "coverage_end_ms": funding_diagnostics.get("per_symbol", {}).get(sym, {}).get("coverage_end_ms"),
                    "error": funding_diagnostics.get("per_symbol", {}).get(sym, {}).get("error"),
                } for sym in COHORT
            },
        },
        "entry_model_comparison": entry_model_comparison,
        "exit_policy_comparison": exit_policy_comparison,
        "oos_overlap_baseline_1x": overlap_diagnostics(
            bt.portfolio_filter(
                bt.non_overlapping([z for z in trades_by_cost["1.0x"] if z["entry_ms"] >= split_ms]),
                available, max_positions=fa.MAX_FULL_RISK_POSITIONS)
        ),
        "oos_trade_forensics_1x": [
            {k: x.get(k) for k in ("symbol", "side", "entry_ms", "close_ms", "entry", "initial_stop_price",
             "fib_tp1", "fib_tp2", "fib_tp3", "exit_reason", "r_gross", "r_net", "mae_r", "mfe_r",
             "mae_time_ms", "mfe_time_ms", "mae_bars_from_entry", "mfe_bars_from_entry",
             "initial_stop_touch_ms", "tp1_touch_ms", "tp2_touch_ms", "tp3_touch_ms",
             "tp1_vs_stop_order", "ambiguous_same_bar", "funding_source")}
            for x in bt.portfolio_filter(
                bt.non_overlapping([z for z in trades_by_cost["1.0x"] if z["entry_ms"] >= split_ms]),
                available, max_positions=fa.MAX_FULL_RISK_POSITIONS)
        ],
        "entry_model_protocol": {
            "A_next_open": "Next 15m candle open after BOS.",
            "B_delay_1bar": "Open after one additional complete 15m candle; no new signal.",
            "C_OB_limit": "Limit at proximal OB edge (LONG=OB high, SHORT=OB low), wait at most four 15m bars; gap-through fills at open; cancel on a fully closed 1H OB invalidation or timeout.",
            "same_setups": "All models start from identical approved setups; stop-distance and TP1 net RR gates are recalculated at the variant execution price.",
            "fill_assumption": "OHLC touch counts as a fill (optimistic upper-bound fill assumption because queue position is unavailable). Gap-through fills use the open. For intrabar limit fills, favorable movement in the fill candle is not credited; adverse movement is retained and stop-first handling is used.",
            "unfilled": "Unfilled/cancelled limits are counted separately and excluded from trade expectancy.",
        },
        "diagnostic_version": f"v4_largecap_{'trendline_on' if use_trendline_filter else 'trendline_off'}_{selected_stop_mode}_stop",
        "experiment_configuration": {
            "trendline_filter_enabled": use_trendline_filter,
            "stop_mode": selected_stop_mode,
            "baseline_configuration": {"trendline_filter_enabled": True, "stop_mode": "sr"},
        },
        "mae_mfe_definition": "Positive initial-risk R magnitudes; LONG adverse=low/favorable=high; SHORT adverse=high/favorable=low; entry-to-close candles only.",
        "definitions": {
            "1h_regime": "Closed 1H candle above Kumo for LONG or below Kumo for SHORT; confirmed directional cloud exit is allowed only with Span A/B polarity. Chikou and late cross filters omitted.",
            "1h_trendline": trendline_definition(use_trendline_filter),
            "1h_support_resistance_stop": (selected_stop_definition("sr") if selected_stop_mode == "sr" else "Not used: this run uses the OB-only stop ablation."),
            "1h_ob": "Latest opposite candle in the previous 40 closed 1H bars before at least two consecutive directional impulse candles; total impulse bodies >1.8*ATR14; final impulse close breaks a swing confirmed before impulse; full-candle OB zone.",
            "ob_lifecycle": "OB becomes available only after the displacement/BOS 1H candle closes; first touch is tracked; zone expires only after a touch followed by a full 1H close through its distal edge.",
            "fib_anchor": "The OB candle's distal extreme to the extreme of the displacement leg that created the OB; LONG low-to-high, SHORT high-to-low.",
            "fib_targets": "Trend extension ratios 1.382, 1.500, 1.618 from that impulse leg; scale-out 50%, 25%, 25%.",
            "15m_pullback_trigger": "A 15m candle after OB availability must first overlap the 1H OB; a later closed 15m candle must cross the latest already-confirmed local swing, have volume >=1.1x the preceding 20-bar mean, and pass Tenkan/Kijun + close/Kijun momentum.",
            "15m_ichimoku": "LONG Tenkan>Kijun and close>Kijun; SHORT Tenkan<Kijun and close<Kijun. No requirement to exit the 15m cloud.",
            "entry": "Next 15m candle open after BOS close; entry-to-near-OB-edge distance <=0.5*ATR14(15m).",
            "stop": selected_stop_definition(selected_stop_mode) + " Stop distance must be 0.8%-3.5% of entry.",
            "rr_gate": "Net reward to TP1 after round-trip taker fee and slippage >=1.1R at 1.5x costs; this strictest gate creates the same entry set for 1.0x and 1.5x comparisons.",
            "execution": "XT taker fee, two-sided slippage reserve, historical funding when coverage complete; 48h max hold; 50/25/25 exits; move stop to fee-adjusted break-even after TP1; conservative stop-first OHLC ordering.",
            "portfolio": "OOS portfolio cap uses event-driven max positions and directional return-correlation threshold 0.82.",
            "split": "Chronological 60/40 Train/OOS retrospective split only; this is not an untouched holdout.",
        },
        "limitations": [
            "Research only; no live execution or alert logic changed.",
            "OBs are deterministic OHLC proxies, not observed resting institutional orders.",
            "Current XT listing universe may contain survivorship bias; historical delisted symbols are not reconstructed.",
            "Historical spread/depth and queue position are unavailable; slippage is modeled.",
            "The correlation cap is based only on returns available before each entry.",
            "A 360-day retrospective OOS is not a substitute for a future untouched holdout or paper-trading sample.",
        ],
    }

    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)

    fields = sorted({key for trade in all_trades_for_csv for key in trade})
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["cost_scenario"] + fields)
        writer.writeheader()
        for trade in all_trades_for_csv:
            writer.writerow(trade)

    print(json.dumps({
        "report": out, "csv": csv_path, "candidate_count": len(candidates),
        "portfolio_gate_both_costs": report["portfolio_gate_both_costs"],
        "portfolio_summary": portfolio_summary,
        "symbol_status_both_costs": pass_by_symbol,
        "symbols_missing": missing,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=360)
    parser.add_argument("--out", default="reports/htf1h_smc15m_research.json")
    parser.add_argument("--csv", default="reports/htf1h_smc15m_trades.csv")
    args = parser.parse_args()
    run(args.days, args.out, args.csv)
