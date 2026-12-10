"""Futures multi-timeframe research context; never imported by the live scanner.

Timeframe responsibilities:
- 4H: per-symbol regime and continuation-flag candidates.
- 1H: causal adaptive support/resistance and Stochastic reversal context.
- 15m: closed-candle breakout/breakdown confirmation and retest classification.

All input candles must be completed, chronological OHLCV bars. This module
returns research labels only; it does not create orders or send notifications.
"""
from __future__ import annotations

from breakout_confirmation import classify_level_breakout
from flag_pattern_research import scan_flag_candidates
from htf1h_ob_ichimoku_fib import atr
from reversal_context import classify_reversal_context
from support_resistance import detect_support_resistance


def _ema(values, period):
    if len(values) < period:
        return None
    value = sum(values[:period]) / period
    multiplier = 2.0 / (period + 1)
    for price in values[period:]:
        value += (price - value) * multiplier
    return value


def _confirmed_swings(candles, left=2, right=2):
    highs, lows = [], []
    for index in range(left, len(candles) - right):
        window = candles[index-left:index+right+1]
        high = float(candles[index]["high"])
        low = float(candles[index]["low"])
        if high == max(float(row["high"]) for row in window) and sum(
            float(row["high"]) == high for row in window
        ) == 1:
            highs.append((index, high))
        if low == min(float(row["low"]) for row in window) and sum(
            float(row["low"]) == low for row in window
        ) == 1:
            lows.append((index, low))
    return highs, lows


def futures_regime_1h(candles):
    """Match the existing engine's 1H EMA20/EMA50 regime definition."""
    if len(candles) < 55:
        return "UNKNOWN"
    closes = [float(row["close"]) for row in candles]
    fast, slow = _ema(closes, 20), _ema(closes, 50)
    if fast > slow * 1.001:
        return "BULLISH"
    if fast < slow * 0.999:
        return "BEARISH"
    return "NEUTRAL"


def futures_regime_4h(candles):
    """Match the existing engine's 4H EMA + confirmed HH/HL or LH/LL regime."""
    if len(candles) < 60:
        return "UNKNOWN"
    closes = [float(row["close"]) for row in candles]
    fast, slow = _ema(closes, 20), _ema(closes, 50)
    highs, lows = _confirmed_swings(candles[-40:])
    if len(highs) < 2 or len(lows) < 2:
        return "NEUTRAL"
    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    lh = highs[-1][1] < highs[-2][1]
    ll = lows[-1][1] < lows[-2][1]
    if fast > slow * 1.001 and closes[-1] > fast and hh and hl:
        return "BULLISH"
    if fast < slow * 0.999 and closes[-1] < fast and lh and ll:
        return "BEARISH"
    return "NEUTRAL"


def _nearest_zone(levels, role, price):
    candidates = []
    for level in levels:
        if level.get("role") != role or level.get("status") == "BROKEN":
            continue
        low, high = float(level["low"]), float(level["high"])
        gap = max(low - price, price - high, 0.0)
        candidates.append((gap, level))
    return min(candidates, key=lambda item: item[0])[1] if candidates else None


def evaluate_futures_mtf_research(candles_4h, candles_1h, candles_15m,
                                  near_zone_atr=0.35,
                                  breakout_confirmations=2,
                                  breakout_buffer_atr=0.15,
                                  retest_bars=6):
    """Compose research context using the futures engine's intended timeframes.

    4H direction is context, not a hard entry veto. 1H zones and oscillator
    context describe location; 15m break/retest and 4H flag outputs remain
    independent candidates until their walk-forward quality is established.
    """
    if near_zone_atr <= 0:
        raise ValueError("near_zone_atr must be positive")
    if not candles_4h or not candles_1h or not candles_15m:
        return {"status": "INSUFFICIENT_DATA"}
    for name, candles in (("4h", candles_4h), ("1h", candles_1h), ("15m", candles_15m)):
        times = [int(row["time"]) for row in candles]
        if times != sorted(set(times)):
            raise ValueError(f"{name} candles must be strictly chronological")
        if any(not all(key in row for key in ("open", "high", "low", "close", "volume"))
               for row in candles):
            raise ValueError(f"{name} candles must contain OHLCV fields")

    regime_4h = futures_regime_4h(candles_4h)
    regime_1h = futures_regime_1h(candles_1h)
    sr = detect_support_resistance(
        candles_1h, left=3, right=3, atr_period=14,
        tolerance_atr=0.35, zone_atr=0.18, min_tick_pct=0.0005,
        min_touches=1, max_levels=12, break_confirmations=2,
        timeframe="1h",
    )
    reversal = classify_reversal_context(
        candles_1h, candles_4h, sr, near_atr=near_zone_atr
    )

    atr_15m = atr(candles_15m, 14)
    price_1h = float(candles_1h[-1]["close"])
    breakouts = []
    if atr_15m and len(candles_15m) >= breakout_confirmations:
        for role, direction in (("RESISTANCE", "UP"), ("SUPPORT", "DOWN")):
            zone = _nearest_zone(sr.get("levels", []), role, price_1h)
            if zone is None:
                continue
            result = classify_level_breakout(
                candles_15m[-max(12, breakout_confirmations + retest_bars + 2):],
                {"low": float(zone["low"]), "high": float(zone["high"])},
                atr_15m, direction=direction,
                confirmations=breakout_confirmations,
                buffer_atr=breakout_buffer_atr,
                retest_bars=retest_bars,
            )
            breakouts.append({
                "side": "LONG" if direction == "UP" else "SHORT",
                "timeframe": "15m", "zone_timeframe": "1h",
                "zone": zone, **result,
            })

    atr_4h = atr(candles_4h, 14)
    flags = []
    if atr_4h:
        for direction in ("BULLISH", "BEARISH"):
            for candidate in scan_flag_candidates(
                candles_4h, direction=direction, atr=atr_4h,
                min_pole_bars=2, max_pole_bars=8,
                min_flag_bars=4, max_flag_bars=12,
            )[:2]:
                flags.append({"timeframe": "4h", **candidate})

    return {
        "status": "OK",
        "timeframes": {"regime": "4h", "structure": "1h",
                       "breakout_confirmation": "15m", "flag_pattern": "4h"},
        "regime_4h": regime_4h,
        "regime_1h": regime_1h,
        "direction_alignment": (
            regime_4h if regime_4h == regime_1h and regime_4h in ("BULLISH", "BEARISH")
            else "MIXED"
        ),
        "support_resistance_1h": sr,
        "stochastic_reversal_1h": reversal,
        "breakout_retest_15m": breakouts,
        "flag_candidates_4h": flags,
        "execution_eligible": False,
    }
