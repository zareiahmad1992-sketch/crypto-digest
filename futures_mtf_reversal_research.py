#!/usr/bin/env python3
"""Walk-forward 1H support/resistance rejection strategy; research only.

At each completed 4H snapshot, freeze causal 1H zones and 4H/1H regime.
A 15m candle must enter an active zone and close back outside it. Compare:
(1) entry at the next 15m open after rejection, and
(2) wait for the next completed 15m candle to break the rejection candle's
    high/low, then enter at the following open.
All entries are simulated with XT fees/slippage/funding assumptions. No orders.
"""
import json
import os
from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import support_resistance_backtest as market_data
from futures_mtf_pnl_validation import (
    _aggregate, _simulate_trade, fetch_funding_history,
)
from futures_mtf_research import futures_regime_1h, futures_regime_4h
from support_resistance import detect_support_resistance

DAYS = int(os.getenv("REVERSAL_BACKTEST_DAYS", "90"))
HORIZON = int(os.getenv("REVERSAL_HORIZON_15M", "4"))
NEAR_ZONE_ATR = float(os.getenv("REVERSAL_NEAR_ZONE_ATR", "1.0"))
CONFIRM_BUFFER_ATR = float(os.getenv("REVERSAL_CONFIRM_BUFFER_ATR", "0.02"))
FEE_BPS = float(os.getenv("REVERSAL_FEE_BPS", "2"))
SLIPPAGE_BPS = float(os.getenv("REVERSAL_SLIPPAGE_BPS", "1"))
OUT_JSON = "futures_mtf_reversal_research.json"
OUT_MD = "futures_mtf_reversal_research.md"
INTERVAL_MS = 900_000
SNAPSHOT_MS = 14_400_000


def _nearest_active_zone(levels, role, price, atr_value, max_distance_atr=NEAR_ZONE_ATR):
    candidates = []
    for level in levels:
        if level.get("role") != role or level.get("status") == "BROKEN":
            continue
        low, high = float(level["low"]), float(level["high"])
        distance = max(low - price, price - high, 0.0)
        if distance <= atr_value * max_distance_atr:
            candidates.append((distance, level))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def _zone_quality_band(score):
    """Pre-registered score bands; descriptive only, never tuned on OOS."""
    score = float(score)
    return "WEAK_LT_40" if score < 40 else "MID_40_60" if score < 60 else "STRONG_GE_60"


def _touch_quality_band(touches):
    touches = int(touches)
    return "ONE" if touches <= 1 else "TWO" if touches == 2 else "THREE_PLUS"


def _distance_quality_band(distance_atr):
    distance_atr = float(distance_atr)
    return "NEAR_LE_025_ATR" if distance_atr <= 0.25 else (
        "MID_025_050_ATR" if distance_atr <= 0.5 else "FAR_050_100_ATR"
    )


def _market_regime(regime_4h, adx):
    """Fixed ADX/structure classifier on completed 4H bars."""
    if adx is None:
        return "UNKNOWN"
    adx = float(adx)
    if adx < 20:
        return "RANGING"
    if adx >= 25 and regime_4h == "BULLISH":
        return "TRENDING_BULLISH"
    if adx >= 25 and regime_4h == "BEARISH":
        return "TRENDING_BEARISH"
    return "TRANSITION"


def _volatility_bucket(value, low_cut, high_cut):
    """Apply development-only ATR% cutoffs to later observations."""
    value, low_cut, high_cut = map(float, (value, low_cut, high_cut))
    if value <= low_cut:
        return "LOW"
    if value <= high_cut:
        return "MEDIUM"
    return "HIGH"


def _quantile(values, probability):
    values = sorted(float(value) for value in values)
    if not values:
        return None
    position = (len(values) - 1) * float(probability)
    lower, upper = int(position), min(int(position) + 1, len(values) - 1)
    weight = position - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def _adx_atr_pct_series(candles, period=14):
    """Wilder ADX and ATR/close percent, computed only from completed bars."""
    n = len(candles)
    atr_pct, adx = [None] * n, [None] * n
    if n <= period:
        return atr_pct, adx
    tr, plus_dm, minus_dm = [0.0] * n, [0.0] * n, [0.0] * n
    for i in range(1, n):
        high, low = float(candles[i]["high"]), float(candles[i]["low"])
        prev_high, prev_low = float(candles[i-1]["high"]), float(candles[i-1]["low"])
        prev_close = float(candles[i-1]["close"])
        tr[i] = max(high-low, abs(high-prev_close), abs(low-prev_close))
        up, down = high-prev_high, prev_low-low
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
    smooth_tr = sum(tr[1:period+1])
    smooth_plus = sum(plus_dm[1:period+1])
    smooth_minus = sum(minus_dm[1:period+1])
    dx_values, current_adx = [], None
    for i in range(period, n):
        if i > period:
            smooth_tr = smooth_tr - smooth_tr / period + tr[i]
            smooth_plus = smooth_plus - smooth_plus / period + plus_dm[i]
            smooth_minus = smooth_minus - smooth_minus / period + minus_dm[i]
        close = float(candles[i]["close"])
        if smooth_tr <= 0 or close <= 0:
            continue
        atr_pct[i] = 100.0 * (smooth_tr / period) / close
        plus_di = 100.0 * smooth_plus / smooth_tr
        minus_di = 100.0 * smooth_minus / smooth_tr
        denom = plus_di + minus_di
        dx = 100.0 * abs(plus_di-minus_di) / denom if denom else 0.0
        dx_values.append(dx)
        if len(dx_values) == period:
            current_adx = sum(dx_values) / period
        elif current_adx is not None:
            current_adx = (current_adx * (period - 1) + dx) / period
        if current_adx is not None:
            adx[i] = current_adx
    return atr_pct, adx


def _is_zone_rejection(candle, zone, side):
    """Closed 15m wick into the frozen zone and close beyond its far edge."""
    low, high = float(zone["low"]), float(zone["high"])
    candle_low, candle_high = float(candle["low"]), float(candle["high"])
    close = float(candle["close"])
    if side == "LONG":
        return candle_low <= high and candle_high >= low and close > high
    if side == "SHORT":
        return candle_high >= low and candle_low <= high and close < low
    raise ValueError("side must be LONG or SHORT")


def _rejection_sides(candle, zones):
    """Return eligible sides; simultaneous long/short touches are ambiguous."""
    return [side for side, zone in zones.items()
            if zone is not None and _is_zone_rejection(candle, zone, side)]

def _candle_shape(candle, side, atr, prefix):
    """Causal candle geometry, normalized by ATR; directional fields are symmetric."""
    high, low = float(candle["high"]), float(candle["low"])
    open_, close = float(candle["open"]), float(candle["close"])
    width = max(high - low, 1e-12)
    close_location = (close - low) / width
    lower_wick = max(0.0, min(open_, close) - low)
    upper_wick = max(0.0, high - max(open_, close))
    direction = 1.0 if side == "LONG" else -1.0
    directional_close = close_location if side == "LONG" else 1.0 - close_location
    directional_wick = lower_wick if side == "LONG" else upper_wick
    return {
        f"{prefix}_range_atr": width / atr if atr > 0 else None,
        f"{prefix}_body_ratio": abs(close - open_) / width,
        f"{prefix}_directional_close": directional_close,
        f"{prefix}_directional_wick_ratio": directional_wick / width,
        f"{prefix}_body_direction": direction * (close - open_) / width,
    }


def _feature_band(value, edges, labels):
    if value is None:
        return "UNKNOWN"
    for edge, label in zip(edges, labels):
        if float(value) < edge:
            return label
    return labels[-1]


def _pre_exit_excursion(rows, entry_index, exit_index, side, entry_price, risk):
    """Excursion over fully completed bars before exit; excludes exit/post-exit bars."""
    if side not in ("LONG", "SHORT"):
        raise ValueError("side must be LONG or SHORT")
    if risk <= 0 or entry_index < 0 or exit_index < entry_index or exit_index > len(rows):
        raise ValueError("invalid excursion window or risk")
    window = rows[entry_index:exit_index]
    if not window:
        return {"mfe_r": 0.0, "mae_r": 0.0, "excursion_bars": 0}
    if side == "LONG":
        mfe = max(float(row["high"]) for row in window) - entry_price
        mae = entry_price - min(float(row["low"]) for row in window)
    else:
        mfe = entry_price - min(float(row["low"]) for row in window)
        mae = max(float(row["high"]) for row in window) - entry_price
    return {"mfe_r": mfe / risk, "mae_r": mae / risk, "excursion_bars": len(window)}


def _diagnostic_summary(trades):
    base = _aggregate(trades)
    valid = [x for x in trades if x.get("mfe_r") is not None and x.get("mae_r") is not None]
    decomposed = [x for x in trades if x.get("price_move_r") is not None]
    base.update({
        "avg_mfe_r": round(sum(x["mfe_r"] for x in valid) / len(valid), 4) if valid else None,
        "avg_mae_r": round(sum(x["mae_r"] for x in valid) / len(valid), 4) if valid else None,
        "mfe_at_least_0_5r_pct": round(100 * sum(x["mfe_r"] >= 0.5 for x in valid) / len(valid), 2) if valid else None,
        "mae_at_least_0_5r_pct": round(100 * sum(x["mae_r"] >= 0.5 for x in valid) / len(valid), 2) if valid else None,
        "avg_raw_price_move_r": round(sum(x["price_move_r"] for x in decomposed) / len(decomposed), 5) if decomposed else None,
        "avg_slippage_drag_r": round(sum(x["slippage_drag_r"] for x in decomposed) / len(decomposed), 5) if decomposed else None,
    })
    return base


def _diagnostic_groups(trades, field):
    groups = defaultdict(list)
    for trade in trades:
        groups[str(trade.get(field) or "UNKNOWN")].append(trade)
    return {key: _diagnostic_summary(value) for key, value in sorted(groups.items())}


def _confirms_rejection(rejection, confirmation, side, atr_value,
                        buffer_atr=CONFIRM_BUFFER_ATR):
    """Require a later closed candle to break the rejection candle extreme."""
    if atr_value <= 0 or buffer_atr < 0:
        return False
    buffer = atr_value * buffer_atr
    if side == "LONG":
        return float(confirmation["close"]) > float(rejection["high"]) + buffer
    if side == "SHORT":
        return float(confirmation["close"]) < float(rejection["low"]) - buffer
    raise ValueError("side must be LONG or SHORT")


def _alignment(regime, side):
    expected = "BULLISH" if side == "LONG" else "BEARISH"
    if regime == expected:
        return "ALIGNED"
    if regime in ("BULLISH", "BEARISH"):
        return "COUNTERTREND"
    return "NEUTRAL"


def _contiguous(rows, start, count):
    if start < 0 or count < 1 or start + count > len(rows):
        return False
    base = int(rows[start]["time"])
    return all(int(rows[start + offset]["time"]) == base + offset * INTERVAL_MS
               for offset in range(count))


def _atr_series(rows, period=14):
    """Precompute Wilder ATR in O(n), resetting warm-up across missing bars."""
    values = [0.0] * len(rows)
    seed, previous_close, current = [], None, None
    for i, candle in enumerate(rows):
        if i and int(candle["time"]) - int(rows[i - 1]["time"]) != INTERVAL_MS:
            seed, previous_close, current = [], None, None
        high, low, close = (float(candle[key]) for key in ("high", "low", "close"))
        true_range = (high - low if previous_close is None else
                      max(high - low, abs(high - previous_close), abs(low - previous_close)))
        previous_close = close
        if current is None:
            seed.append(true_range)
            if len(seed) == period:
                current = sum(seed) / period
                values[i] = current
        else:
            current = (current * (period - 1) + true_range) / period
            values[i] = current
    return values


def evaluate_symbol(symbol, rows):
    min_history = 16 * 80 + 4 * 90
    if len(rows) < min_history:
        return {"symbol": symbol, "status": "insufficient_history",
                "candles_15m": len(rows)}, [], []
    bars_1h = market_data.resample(rows, 4)
    bars_4h = market_data.resample(rows, 16)
    close_15m = [int(x["time"]) + INTERVAL_MS for x in rows]
    atr15_values = _atr_series(rows, 14)
    close_1h = [int(x["time"]) + 3_600_000 for x in bars_1h]
    close_4h = [int(x["time"]) + SNAPSHOT_MS for x in bars_4h]
    aligned_1h = set(close_1h)
    snapshots = [ts for ts in close_4h if ts in aligned_1h and bisect_right(close_1h, ts) >= 80]
    events = []
    market_states = []
    atr_pct_4h_values, adx_4h_values = _adx_atr_pct_series(bars_4h, 14)
    diagnostics = {
        "snapshots": 0, "contexts_ok": 0, "zone_snapshots": 0,
        "rejection_candidates": 0, "confirmed_candidates": 0,
        "overlap_skipped": 0, "gap_skipped": 0, "dual_side_ambiguous": 0,
    }
    next_eligible = {"rejection_next_open": 0, "confirmed_next_open": 0}
    for snapshot in snapshots:
        h1_end = bisect_right(close_1h, snapshot)
        h4_end = bisect_right(close_4h, snapshot)
        m15_start = bisect_right(close_15m, snapshot)
        if h1_end == 0 or h4_end == 0 or m15_start >= len(rows):
            continue
        next_snapshot = snapshot + SNAPSHOT_MS
        m15_end = bisect_right(close_15m, next_snapshot)
        if m15_end <= m15_start:
            continue
        diagnostics["snapshots"] += 1
        try:
            context_4h = bars_4h[:h4_end]
            context_1h = bars_1h[max(0, h1_end - 180):h1_end]
            regime_4h = futures_regime_4h(context_4h)
            regime_1h = futures_regime_1h(context_1h)
            atr_pct_4h = atr_pct_4h_values[h4_end - 1]
            adx_4h = adx_4h_values[h4_end - 1]
            market_regime = _market_regime(regime_4h, adx_4h)
            if atr_pct_4h is None or adx_4h is None:
                continue
            if atr_pct_4h is not None and adx_4h is not None:
                market_states.append({
                    "symbol": symbol, "snapshot_time": snapshot,
                    "atr_pct_4h": atr_pct_4h, "adx_4h": adx_4h,
                    "regime_4h": regime_4h, "market_regime": market_regime,
                })
            sr = detect_support_resistance(
                context_1h, left=3, right=3, atr_period=14,
                tolerance_atr=0.35, zone_atr=0.18, min_tick_pct=0.0005,
                min_touches=1, max_levels=12, break_confirmations=2,
                timeframe="1h",
            )
        except (ValueError, KeyError, IndexError, TypeError):
            continue
        diagnostics["contexts_ok"] += 1
        atr_1h = float(sr.get("atr") or 0.0)
        price = float(bars_1h[h1_end - 1]["close"])
        if atr_1h <= 0:
            continue
        # 4H zones are calculated from completed 4H bars only. Their overlap
        # with the selected 1H zone is a causal confluence descriptor.
        sr_4h = detect_support_resistance(
            context_4h, left=3, right=3, atr_period=14,
            tolerance_atr=0.35, zone_atr=0.18, min_tick_pct=0.0005,
            min_touches=1, max_levels=12, break_confirmations=2,
            timeframe="4h",
        )
        atr_4h = float(sr_4h.get("atr") or 0.0)
        zones = {
            "LONG": _nearest_active_zone(sr.get("levels", []), "SUPPORT", price, atr_1h),
            "SHORT": _nearest_active_zone(sr.get("levels", []), "RESISTANCE", price, atr_1h),
        }
        if not any(zones.values()):
            continue
        diagnostics["zone_snapshots"] += 1
        regimes = {"4h": regime_4h, "1h": regime_1h}
        # A zone is frozen for this completed 4H interval. Only candles after
        # the snapshot can trigger a rejection; no future data enters the zone.
        for j in range(m15_start, min(m15_end, len(rows))):
            if j + 1 + HORIZON > len(rows):
                continue
            if not _contiguous(rows, j, 1 + HORIZON):
                diagnostics["gap_skipped"] += 1
                continue
            atr15 = atr15_values[j]
            if atr15 <= 0:
                continue
            eligible_sides = _rejection_sides(rows[j], zones)
            if len(eligible_sides) > 1:
                diagnostics["dual_side_ambiguous"] += 1
                continue
            for side in eligible_sides:
                zone = zones[side]
                diagnostics["rejection_candidates"] += 1
                zone_center = float(zone["center"])
                confluence_tolerance = max(atr_4h * 0.25, zone_center * 0.0005)
                matching_4h = [
                    level for level in sr_4h.get("levels", [])
                    if level.get("role") == zone.get("role")
                    and level.get("status") != "BROKEN"
                    and max(float(level["low"]) - float(zone["high"]),
                            float(zone["low"]) - float(level["high"]), 0.0)
                        <= confluence_tolerance
                ]
                confluence_4h = bool(matching_4h)
                best_4h = max(matching_4h, key=lambda item: float(item.get("score", 0)), default=None)
                zone_features = {
                    "zone_score": float(zone.get("score", 0)),
                    "zone_quality_band": _zone_quality_band(zone.get("score", 0)),
                    "zone_touches": int(zone.get("touches", 0)),
                    "zone_touch_band": _touch_quality_band(zone.get("touches", 0)),
                    "zone_pivot_count": int(zone.get("pivot_count", 0)),
                    "zone_distance_atr": float(zone.get("distance_atr", 0)),
                    "zone_distance_band": _distance_quality_band(zone.get("distance_atr", 0)),
                    "zone_volume_factor": float(zone.get("volume_factor", 1)),
                    "zone_age_1h_bars": max(0, len(context_1h) - 1 - int(zone.get("last_pivot_index", len(context_1h) - 1))),
                    "zone_confluence_4h": confluence_4h,
                    "zone_4h_score": float(best_4h.get("score", 0)) if best_4h else None,
                }
                # Variant 1: next-open after the rejection candle itself.
                variant = "rejection_next_open"
                if j >= next_eligible[variant]:
                    rejection_shape = _candle_shape(rows[j], side, atr15, "rejection")
                    rejection_width = max(float(zone["high"]) - float(zone["low"]), 1e-12)
                    rejection_penetration = (
                        max(0.0, float(zone["high"]) - float(rows[j]["low"])) / atr15
                        if side == "LONG" else
                        max(0.0, float(rows[j]["high"]) - float(zone["low"])) / atr15
                    )
                    rejection_close_beyond = (
                        (float(rows[j]["close"]) - float(zone["high"])) / atr15
                        if side == "LONG" else
                        (float(zone["low"]) - float(rows[j]["close"])) / atr15
                    )
                    entry_gap = (1.0 if side == "LONG" else -1.0) * (
                        float(rows[j + 1]["open"]) - float(rows[j]["close"])
                    ) / atr15
                    events.append({
                        "symbol": symbol, "side": side,
                        "confirmation_time": close_15m[j],
                        "snapshot_time": snapshot,
                        "atr_at_confirmation": atr15,
                        "regime_4h": regimes["4h"], "regime_1h": regimes["1h"],
                        "market_regime": market_regime, "adx_4h": adx_4h,
                        "atr_pct_4h": atr_pct_4h,
                        "alignment_4h": _alignment(regimes["4h"], side),
                        "alignment_1h": _alignment(regimes["1h"], side),
                        "zone_low": float(zone["low"]), "zone_high": float(zone["high"]),
                        "zone_width_atr": rejection_width / atr15,
                        "rejection_penetration_atr": rejection_penetration,
                        "rejection_close_beyond_atr": rejection_close_beyond,
                        "entry_gap_atr": entry_gap,
                        **rejection_shape,
                        "rejection_close_band": _feature_band(rejection_shape["rejection_directional_close"], [0.70, 0.90], ["WEAK_LT_070", "MID_070_090", "STRONG_GE_090"]),
                        "rejection_wick_band": _feature_band(rejection_shape["rejection_directional_wick_ratio"], [0.20, 0.40], ["SMALL_LT_020", "MID_020_040", "LARGE_GE_040"]),
                        "rejection_body_band": _feature_band(rejection_shape["rejection_body_ratio"], [0.25, 0.60], ["SMALL_LT_025", "MID_025_060", "LARGE_GE_060"]),
                        "penetration_band": _feature_band(rejection_penetration, [0.10, 0.30], ["SHALLOW_LT_010", "MID_010_030", "DEEP_GE_030"]),
                        "entry_gap_band": _feature_band(abs(entry_gap), [0.05, 0.20], ["SMALL_LT_005", "MID_005_020", "LARGE_GE_020"]),
                        **zone_features,
                        "entry_method": variant,
                        "rejection_time": close_15m[j],
                    })
                    next_eligible[variant] = j + 1 + HORIZON
                else:
                    diagnostics["overlap_skipped"] += 1

                # Variant 2: one extra closed 15m confirmation candle, then next-open.
                confirm_idx = j + 1
                variant = "confirmed_next_open"
                if (confirm_idx + 1 + HORIZON <= len(rows)
                        and _contiguous(rows, j, 2 + HORIZON)
                        and _confirms_rejection(rows[j], rows[confirm_idx], side, atr15)):
                    diagnostics["confirmed_candidates"] += 1
                    if confirm_idx >= next_eligible[variant]:
                        confirm_atr = atr15_values[confirm_idx]
                        confirmation_shape = _candle_shape(rows[confirm_idx], side, confirm_atr, "confirmation")
                        confirmation_gap = (1.0 if side == "LONG" else -1.0) * (
                            float(rows[confirm_idx + 1]["open"]) - float(rows[confirm_idx]["close"])
                        ) / confirm_atr
                        rejection_shape = _candle_shape(rows[j], side, atr15, "rejection")
                        rejection_penetration = (
                            max(0.0, float(zone["high"]) - float(rows[j]["low"])) / atr15
                            if side == "LONG" else
                            max(0.0, float(rows[j]["high"]) - float(zone["low"])) / atr15
                        )
                        rejection_close_beyond = (
                            (float(rows[j]["close"]) - float(zone["high"])) / atr15
                            if side == "LONG" else
                            (float(zone["low"]) - float(rows[j]["close"])) / atr15
                        )
                        events.append({
                            "symbol": symbol, "side": side,
                            "confirmation_time": close_15m[confirm_idx],
                            "snapshot_time": snapshot,
                            "atr_at_confirmation": confirm_atr,
                            "atr_at_rejection": atr15,
                            "regime_4h": regimes["4h"], "regime_1h": regimes["1h"],
                            "market_regime": market_regime, "adx_4h": adx_4h,
                            "atr_pct_4h": atr_pct_4h,
                            "alignment_4h": _alignment(regimes["4h"], side),
                            "alignment_1h": _alignment(regimes["1h"], side),
                            "zone_low": float(zone["low"]), "zone_high": float(zone["high"]),
                            "zone_width_atr": (float(zone["high"]) - float(zone["low"])) / confirm_atr,
                            "rejection_penetration_atr": rejection_penetration,
                            "rejection_close_beyond_atr": rejection_close_beyond,
                            "entry_gap_atr": confirmation_gap,
                            **rejection_shape, **confirmation_shape,
                            "rejection_close_band": _feature_band(rejection_shape["rejection_directional_close"], [0.70, 0.90], ["WEAK_LT_070", "MID_070_090", "STRONG_GE_090"]),
                            "rejection_wick_band": _feature_band(rejection_shape["rejection_directional_wick_ratio"], [0.20, 0.40], ["SMALL_LT_020", "MID_020_040", "LARGE_GE_040"]),
                            "rejection_body_band": _feature_band(rejection_shape["rejection_body_ratio"], [0.25, 0.60], ["SMALL_LT_025", "MID_025_060", "LARGE_GE_060"]),
                            "confirmation_close_band": _feature_band(confirmation_shape["confirmation_directional_close"], [0.70, 0.90], ["WEAK_LT_070", "MID_070_090", "STRONG_GE_090"]),
                            "confirmation_wick_band": _feature_band(confirmation_shape["confirmation_directional_wick_ratio"], [0.20, 0.40], ["SMALL_LT_020", "MID_020_040", "LARGE_GE_040"]),
                            "confirmation_body_band": _feature_band(confirmation_shape["confirmation_body_ratio"], [0.25, 0.60], ["SMALL_LT_025", "MID_025_060", "LARGE_GE_060"]),
                            "penetration_band": _feature_band(rejection_penetration, [0.10, 0.30], ["SHALLOW_LT_010", "MID_010_030", "DEEP_GE_030"]),
                            "entry_gap_band": _feature_band(abs(confirmation_gap), [0.05, 0.20], ["SMALL_LT_005", "MID_005_020", "LARGE_GE_020"]),
                            **zone_features,
                            "entry_method": variant,
                            "rejection_time": close_15m[j],
                        })
                        next_eligible[variant] = confirm_idx + 1 + HORIZON
                    else:
                        diagnostics["overlap_skipped"] += 1
    return {
        "symbol": symbol, "status": "ok", "candles_15m": len(rows),
        "bars_1h": len(bars_1h), "bars_4h": len(bars_4h),
        "diagnostics": diagnostics,
    }, events, market_states


def _summarize(trades):
    result = _aggregate(trades)
    result["aligned_4h"] = _aggregate([x for x in trades if x.get("alignment_4h") == "ALIGNED"])
    result["countertrend_4h"] = _aggregate([x for x in trades if x.get("alignment_4h") == "COUNTERTREND"])
    result["zone_quality"] = {
        band: _aggregate([x for x in trades if x.get("zone_quality_band") == band])
        for band in ("WEAK_LT_40", "MID_40_60", "STRONG_GE_60")
    }
    result["touch_quality"] = {
        band: _aggregate([x for x in trades if x.get("zone_touch_band") == band])
        for band in ("ONE", "TWO", "THREE_PLUS")
    }
    result["distance_quality"] = {
        band: _aggregate([x for x in trades if x.get("zone_distance_band") == band])
        for band in ("NEAR_LE_025_ATR", "MID_025_050_ATR", "FAR_050_100_ATR")
    }
    result["four_hour_confluence"] = {
        "WITH_4H": _aggregate([x for x in trades if x.get("zone_confluence_4h")]),
        "WITHOUT_4H": _aggregate([x for x in trades if not x.get("zone_confluence_4h")]),
    }
    result["market_regime"] = {
        regime: _aggregate([x for x in trades if x.get("market_regime") == regime])
        for regime in ("TRENDING_BULLISH", "TRENDING_BEARISH", "RANGING", "TRANSITION", "UNKNOWN")
    }
    result["volatility_bucket"] = {
        bucket: _aggregate([x for x in trades if x.get("volatility_bucket") == bucket])
        for bucket in ("LOW", "MEDIUM", "HIGH")
    }
    result["regime_x_volatility"] = {
        f"{regime}__{bucket}": _aggregate([
            x for x in trades if x.get("market_regime") == regime
            and x.get("volatility_bucket") == bucket
        ])
        for regime in ("TRENDING_BULLISH", "TRENDING_BEARISH", "RANGING", "TRANSITION")
        for bucket in ("LOW", "MEDIUM", "HIGH")
    }
    return result


def _paired_timing_event_sets(confirmed_events, split_ms):
    """Build a matched retrospective timing cohort without crossing the OOS boundary.

    The immediate leg is hindsight-conditioned on eventual confirmation and is
    diagnostic only; it is not an executable rejection-time strategy.
    """
    immediate, confirmed, boundary_purged = [], [], 0
    for event in confirmed_events:
        if event.get("atr_at_rejection") is None:
            continue
        rejection_time = int(event["rejection_time"])
        confirmation_time = int(event["confirmation_time"])
        if rejection_time < split_ms <= confirmation_time:
            boundary_purged += 1
            continue
        immediate.append({
            **event,
            "confirmation_time": rejection_time,
            "atr_at_confirmation": float(event["atr_at_rejection"]),
            "entry_method": "paired_immediate_after_rejection",
        })
        confirmed.append({
            **event,
            "atr_at_confirmation": float(event["atr_at_rejection"]),
            "entry_method": "paired_confirmed_next_open",
        })
    return immediate, confirmed, boundary_purged


def run_backtest(start_ms=None, end_ms=None):
    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000) if end_ms is None else int(end_ms)
    start_ms = end_ms - DAYS * 86_400_000 if start_ms is None else int(start_ms)
    split_ms = start_ms + 60 * 86_400_000
    fetched, funding, coverage, failures = {}, {}, [], []
    def load(symbol):
        candles = market_data.fetch_15m(symbol, start_ms, end_ms)
        rates, complete, diag = fetch_funding_history(symbol, start_ms, end_ms)
        return candles, rates, complete, diag
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(load, symbol): symbol for symbol in market_data.SYMBOLS}
        for job in as_completed(jobs):
            symbol = jobs[job]
            try:
                candles, rates, complete, diag = job.result()
                fetched[symbol] = candles
                funding[symbol] = rates
                coverage.append({
                    "symbol": symbol, "candles_15m": len(candles),
                    "funding_records": len(rates), "funding_complete_90d": complete,
                    "funding_first_ms": rates[0]["time"] if rates else None,
                    "funding_last_ms": rates[-1]["time"] if rates else None,
                    **diag,
                })
            except Exception as exc:
                failures.append({"symbol": symbol, "error": type(exc).__name__})
    raw_events, symbol_diagnostics, market_states = [], [], []
    for symbol in market_data.SYMBOLS:
        status, events, states = evaluate_symbol(symbol, fetched.get(symbol, []))
        symbol_diagnostics.append(status)
        raw_events.extend(events)
        market_states.extend(states)
    # Volatility cutoffs are learned from all development 4H snapshots only,
    # then frozen and applied unchanged to the out-of-sample period.
    development_atr_pct = [
        item["atr_pct_4h"] for item in market_states
        if int(item["snapshot_time"]) < split_ms
    ]
    volatility_low_cut = _quantile(development_atr_pct, 1/3)
    volatility_high_cut = _quantile(development_atr_pct, 2/3)
    if volatility_low_cut is None or volatility_high_cut is None:
        raise RuntimeError("Insufficient development snapshots for volatility cutoffs")
    for event in raw_events:
        event["volatility_bucket"] = _volatility_bucket(
            event["atr_pct_4h"], volatility_low_cut, volatility_high_cut
        )
    # Remove events whose forward horizon crosses the development/OOS boundary.
    events, purged = [], 0
    for event in raw_events:
        event_time = int(event["confirmation_time"])
        if event_time < split_ms <= event_time + (HORIZON + 1) * INTERVAL_MS:
            purged += 1
            continue
        event["period"] = "development_60d" if event_time < split_ms else "out_of_sample_30d"
        events.append(event)
    trades = []
    rows_by_symbol = fetched
    start_index_by_symbol = {symbol: {int(row["time"]): i for i, row in enumerate(rows)}
                             for symbol, rows in rows_by_symbol.items()}
    funding_by_symbol = {s: {int(x["time"]): float(x["rate"]) for x in values}
                         for s, values in funding.items()}
    for event in events:
        symbol = event["symbol"]
        rows = rows_by_symbol.get(symbol, [])
        trade = _simulate_trade(
            event, rows, funding.get(symbol, []), FEE_BPS, SLIPPAGE_BPS,
            target_atr=0.5, stop_atr=0.5, horizon_bars=HORIZON,
            cache={
                "index_by_close": {int(row["time"]) + INTERVAL_MS: i for i, row in enumerate(rows)},
                "funding_by_time": funding_by_symbol.get(symbol, {}),
                "close_by_time": {int(row["time"]) + INTERVAL_MS: float(row["close"]) for row in rows},
            },
        )
        if trade:
            for key in ("period", "entry_method", "alignment_4h", "alignment_1h",
                        "regime_4h", "regime_1h", "rejection_time", "snapshot_time",
                        "market_regime", "adx_4h", "atr_pct_4h", "volatility_bucket",
                        "zone_score", "zone_quality_band", "zone_touches", "zone_touch_band",
                        "zone_pivot_count", "zone_distance_atr", "zone_distance_band",
                        "zone_volume_factor", "zone_age_1h_bars", "zone_confluence_4h",
                        "zone_4h_score", "zone_width_atr", "rejection_penetration_atr",
                        "rejection_close_beyond_atr", "entry_gap_atr", "entry_gap_band",
                        "rejection_range_atr", "rejection_body_ratio", "rejection_directional_close",
                        "rejection_directional_wick_ratio", "rejection_body_direction",
                        "rejection_close_band", "rejection_wick_band", "rejection_body_band",
                        "penetration_band", "confirmation_range_atr", "confirmation_body_ratio",
                        "confirmation_directional_close", "confirmation_directional_wick_ratio",
                        "confirmation_body_direction", "confirmation_close_band",
                        "confirmation_wick_band", "confirmation_body_band"):
                trade[key] = event.get(key)
            index_by_open = start_index_by_symbol.get(symbol, {})
            entry_index = index_by_open.get(int(trade["entry_time"]))
            exit_bar_open_time = int(trade["exit_time"]) - INTERVAL_MS
            exit_index = index_by_open.get(exit_bar_open_time)
            if entry_index is not None and exit_index is not None and exit_index >= entry_index:
                excursion_window = rows[entry_index:exit_index]
                entry_price = float(trade["entry_fill"])
                risk = float(trade["risk_per_unit"])
                trade.update(_pre_exit_excursion(
                    rows, entry_index, exit_index, trade["side"], entry_price, risk
                ))
            slip = float(trade["slippage_bps_per_side"]) / 10_000.0
            if trade["side"] == "LONG":
                raw_entry = float(trade["entry_fill"]) / (1.0 + slip)
                raw_exit = float(trade["exit_fill"]) / (1.0 - slip)
                direction = 1.0
            else:
                raw_entry = float(trade["entry_fill"]) / (1.0 - slip)
                raw_exit = float(trade["exit_fill"]) / (1.0 + slip)
                direction = -1.0
            raw_price_move = direction * (raw_exit - raw_entry)
            risk = float(trade["risk_per_unit"])
            trade["price_move_r"] = raw_price_move / risk if risk else None
            trade["slippage_drag_r"] = (
                trade["price_move_r"] - float(trade["gross_r"])
                if trade["price_move_r"] is not None else None
            )
            trades.append(trade)
    methods = ("rejection_next_open", "confirmed_next_open")
    metrics = {}
    for method in methods:
        metrics[method] = {}
        for period in ("development_60d", "out_of_sample_30d"):
            subset = [x for x in trades if x["entry_method"] == method and x["period"] == period]
            metrics[method][period] = _summarize(subset)
            metrics[method][period]["execution_decomposition"] = _diagnostic_summary(subset)
            metrics[method][period]["entry_diagnostics"] = {
                "by_side": _diagnostic_groups(subset, "side"),
                "rejection_close_quality": _diagnostic_groups(subset, "rejection_close_band"),
                "rejection_wick_quality": _diagnostic_groups(subset, "rejection_wick_band"),
                "rejection_body_quality": _diagnostic_groups(subset, "rejection_body_band"),
                "rejection_penetration": _diagnostic_groups(subset, "penetration_band"),
                "entry_gap": _diagnostic_groups(subset, "entry_gap_band"),
                "confirmation_close_quality": _diagnostic_groups(subset, "confirmation_close_band"),
                "confirmation_wick_quality": _diagnostic_groups(subset, "confirmation_wick_band"),
                "confirmation_body_quality": _diagnostic_groups(subset, "confirmation_body_band"),
            }
    # Independent factor experiments: vary one factor at a time.
    periods = ("development_60d", "out_of_sample_30d")
    scenario_cache = {
        symbol: {
            "index_by_close": {int(row["time"]) + INTERVAL_MS: i for i, row in enumerate(rows)},
            "funding_by_time": {int(item["time"]): float(item["rate"]) for item in funding.get(symbol, [])},
            "close_by_time": {int(row["time"]) + INTERVAL_MS: float(row["close"]) for row in rows},
        } for symbol, rows in rows_by_symbol.items()
    }
    def factor_run(method, target_atr, stop_atr, fee_bps, slip_bps, event_override=None):
        selected, skipped_overlap, last_exit = [], {p: 0 for p in periods}, {}
        source_events = event_override if event_override is not None else [e for e in events if e["entry_method"] == method]
        ordered = sorted(source_events, key=lambda e: (e.get("period", ""), e["symbol"], int(e["confirmation_time"])))
        for event in ordered:
            symbol = event["symbol"]
            rows = rows_by_symbol.get(symbol, [])
            if not rows: continue
            trade = _simulate_trade(event, rows, funding.get(symbol, []), fee_bps, slip_bps, target_atr=target_atr, stop_atr=stop_atr, horizon_bars=HORIZON, cache=scenario_cache[symbol])
            if not trade: continue
            trade["period"] = event["period"]
            overlap_key = (event["period"], symbol)
            if trade["entry_time"] <= last_exit.get(overlap_key, -1):
                skipped_overlap[event["period"]] += 1
                continue
            last_exit[overlap_key] = trade["exit_time"]
            selected.append(trade)
        return {p: {**_aggregate([t for t in selected if t["period"] == p]), "overlap_skipped": skipped_overlap[p]} for p in periods}
    confirmed_events = [e for e in events if e["entry_method"] == "confirmed_next_open"]
    paired_immediate_events, paired_confirmed_events, paired_boundary_purged = _paired_timing_event_sets(
        confirmed_events, split_ms
    )
    factor_comparisons = {
        "timing_only": {
            "paired_immediate_after_rejection": factor_run(
                "paired_immediate_after_rejection", 0.5, 0.5, FEE_BPS, SLIPPAGE_BPS,
                event_override=paired_immediate_events,
            ),
            "paired_confirmed_next_open": factor_run(
                "paired_confirmed_next_open", 0.5, 0.5, FEE_BPS, SLIPPAGE_BPS,
                event_override=paired_confirmed_events,
            ),
        },
        "atr_exit_distance_only": {},
        "execution_cost_only": {},
        "execution_cost_note": "Fee/slippage values are controlled assumptions, not actual account fills or fee-tier data. Actual costs require authenticated exchange fills and the account fee schedule.",
    }
    for target_atr in (0.25, 0.5, 0.75, 1.0):
        for stop_atr in (0.25, 0.5, 0.75, 1.0):
            key = f"target_{target_atr:g}atr_stop_{stop_atr:g}atr"
            factor_comparisons["atr_exit_distance_only"][key] = factor_run("confirmed_next_open", target_atr, stop_atr, FEE_BPS, SLIPPAGE_BPS)
    for fee_bps in (0.0, 2.0, 5.0, 10.0):
        for slip_bps in (0.0, 1.0, 2.0, 5.0):
            key = f"fee_{fee_bps:g}bps_slippage_{slip_bps:g}bps_per_side"
            factor_comparisons["execution_cost_only"][key] = factor_run("confirmed_next_open", 0.5, 0.5, fee_bps, slip_bps)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "window_days": DAYS, "split": {"development_days": 60, "out_of_sample_days": 30,
                                        "boundary_events_purged": purged},
        "symbols_requested": len(market_data.SYMBOLS),
        "symbols_fetched": len(fetched),
        "symbols_with_sufficient_history": sum(x["status"] == "ok" for x in symbol_diagnostics),
        "fetch_failures": failures, "coverage": coverage,
        "symbol_diagnostics": symbol_diagnostics,
        "raw_events": len(raw_events), "events": len(events),
        "trades": len(trades),
        "market_regime_methodology": {
            "trend": "TRENDING_BULLISH/BEARISH requires completed-4H ADX >=25 plus the existing 4H EMA20/EMA50 and confirmed swing-structure direction.",
            "range": "RANGING is completed-4H ADX <20; remaining observations are TRANSITION. ADX 20/25 thresholds are fixed before OOS.",
            "volatility": "ATR(14)/close percent on completed 4H bars. LOW/MEDIUM/HIGH cutoffs are the 33rd/67th percentiles of all development-period 4H snapshots only, then frozen for OOS.",
            "causality": "All labels use completed 4H candles at the preceding snapshot; OOS volatility thresholds are never refit on OOS data.",
            "metrics": "Report each market regime, volatility bucket and their cross-tab separately for each entry method and development/OOS period. Descriptive only; no live filter.",
        },
        "volatility_cutoffs_atr_pct": {
            "low_upper": volatility_low_cut, "medium_upper": volatility_high_cut,
            "fit_period": "development_60d_only",
        },
        "metrics_by_method_and_period": metrics,
        "paired_timing_boundary_events_purged": paired_boundary_purged,
        "paired_timing_comparison_note": (
            "The immediate-entry leg is a retrospective counterfactual selected from events "
            "that later confirmed; it is hindsight-conditioned and must not be interpreted "
            "as a causal or executable strategy result."
        ),
        "factor_comparisons": factor_comparisons,
        "methodology": {
            "zone": "At each completed 4H snapshot, use only completed 1H candles to calculate causal adaptive S/R; freeze nearest active support/resistance within 1.0 1H ATR for the next 4H interval.",
            "rejection": "A completed 15m candle must intersect the frozen zone and close beyond its far edge: above zone high for support/long, below zone low for resistance/short.",
            "confirmation": "Compare rejection-only next-open entry against a stricter variant requiring the following completed 15m candle to close beyond the rejection candle high/low plus 0.02 ATR; entry is the next candle open.",
            "trend": "4H and 1H EMA/structure regimes are recorded; alignment is diagnostic, not a mandatory filter in the primary comparison.",
            "zone_quality": "Pre-registered descriptive strata: zone score <40, 40-<60, >=60; touch count 1, 2, >=3; distance <=0.25, >0.25-0.5, >0.5-1.0 1H ATR. No thresholds selected from OOS results.",
            "timeframe_confluence": "At each completed 4H snapshot, completed 4H adaptive S/R zones are compared with the frozen selected 1H zone. Same-role overlap within max(0.25 4H ATR, 0.05% price) is marked confluence; diagnostic only.",
            "execution": f"Next 15m open, symmetric 0.5 ATR target/stop from fill, {HORIZON} outcome candles, 2 bps fee and 1 bp adverse slippage per side. Same-candle dual touch is pessimistically treated as stop.",
            "funding": "XT funding records and 8-hour settlements use the existing PnL validator; previous 15m close is a mark-price proxy. Missing settlement records are flagged per trade.",
            "sampling": "90 days; first 60 days development and final 30 days untouched OOS; boundary-crossing events purged; one open trade per symbol per method; missing 15m bars invalidate the window.",
            "limitations": "OHLC touch is not order-book execution; no partial fills, queue priority, liquidation, leverage or position sizing. Fees/slippage are assumptions, not the user's account tier. This is research-only.",
        },
    }


def main():
    report = run_backtest()
    with open(OUT_JSON, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    lines = [
        "# Futures 1H support/resistance reversal research",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Coverage: {report['symbols_fetched']}/{report['symbols_requested']} fetched; "
        f"{report['symbols_with_sufficient_history']}/{report['symbols_requested']} sufficient history",
        f"- Events: {report['events']} after purging {report['split']['boundary_events_purged']} boundary events",
        f"- Simulated trades: {report['trades']}",
        "",
        "| Entry method | Period | Trades | Gross avg R | Net avg R | Positive net % | Funding complete % | 4H aligned net avg R | 4H countertrend net avg R |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for method, periods in report["metrics_by_method_and_period"].items():
        for period, stats in periods.items():
            lines.append(
                f"| {method} | {period} | {stats['trades']} | {stats.get('gross_r_avg')} | "
                f"{stats.get('net_r_avg')} | {stats.get('positive_net_trades_pct')}% | "
                f"{stats.get('funding_complete_pct')}% | "
                f"{stats['aligned_4h'].get('net_r_avg')} | "
                f"{stats['countertrend_4h'].get('net_r_avg')} |"
            )
    lines.extend(["", "## Zone quality stratification (descriptive; no OOS tuning)", ""])
    for method, periods in report["metrics_by_method_and_period"].items():
        for period, stats in periods.items():
            lines.append(f"### {method} / {period}")
            lines.append("")
            lines.append("| Dimension | Group | Trades | Gross avg R | Net avg R | Positive net % |")
            lines.append("|---|---|---:|---:|---:|---:|")
            for dimension in ("zone_quality", "touch_quality", "distance_quality", "four_hour_confluence"):
                for band, group in stats[dimension].items():
                    lines.append(f"| {dimension} | {band} | {group.get('trades', 0)} | {group.get('gross_r_avg')} | {group.get('net_r_avg')} | {group.get('positive_net_trades_pct')}% |")
            lines.append("")
    lines.extend(["", "## Market regime and volatility diagnostics", ""])
    lines.append(f"- Development-only ATR% cutoffs: LOW <= {report['volatility_cutoffs_atr_pct']['low_upper']:.6f}; MEDIUM <= {report['volatility_cutoffs_atr_pct']['medium_upper']:.6f}; HIGH > upper cutoff.")
    lines.append("- Fixed regime thresholds: ADX <20 = ranging; ADX >=25 plus 4H directional structure = trending; otherwise transition.")
    lines.append("")
    for method, periods in report["metrics_by_method_and_period"].items():
        for period, stats in periods.items():
            lines.append(f"### {method} / {period}")
            lines.append("")
            lines.append("| Dimension | Group | Trades | Gross avg R | Net avg R | Positive net % |")
            lines.append("|---|---|---:|---:|---:|---:|")
            for dimension in ("market_regime", "volatility_bucket", "regime_x_volatility"):
                for group_name, group in stats[dimension].items():
                    lines.append(f"| {dimension} | {group_name} | {group.get('trades', 0)} | {group.get('gross_r_avg')} | {group.get('net_r_avg')} | {group.get('positive_net_trades_pct')}% |")
            lines.append("")
    lines.extend(["", "## Entry anatomy and post-entry excursion diagnostics (descriptive; no OOS tuning)", ""])
    for method, periods in report["metrics_by_method_and_period"].items():
        for period, stats in periods.items():
            lines.append(f"### {method} / {period}")
            lines.append("")
            decomp = stats["execution_decomposition"]
            lines.append(f"- Raw price-move average: {decomp.get('avg_raw_price_move_r')}R; slippage drag: {decomp.get('avg_slippage_drag_r')}R; gross after slippage: {stats.get('gross_r_avg')}R; net after fees/funding: {stats.get('net_r_avg')}R.")
            lines.append("")
            lines.append("| Diagnostic | Group | Trades | Gross avg R | Net avg R | Avg pre-exit MFE R | Avg pre-exit MAE R | Pre-exit MFE >= 0.5R % |")
            lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
            for dimension, groups in stats["entry_diagnostics"].items():
                for group_name, group in groups.items():
                    lines.append(f"| {dimension} | {group_name} | {group.get('trades', 0)} | {group.get('gross_r_avg')} | {group.get('net_r_avg')} | {group.get('avg_mfe_r')} | {group.get('avg_mae_r')} | {group.get('mfe_at_least_0_5r_pct')}% |")
            lines.append("")
    lines.extend(["", "## Independent factor comparisons", ""])
    lines.append("### Retrospective paired timing diagnostic (hindsight-conditioned; not executable; 0.5 ATR target/stop)")
    lines.append("| Method | Period | Trades | Gross avg R | Net avg R | Positive net % |")
    lines.append("|---|---|---:|---:|---:|---:|")
    for method, period_data in report["factor_comparisons"]["timing_only"].items():
        for period, stats in period_data.items():
            lines.append(f"| {method} | {period} | {stats.get('trades')} | {stats.get('gross_r_avg')} | {stats.get('net_r_avg')} | {stats.get('positive_net_trades_pct')}% |")
    lines.append("")
    lines.append(f"Timing caveat: {report['paired_timing_comparison_note']}")
    lines.append(f"Matched pairs purged at the development/OOS boundary: {report['paired_timing_boundary_events_purged']}.")
    lines.extend(["", "### ATR target/stop distance only (confirmed entry; fixed baseline costs)", ""])
    lines.append("| Policy | Period | Trades | Gross avg R | Net avg R | Positive net % |")
    lines.append("|---|---|---:|---:|---:|---:|")
    for policy, period_data in report["factor_comparisons"]["atr_exit_distance_only"].items():
        for period, stats in period_data.items():
            lines.append(f"| {policy} | {period} | {stats.get('trades')} | {stats.get('gross_r_avg')} | {stats.get('net_r_avg')} | {stats.get('positive_net_trades_pct')}% |")
    lines.extend(["", "### Execution-cost sensitivity only (confirmed entry; 0.5 ATR target/stop)", ""])
    lines.append("| Cost scenario | Period | Trades | Gross avg R | Net avg R | Mean fee R | Mean funding R |")
    lines.append("|---|---|---:|---:|---:|---:|---:|")
    for scenario, period_data in report["factor_comparisons"]["execution_cost_only"].items():
        for period, stats in period_data.items():
            lines.append(f"| {scenario} | {period} | {stats.get('trades')} | {stats.get('gross_r_avg')} | {stats.get('net_r_avg')} | {stats.get('mean_fee_r')} | {stats.get('mean_funding_r')} |")
    lines.extend(["", "Execution-cost limitation: " + report["factor_comparisons"]["execution_cost_note"], ""])
    lines.extend(["", "## Methodology", ""])
    lines.extend(f"- {k}: {v}" for k, v in report["methodology"].items())
    lines.extend(["", "## Per-symbol diagnostics", ""])
    for item in report["symbol_diagnostics"]:
        lines.append(f"- {item['symbol']}: {item['status']}, {item.get('candles_15m', 0)} 15m candles, "
                     f"{item.get('diagnostics', {})}")
    lines.extend(["", "## Funding coverage", ""])
    for item in report["coverage"]:
        lines.append(f"- {item['symbol']}: {item['funding_records']} records; "
                     f"complete 90d={item['funding_complete_90d']}")
    with open(OUT_MD, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    print("[REVERSAL-SUMMARY] " + json.dumps(report["metrics_by_method_and_period"], ensure_ascii=False))
    if report["symbols_with_sufficient_history"] < 20:
        raise SystemExit("Insufficient coverage: fewer than 20 symbols have adequate history")


if __name__ == "__main__":
    main()
