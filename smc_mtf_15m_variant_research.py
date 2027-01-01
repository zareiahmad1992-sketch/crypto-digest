#!/usr/bin/env python3
"""Historical comparison of five independent 15M SMC trigger variants.

This is a read-only research job: no Telegram calls, no exchange orders, and
no persistent strategy state. Entries are evaluated on the next 15M open with
explicit taker-fee/slippage assumptions; it is not a live/paper trading bot.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
import json
import os
import time
from pathlib import Path

from smc_mtf_4h_1h_15m_indicator import (
    get_json, load_universe, setup, update_mtf_bias, normalize_state,
    ema, entry_is_still_valid,
)

BASE_PATH = "/future/market/v1/public/q/kline"
INTERVAL_MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}
PAGE_LIMIT = 1500
LOOKBACK_DAYS = int(os.getenv("SMC_RESEARCH_LOOKBACK_DAYS", "37"))
EVAL_DAYS = int(os.getenv("SMC_RESEARCH_EVAL_DAYS", "30"))
FEE_PER_SIDE = float(os.getenv("SMC_FEE_PER_SIDE", "0.0005"))
SLIPPAGE_PER_SIDE = float(os.getenv("SMC_SLIPPAGE_PER_SIDE", "0.0002"))
MAX_HOLD_15M = 24
ZONE_LOOKBACK_15M = 4
REPORT = Path("artifacts/smc_mtf_15m_variant_comparison.json")

MODELS = {
    "V1_SAME_BAR_ZONE": "15M BOS + aligned OB/FVG formed on the BOS candle (current production trigger).",
    "V2_RECENT_ZONE_4": "15M BOS + most recent aligned OB/FVG formed within the last 4 closed 15M candles.",
    "V3_RECENT_ZONE_4_PLUS_5M": "V2 plus closed 5M EMA9/EMA20 alignment and a 3-candle micro-break confirmation.",
    "V4_ZONE_RETEST_4": "A matched 15M BOS arms the latest same-side OB/FVG; enter only after a later 1-4 candle retest/rejection and 1H alignment.",
    "V5_ZONE_RETEST_4_PLUS_5M": "V4 plus closed 5M EMA9/EMA20 alignment and 3-candle micro-break confirmation at the retest close.",
}
MAX_RETEST_WAIT_15M = 4
MAX_RETEST_EXTENSION_R = 0.5


def _to_bar(row, interval):
    step = INTERVAL_MS[interval]
    t = int(row["t"])
    if t < 10**11:
        t *= 1000
    bar = {
        "t": t, "o": float(row["o"]), "h": float(row["h"]),
        "l": float(row["l"]), "c": float(row["c"]),
        "v": float(row.get("a") or row.get("v") or 0),
    }
    if bar["l"] <= 0 or bar["h"] < bar["l"]:
        return None
    if not (bar["l"] <= min(bar["o"], bar["c"]) <= max(bar["o"], bar["c"]) <= bar["h"]):
        return None
    return bar if bar["t"] + step <= int(time.time() * 1000) else None


def fetch_history(symbol, interval, start_ms, end_ms):
    """Fetch closed candles backwards by endTime and fail closed on repeated pages."""
    step = INTERVAL_MS[interval]
    end_cursor = end_ms - 1
    out = {}
    pages = 0
    previous_oldest = None
    while end_cursor > start_ms:
        params = {
            "symbol": symbol, "interval": interval,
            "endTime": end_cursor, "limit": PAGE_LIMIT,
        }
        last_error = None
        for attempt in range(4):
            try:
                rows = get_json(BASE_PATH, params)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                time.sleep(min(8, 1.5 ** (attempt + 1)))
        if last_error:
            raise RuntimeError(f"{symbol} {interval} page failed: {last_error}")
        if not isinstance(rows, list):
            raise RuntimeError(f"{symbol} {interval}: invalid kline response")
        pages += 1
        raw_times = []
        for row in rows:
            try:
                bar = _to_bar(row, interval)
            except (KeyError, TypeError, ValueError):
                continue
            if not bar:
                continue
            raw_times.append(bar["t"])
            if start_ms <= bar["t"] < end_ms and bar["t"] <= end_cursor:
                out[bar["t"]] = bar
        if not raw_times:
            # A truly empty page is only acceptable once the requested start is
            # already covered; otherwise the comparison must fail, not go partial.
            if out and min(out) <= start_ms + step:
                break
            raise RuntimeError(f"{symbol} {interval}: empty page before requested start was covered")
        oldest_raw = min(raw_times)
        if previous_oldest is not None and oldest_raw >= previous_oldest:
            raise RuntimeError(
                f"{symbol} {interval}: backward pagination made no progress "
                f"(oldest={oldest_raw}, previous_oldest={previous_oldest}, endTime={end_cursor})"
            )
        if oldest_raw >= end_cursor:
            raise RuntimeError(
                f"{symbol} {interval}: endTime pagination made no progress "
                f"(oldest={oldest_raw}, endTime={end_cursor})"
            )
        if oldest_raw <= start_ms:
            break
        previous_oldest = oldest_raw
        end_cursor = oldest_raw - 1
        time.sleep(0.02)
        if pages > 20:
            raise RuntimeError(f"{symbol} {interval}: unexpected pagination volume")
    return [out[t] for t in sorted(out)], pages


def _zone_for_bar(bars, i):
    """Return aligned OB/FVG zones created by the given closed candle."""
    if i < 2:
        return []
    cur, prev, prev2 = bars[i], bars[i - 1], bars[i - 2]
    zones = []
    bull_ob = prev["c"] > prev["o"] and prev2["c"] < prev2["o"] and prev["c"] > prev2["h"]
    bear_ob = prev["c"] < prev["o"] and prev2["c"] > prev2["o"] and prev["c"] < prev2["l"]
    if bull_ob:
        zones.append({"side": "LONG", "kind": "OB", "low": min(prev2["l"], prev["l"]), "high": prev2["h"], "bar_index": i})
    if bear_ob:
        zones.append({"side": "SHORT", "kind": "OB", "low": prev2["l"], "high": max(prev2["h"], prev["h"]), "bar_index": i})
    if cur["l"] > prev2["h"]:
        zones.append({"side": "LONG", "kind": "FVG", "low": prev2["h"], "high": cur["l"], "bar_index": i})
    elif cur["h"] < prev2["l"]:
        zones.append({"side": "SHORT", "kind": "FVG", "low": cur["h"], "high": prev2["l"], "bar_index": i})
    return zones


def _build_signal(side, zone, bar, atr_value, i):
    if not atr_value or atr_value <= 0:
        return None
    entry = (float(zone["low"]) + float(zone["high"])) / 2
    pad = max(atr_value * 0.1, bar["c"] * 0.0005)
    sl = float(zone["low"]) - pad if side == "LONG" else float(zone["high"]) + pad
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    direction = 1 if side == "LONG" else -1
    return {
        "side": side, "entry": entry, "sl": sl,
        "tp1": entry + direction * risk, "tp2": entry + direction * 2 * risk,
        "risk": risk, "zone_low": float(zone["low"]), "zone_high": float(zone["high"]),
        "zone_kind": zone["kind"], "zone_bar_index": zone["bar_index"],
        "bar_ms": bar["t"], "bar_close_ms": bar["t"] + INTERVAL_MS["15m"],
        "close": bar["c"],
    }


def _precompute_15m(bars):
    """Causal, one-pass 15M BOS/zone/ATR features; no future candles used."""
    latest_ph = latest_pl = None
    tr_seed = []
    atr_value = None
    features = []
    zones = []
    for i, bar in enumerate(bars):
        if i >= 2:
            left, center, right = bars[i - 2], bars[i - 1], bars[i]
            if center["h"] == max(left["h"], center["h"], right["h"]):
                latest_ph = center["h"]
            if center["l"] == min(left["l"], center["l"], right["l"]):
                latest_pl = center["l"]

        prev_close = bars[i - 1]["c"] if i else bar["c"]
        tr = max(bar["h"] - bar["l"], abs(bar["h"] - prev_close), abs(bar["l"] - prev_close))
        if len(tr_seed) < 14:
            tr_seed.append(tr)
        elif atr_value is None:
            atr_value = (sum(tr_seed) + tr) / 14
        else:
            atr_value = (atr_value * 13 + tr) / 14

        side = None
        if i and latest_ph is not None and bars[i - 1]["c"] <= latest_ph < bar["c"]:
            side = "LONG"
        elif i and latest_pl is not None and bars[i - 1]["c"] >= latest_pl > bar["c"]:
            side = "SHORT"
        features.append({"bos_side": side, "atr": atr_value})
        zones.append(_zone_for_bar(bars, i))
    return features, zones


def choose_recent_zone(zones, index, side, close_price, lookback=ZONE_LOOKBACK_15M):
    """Newest same-side zone no older than lookback, unless price invalidated it."""
    for j in range(index, max(-1, index - lookback), -1):
        for zone in zones[j]:
            if zone["side"] != side:
                continue
            if side == "LONG" and close_price <= zone["low"]:
                continue
            if side == "SHORT" and close_price >= zone["high"]:
                continue
            return zone
    return None


def retest_entry_gap_ok(side, entry_price, stop_price, zone, max_extension_r=MAX_RETEST_EXTENSION_R):
    """Reject a next-open fill only when it has already chased too far beyond the zone."""
    edge = float(zone["high"] if side == "LONG" else zone["low"])
    stop = float(stop_price)
    zone_risk = abs(edge - stop)
    if zone_risk <= 0:
        return False
    entry = float(entry_price)
    extension = max(0.0, entry - edge) if side == "LONG" else max(0.0, edge - entry)
    return extension <= max_extension_r * zone_risk


def retest_age_valid(bos_index, current_index, max_wait=MAX_RETEST_WAIT_15M):
    """A retest must occur on a later closed bar and within the configured window."""
    age = current_index - bos_index
    return 1 <= age <= max_wait


def is_retest_rejection(bar, zone, side):
    """Require a later candle to revisit the zone and close back through its near edge."""
    if side == "LONG":
        touched = bar["l"] <= zone["high"] and bar["h"] >= zone["low"]
        return touched and bar["c"] > zone["high"] and bar["c"] > bar["o"] and bar["c"] > zone["low"]
    if side == "SHORT":
        touched = bar["h"] >= zone["low"] and bar["l"] <= zone["high"]
        return touched and bar["c"] < zone["low"] and bar["c"] < bar["o"] and bar["c"] < zone["high"]
    return False


def five_minute_confirm(bars5, close_ms, side, ema9_values=None, ema20_values=None, close_times=None):
    """At the 15M close, use only 5M candles whose close time is <= close_ms."""
    if not bars5:
        return False
    close_times = close_times or [b["t"] + INTERVAL_MS["5m"] for b in bars5]
    k = bisect_right(close_times, close_ms) - 1
    if k < 3:
        return False
    closes = [b["c"] for b in bars5]
    ema9_values = ema9_values if ema9_values is not None else ema(closes, 9)
    ema20_values = ema20_values if ema20_values is not None else ema(closes, 20)
    if ema9_values[k] is None or ema20_values[k] is None:
        return False
    latest = bars5[k]["c"]
    prior = bars5[k - 3:k]
    if side == "LONG":
        return latest > ema9_values[k] > ema20_values[k] and latest > max(x["h"] for x in prior)
    return latest < ema9_values[k] < ema20_values[k] and latest < min(x["l"] for x in prior)


def _stats(rows):
    closed = [x for x in rows if x.get("net_r") is not None]
    values = [float(x["net_r"]) for x in sorted(closed, key=lambda x: x["entry_ms"])]
    wins = sum(x > 0 for x in values)
    gross_win = sum(x for x in values if x > 0)
    gross_loss = abs(sum(x for x in values if x < 0))
    equity = peak = max_dd = 0.0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    return {
        "trades": len(values), "wins": wins, "losses": sum(x < 0 for x in values),
        "breakeven_or_zero": sum(x == 0 for x in values),
        "win_rate_pct": round(100 * wins / len(values), 2) if values else None,
        "net_r": round(sum(values), 5),
        "avg_r": round(sum(values) / len(values), 5) if values else None,
        "profit_factor": round(gross_win / gross_loss, 4) if gross_loss else ("infinite" if gross_win else None),
        "max_drawdown_r": round(max_dd, 5),
    }


def entry_gate_reason(sig, max_chase_r=0.5):
    """Explain exactly why a structurally matched setup is rejected."""
    if not sig:
        return "no_zone"
    entry, close, risk, stop, tp1 = (
        float(sig["entry"]), float(sig["close"]), float(sig["risk"]),
        float(sig["sl"]), float(sig["tp1"]),
    )
    if risk <= 0:
        return "non_positive_risk"
    if sig["side"] == "LONG":
        if close <= stop:
            return "stop_already_broken"
        if close >= tp1:
            return "tp1_already_reached"
        if close > entry + max_chase_r * risk:
            return "chase_over_0_5R"
        return None
    if sig["side"] == "SHORT":
        if close >= stop:
            return "stop_already_broken"
        if close <= tp1:
            return "tp1_already_reached"
        if close < entry - max_chase_r * risk:
            return "chase_over_0_5R"
        return None
    return "invalid_side"


def _close_price(raw_price, side, slippage):
    # Adverse exit slippage: sell lower for LONG, buy higher for SHORT.
    return raw_price * (1 - slippage if side == "LONG" else 1 + slippage)


def evaluate_candidates(symbol, bars15, candidates, eval_start_ms, eval_end_ms):
    """Next-open execution, 50% TP1, move remaining stop to BE, 50% TP2."""
    trades = []
    counters = {
        "candidate_signals": len(candidates), "filled": 0, "invalid_next_open": 0,
        "retest_chase_rejected": 0, "skipped_overlap": 0, "unresolved": 0,
    }
    busy_until = -1
    for item in candidates:
        i, sig, bias_origin = item["index"], item["signal"], item["bias_origin_ms"]
        if sig["bar_close_ms"] < eval_start_ms or sig["bar_close_ms"] > eval_end_ms:
            continue
        entry_i = i + 1
        if entry_i >= len(bars15):
            counters["unresolved"] += 1
            continue
        if entry_i <= busy_until:
            counters["skipped_overlap"] += 1
            continue
        next_bar = bars15[entry_i]
        direction = 1 if sig["side"] == "LONG" else -1
        # Market fill at the next candle open with adverse entry slippage.
        entry = next_bar["o"] * (1 + SLIPPAGE_PER_SIDE if direction == 1 else 1 - SLIPPAGE_PER_SIDE)
        stop = float(sig["sl"])
        if (direction == 1 and entry <= stop) or (direction == -1 and entry >= stop):
            counters["invalid_next_open"] += 1
            continue
        risk = abs(entry - stop)
        if risk <= 0:
            counters["invalid_next_open"] += 1
            continue
        if item.get("entry_mode") == "zone_retest":
            zone = {"low": sig["zone_low"], "high": sig["zone_high"]}
            if not retest_entry_gap_ok(sig["side"], entry, stop, zone):
                counters["retest_chase_rejected"] += 1
                continue
        tp1 = entry + direction * risk
        tp2 = entry + direction * 2 * risk
        units_left = 1.0
        tp1_done = False
        gross_r = 0.0
        exit_notional = 0.0
        status = None
        exit_ms = None

        def close_units(raw_exit, units):
            nonlocal gross_r, exit_notional, units_left
            actual_exit = _close_price(raw_exit, sig["side"], SLIPPAGE_PER_SIDE)
            gross_r += units * direction * (actual_exit - entry) / risk
            exit_notional += units * actual_exit
            units_left -= units

        last_i = min(len(bars15) - 1, entry_i + MAX_HOLD_15M)
        for j in range(entry_i, last_i + 1):
            bar = bars15[j]
            stop_hit = bar["l"] <= stop if direction == 1 else bar["h"] >= stop
            tp1_hit = bar["h"] >= tp1 if direction == 1 else bar["l"] <= tp1
            tp2_hit = bar["h"] >= tp2 if direction == 1 else bar["l"] <= tp2

            # Conservative ordering: if stop and target overlap within a candle, stop wins.
            if stop_hit:
                close_units(stop, units_left)
                status = "BE_AFTER_TP1" if tp1_done else "STOP"
                exit_ms = bar["t"] + INTERVAL_MS["15m"]
                break
            if tp2_hit:
                if not tp1_done:
                    close_units(tp1, 0.5)
                    tp1_done = True
                close_units(tp2, units_left)
                status = "TP2"
                exit_ms = bar["t"] + INTERVAL_MS["15m"]
                break
            if tp1_hit and not tp1_done:
                close_units(tp1, 0.5)
                tp1_done = True
                stop = entry
            if j == last_i:
                # Time exit at the last fully observed candle close.
                close_units(bar["c"], units_left)
                status = "TIME_EXIT_AFTER_TP1" if tp1_done else "TIME_EXIT"
                exit_ms = bar["t"] + INTERVAL_MS["15m"]

        if status is None:
            counters["unresolved"] += 1
            continue
        fee_r = FEE_PER_SIDE * (entry + exit_notional) / risk
        net_r = gross_r - fee_r
        trades.append({
            "symbol": symbol, "side": sig["side"], "signal_ms": sig["bar_close_ms"],
            "entry_ms": next_bar["t"], "exit_ms": exit_ms, "bias_origin_ms": bias_origin,
            "entry_price": entry, "sl": sig["sl"], "result": status,
            "gross_r": round(gross_r, 6), "fees_r": round(fee_r, 6), "net_r": round(net_r, 6),
        })
        counters["filled"] += 1
        busy_until = j

    return trades, counters


def research_symbol(symbol, bars4, bars1, bars15, bars5, eval_start_ms, eval_end_ms):
    features15, zones15 = _precompute_15m(bars15)
    close4 = [b["t"] + INTERVAL_MS["4h"] for b in bars4]
    close1 = [b["t"] + INTERVAL_MS["1h"] for b in bars1]
    close5 = [b["t"] + INTERVAL_MS["5m"] for b in bars5]
    ema1 = ema([b["c"] for b in bars1], 20)
    ema5_9 = ema([b["c"] for b in bars5], 9)
    ema5_20 = ema([b["c"] for b in bars5], 20)

    state = normalize_state({})
    last_i4 = -1
    bias = None
    used_bias = {name: None for name in MODELS}
    candidates = {name: [] for name in MODELS}
    pending_retest = []
    armed_biases = set()
    funnel = {
        "15m_closed_bars": len(bars15), "active_4h_checks": 0,
        "1h_aligned_checks": 0, "15m_bos": 0, "direction_match_checks": 0,
        "ob_zones_created": sum(1 for row in zones15 for z in row if z["kind"] == "OB"),
        "fvg_zones_created": sum(1 for row in zones15 for z in row if z["kind"] == "FVG"),
        "v1_same_bar_zone_matches_before_entry_gate": 0,
        "v2_recent_zone_matches_before_entry_gate": 0,
        "v1_rejected_by_entry_gate": 0,
        "v2_rejected_by_entry_gate": 0,
        "v1_current_zone": 0, "v2_recent_zone": 0, "v3_5m_confirmed": 0,
        "entry_reject_reasons_v1": {},
        "entry_reject_reasons_v2": {},
        "retest_setups_armed": 0, "retest_zone_touches": 0,
        "retest_confirmations_v4": 0, "retest_confirmations_v5": 0,
        "retest_expired": 0, "retest_invalidated": 0,
    }

    for i, bar15 in enumerate(bars15):
        close_ms = bar15["t"] + INTERVAL_MS["15m"]
        i4 = bisect_right(close4, close_ms) - 1
        if i4 >= 39 and i4 != last_i4:
            closed4 = bars4[:i4 + 1]
            s4 = setup(closed4)
            bias = update_mtf_bias(state, symbol, s4, closed4)
            last_i4 = i4
        elif i4 >= 39 and bias is not None:
            bias = update_mtf_bias(state, symbol, None, bars4[:i4 + 1])

        i1 = bisect_right(close1, close_ms) - 1
        aligned = False
        if bias:
            funnel["active_4h_checks"] += 1
            if i1 >= 29 and ema1[i1] is not None:
                aligned = (
                    bars1[i1]["c"] > ema1[i1] if bias["side"] == "LONG"
                    else bars1[i1]["c"] < ema1[i1]
                )
                if aligned:
                    funnel["1h_aligned_checks"] += 1

        # First process setups armed on earlier candles. Never allow same-bar fills.
        retained = []
        for pending in pending_retest:
            age = i - pending["bos_index"]
            pending_bias_id = pending["bias_id"]
            current_bias_id = f'{bias["side"]}:{bias["origin_bar_ms"]}' if bias else None
            if current_bias_id != pending_bias_id:
                funnel["retest_invalidated"] += 1
                continue
            if age <= 0:
                retained.append(pending)
                continue
            if not retest_age_valid(pending["bos_index"], i):
                funnel["retest_expired"] += 1
                continue
            touched = bar15["l"] <= pending["zone"]["high"] and bar15["h"] >= pending["zone"]["low"]
            if touched:
                funnel["retest_zone_touches"] += 1
                if not is_retest_rejection(bar15, pending["zone"], pending["side"]):
                    # A decisive close through the far side invalidates this zone.
                    broken = (
                        bar15["c"] < pending["zone"]["low"] if pending["side"] == "LONG"
                        else bar15["c"] > pending["zone"]["high"]
                    )
                    if broken:
                        funnel["retest_invalidated"] += 1
                        continue
                    retained.append(pending)
                    continue
                if not aligned or not bias or bias["side"] != pending["side"]:
                    # The rejection candle has passed without the required 1H context.
                    funnel["retest_invalidated"] += 1
                    continue
                atr_value = features15[i]["atr"]
                signal = _build_signal(pending["side"], pending["zone"], bar15, atr_value, i)
                if not signal:
                    funnel["retest_invalidated"] += 1
                    continue
                signal["entry"] = bar15["c"]
                signal["entry_mode"] = "zone_retest"
                name = "V4_ZONE_RETEST_4"
                if used_bias[name] != pending_bias_id and close_ms >= eval_start_ms:
                    candidates[name].append({
                        "index": i, "signal": signal,
                        "bias_origin_ms": pending["bias_origin_ms"],
                        "entry_mode": "zone_retest",
                    })
                    used_bias[name] = pending_bias_id
                    funnel["retest_confirmations_v4"] += 1
                if five_minute_confirm(bars5, close_ms, pending["side"], ema5_9, ema5_20, close5):
                    name = "V5_ZONE_RETEST_4_PLUS_5M"
                    if used_bias[name] != pending_bias_id and close_ms >= eval_start_ms:
                        candidates[name].append({
                            "index": i, "signal": signal,
                            "bias_origin_ms": pending["bias_origin_ms"],
                            "entry_mode": "zone_retest",
                        })
                        used_bias[name] = pending_bias_id
                        funnel["retest_confirmations_v5"] += 1
                # Only one attempt from this armed 4H bias.
                continue
            retained.append(pending)
        pending_retest = retained

        if not bias or not aligned:
            continue

        side = features15[i]["bos_side"]
        if not side:
            continue
        funnel["15m_bos"] += 1
        if side != bias["side"]:
            continue
        funnel["direction_match_checks"] += 1
        atr_value = features15[i]["atr"]
        if not atr_value:
            continue

        current_zone = next((z for z in zones15[i] if z["side"] == side), None)
        recent_zone = choose_recent_zone(zones15, i, side, bar15["c"], ZONE_LOOKBACK_15M)
        v1 = _build_signal(side, current_zone, bar15, atr_value, i) if current_zone else None
        v2 = _build_signal(side, recent_zone, bar15, atr_value, i) if recent_zone else None
        reason1 = entry_gate_reason(v1)
        reason2 = entry_gate_reason(v2)

        if v1:
            funnel["v1_same_bar_zone_matches_before_entry_gate"] += 1
            if reason1 is None:
                funnel["v1_current_zone"] += 1
            else:
                funnel["v1_rejected_by_entry_gate"] += 1
                reasons = funnel["entry_reject_reasons_v1"]
                reasons[reason1] = reasons.get(reason1, 0) + 1

        if v2:
            funnel["v2_recent_zone_matches_before_entry_gate"] += 1
            if reason2 is None:
                funnel["v2_recent_zone"] += 1
            else:
                funnel["v2_rejected_by_entry_gate"] += 1
                reasons = funnel["entry_reject_reasons_v2"]
                reasons[reason2] = reasons.get(reason2, 0) + 1

        bias_id = f'{bias["side"]}:{bias["origin_bar_ms"]}'
        if v1 and reason1 is None:
            name = "V1_SAME_BAR_ZONE"
            if used_bias[name] != bias_id and close_ms >= eval_start_ms:
                candidates[name].append({"index": i, "signal": v1, "bias_origin_ms": bias["origin_bar_ms"]})
                used_bias[name] = bias_id

        if v2 and reason2 is None:
            name = "V2_RECENT_ZONE_4"
            if used_bias[name] != bias_id and close_ms >= eval_start_ms:
                candidates[name].append({"index": i, "signal": v2, "bias_origin_ms": bias["origin_bar_ms"]})
                used_bias[name] = bias_id
            if five_minute_confirm(bars5, close_ms, side, ema5_9, ema5_20, close5):
                name = "V3_RECENT_ZONE_4_PLUS_5M"
                if used_bias[name] != bias_id and close_ms >= eval_start_ms:
                    candidates[name].append({"index": i, "signal": v2, "bias_origin_ms": bias["origin_bar_ms"]})
                    used_bias[name] = bias_id

        # Arm a causal retest only once for this 4H structure. The zone comes
        # from the BOS candle or the previous four closed 15M bars; later candles
        # must revisit it, reject through its near edge and close before entry.
        if bias_id not in armed_biases and recent_zone:
            pending_retest.append({
                "bos_index": i, "side": side, "zone": dict(recent_zone),
                "bias_id": bias_id, "bias_origin_ms": bias["origin_bar_ms"],
            })
            armed_biases.add(bias_id)
            funnel["retest_setups_armed"] += 1


    model_results = {}
    model_counts = {}
    for model in MODELS:
        trades, counts = evaluate_candidates(symbol, bars15, candidates[model], eval_start_ms, eval_end_ms)
        model_results[model] = trades
        model_counts[model] = counts
    return {
        "symbol": symbol, "bars": {"4h": len(bars4), "1h": len(bars1), "15m": len(bars15), "5m": len(bars5)},
        "funnel": funnel, "candidate_counts": {k: len(v) for k, v in candidates.items()},
        "execution_counts": model_counts, "trades": model_results,
    }


def main():
    now_ms = int(time.time() * 1000)
    eval_start_ms = now_ms - EVAL_DAYS * 86_400_000
    # Six extra days warm the 4H/1H context without counting those bars in results.
    fetch_start_ms = now_ms - LOOKBACK_DAYS * 86_400_000
    eval_end_ms = now_ms - MAX_HOLD_15M * INTERVAL_MS["15m"]

    universe = load_universe()
    symbols = [x["symbol"] for x in universe.get("symbols", [])]
    if len(symbols) != 50:
        raise RuntimeError(f"Expected the production 50-symbol universe, received {len(symbols)}")

    per_symbol = []
    all_trades = {name: [] for name in MODELS}
    fetch_errors = []
    for number, symbol in enumerate(symbols, 1):
        try:
            bars = {}
            pages = {}
            for interval in ("4h", "1h", "15m", "5m"):
                bars[interval], pages[interval] = fetch_history(symbol, interval, fetch_start_ms, now_ms)
            minimums = {"4h": 40, "1h": 30, "15m": 100, "5m": 250}
            insufficient = {k: len(v) for k, v in bars.items() if len(v) < minimums[k]}
            if insufficient:
                raise RuntimeError(f"Insufficient history: {insufficient}")
            row = research_symbol(
                symbol, bars["4h"], bars["1h"], bars["15m"], bars["5m"],
                eval_start_ms, eval_end_ms,
            )
            row["fetch_pages"] = pages
            per_symbol.append(row)
            for model in MODELS:
                all_trades[model].extend(row["trades"][model])
            print(
                f"[{number}/50] {symbol}: bars15={len(bars['15m'])} "
                f"v1={row['candidate_counts']['V1_SAME_BAR_ZONE']} "
                f"v2={row['candidate_counts']['V2_RECENT_ZONE_4']} "
                f"v3={row['candidate_counts']['V3_RECENT_ZONE_4_PLUS_5M']} "
                f"v4={row['candidate_counts']['V4_ZONE_RETEST_4']} "
                f"v5={row['candidate_counts']['V5_ZONE_RETEST_4_PLUS_5M']}"
            )
        except Exception as exc:
            fetch_errors.append({"symbol": symbol, "error": f"{type(exc).__name__}: {str(exc)[:220]}"})
            print(f"[{number}/50] {symbol}: ERROR {type(exc).__name__}: {str(exc)[:180]}")

    if len(per_symbol) != 50:
        raise RuntimeError(f"Research coverage incomplete: {len(per_symbol)}/50 symbols; refusing to publish a misleading comparison. Errors: {fetch_errors[:5]}")

    oos_start_ms = eval_start_ms + int(EVAL_DAYS * 86_400_000 * 0.70)
    comparison = {}
    per_symbol_summary = {}
    for model in MODELS:
        trades = sorted(all_trades[model], key=lambda x: x["entry_ms"])
        comparison[model] = {
            "description": MODELS[model],
            "full_30d": _stats(trades),
            "in_sample_first_70pct": _stats([x for x in trades if x["signal_ms"] < oos_start_ms]),
            "out_of_sample_last_30pct": _stats([x for x in trades if x["signal_ms"] >= oos_start_ms]),
            "entry_cost_model": {
                "taker_fee_per_side_pct": round(FEE_PER_SIDE * 100, 4),
                "slippage_per_side_pct": round(SLIPPAGE_PER_SIDE * 100, 4),
                "execution": "next 15M candle open with adverse entry/exit slippage; retest variants reject fills more than 0.5R beyond the zone's near edge",
                "management": "50% at TP1, stop to breakeven on remaining 50%, 50% at TP2; stop wins same-candle ambiguity",
                "max_hold_15m_bars": MAX_HOLD_15M,
            },
        }
        per_symbol_summary[model] = {
            row["symbol"]: _stats(row["trades"][model]) for row in per_symbol
        }

    report = {
        "report_type": "historical_15m_trigger_variant_comparison",
        "not_live_not_paper": True,
        "no_telegram_or_exchange_orders": True,
        "generated_at_ms": now_ms,
        "universe_version": universe.get("version"),
        "symbols_requested": 50,
        "symbols_researched": len(per_symbol),
        "evaluation_window": {
            "days": EVAL_DAYS, "start_ms": eval_start_ms, "end_ms": eval_end_ms,
            "warmup_days": max(0, LOOKBACK_DAYS - EVAL_DAYS),
            "oos_start_ms": oos_start_ms, "split": "chronological first 70% IS / last 30% OOS; no tuning on OOS",
        },
        "common_context": "Same 4H bias lifecycle, 1H EMA20 alignment, closed candles, one entry per 4H bias, same 50-symbol universe. V1-V3 retain the 0.5R late-breakout filter. V4-V5 use a later retest/rejection with next-open execution capped at 0.5R beyond the near zone edge.",
        "models": MODELS,
        "aggregate_comparison": comparison,
        "per_symbol": per_symbol_summary,
        "diagnostics": {
            "symbols_succeeded": len(per_symbol), "symbols_failed": len(fetch_errors),
            "fetch_errors": fetch_errors,
            "funnel_totals": {
                key: sum(row["funnel"].get(key, 0) for row in per_symbol)
                for key in (
                    "active_4h_checks", "1h_aligned_checks", "15m_bos", "direction_match_checks",
                    "ob_zones_created", "fvg_zones_created",
                    "v1_same_bar_zone_matches_before_entry_gate", "v2_recent_zone_matches_before_entry_gate",
                    "v1_rejected_by_entry_gate", "v2_rejected_by_entry_gate",
                    "v1_current_zone", "v2_recent_zone", "v3_5m_confirmed",
                    "retest_setups_armed", "retest_zone_touches",
                    "retest_confirmations_v4", "retest_confirmations_v5",
                    "retest_expired", "retest_invalidated",
                )
            },
            "candidate_totals": {
                model: sum(row["candidate_counts"][model] for row in per_symbol)
                for model in MODELS
            },
            "execution_totals": {
                model: {
                    key: sum(row["execution_counts"][model].get(key, 0) for row in per_symbol)
                    for key in ("candidate_signals", "filled", "invalid_next_open", "retest_chase_rejected", "skipped_overlap", "unresolved")
                }
                for model in MODELS
            },
        },
        "per_symbol_diagnostics": [
            {"symbol": row["symbol"], "bars": row["bars"], "funnel": row["funnel"],
             "candidate_counts": row["candidate_counts"], "execution_counts": row["execution_counts"],
             "fetch_pages": row.get("fetch_pages", {})}
            for row in per_symbol
        ],
        "trades": {model: all_trades[model] for model in MODELS},
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2))
    print("SMC 15M variant matrix: "
          f"symbols={len(per_symbol)}/50 "
          + " | ".join(f"{m}: trades={comparison[m]['full_30d']['trades']} "
                       f"netR={comparison[m]['full_30d']['net_r']} "
                       f"OOS={comparison[m]['out_of_sample_last_30pct']['net_r']}"
                       for m in MODELS))
    print(f"REPORT={REPORT}")


if __name__ == "__main__":
    main()
