"""Research-only support/resistance + Stochastic reversal context.

Consumes closed 1H/4H candles and a causal 1H support/resistance snapshot.
This module labels context; it never creates orders or sends notifications.
"""
from __future__ import annotations

from htf1h_ob_ichimoku_fib import ichimoku_values
from technical_indicators import stochastic_oscillator


def _cloud_trend(candles):
    values = ichimoku_values(candles)
    if not values:
        return "UNKNOWN"
    close = float(candles[-1]["close"])
    if close > values["cloud_top"] and values["senkou_a"] > values["senkou_b"]:
        return "BULLISH"
    if close < values["cloud_bottom"] and values["senkou_a"] < values["senkou_b"]:
        return "BEARISH"
    return "NEUTRAL"


def _zone_distance_atr(price, level, atr_value):
    low, high = float(level["low"]), float(level["high"])
    distance = max(low - price, price - high, 0.0)
    return distance / atr_value


def classify_reversal_context(candles_1h, candles_4h, support_snapshot,
                              near_atr=0.35, oversold=20.0, overbought=80.0):
    """Classify possible 1H bounces near active zones against the 4H regime.

    A touch plus oscillator extreme is a WATCH only. A closed-bar Stochastic
    cross/exit is required for POTENTIAL_REVERSAL. This is not a trade signal.
    """
    if near_atr <= 0:
        raise ValueError("near_atr must be positive")
    if not candles_1h or not candles_4h:
        return {"status": "INSUFFICIENT_DATA", "setups": []}
    if not isinstance(support_snapshot, dict):
        raise ValueError("support_snapshot must be a detector result")
    atr_value = float(support_snapshot.get("atr") or 0.0)
    if atr_value <= 0:
        return {"status": "INSUFFICIENT_DATA", "setups": []}

    highs = [float(c["high"]) for c in candles_1h]
    lows = [float(c["low"]) for c in candles_1h]
    closes = [float(c["close"]) for c in candles_1h]
    stoch = stochastic_oscillator(
        highs, lows, closes, oversold=oversold, overbought=overbought
    )
    if stoch is None:
        return {"status": "INSUFFICIENT_DATA", "setups": []}

    trend_4h = _cloud_trend(candles_4h)
    trend_1h = _cloud_trend(candles_1h)
    price = closes[-1]
    setups = []
    for side, role, extreme_key, cross_key, exit_key in (
        ("LONG", "SUPPORT", "oversold", "bullish_cross", "exiting_oversold"),
        ("SHORT", "RESISTANCE", "overbought", "bearish_cross", "exiting_overbought"),
    ):
        candidates = []
        for level in support_snapshot.get("levels", []):
            if level.get("role") != role or level.get("status") == "BROKEN":
                continue
            distance = _zone_distance_atr(price, level, atr_value)
            if distance <= near_atr:
                candidates.append((distance, level))
        if not candidates:
            continue
        distance, level = min(candidates, key=lambda item: item[0])
        extreme = bool(stoch[extreme_key])
        near_extreme = (stoch["k"] <= oversold + 15.0 if side == "LONG"
                        else stoch["k"] >= overbought - 15.0)
        trigger = bool(stoch[exit_key]) or (bool(stoch[cross_key]) and near_extreme)
        if not extreme and not trigger:
            continue
        aligned = trend_4h == side_to_trend(side) and trend_1h == side_to_trend(side)
        countertrend = trend_4h in ("BULLISH", "BEARISH") and trend_4h != side_to_trend(side)
        setups.append({
            "side": side,
            "status": "POTENTIAL_REVERSAL" if trigger else "WATCH",
            "market_trend_4h": trend_4h,
            "market_trend_1h": trend_1h,
            "trend_alignment": "ALIGNED" if aligned else "COUNTERTREND" if countertrend else "MIXED",
            "zone": level,
            "zone_distance_atr": round(distance, 4),
            "stochastic": stoch,
            "reason": (
                "Closed-bar Stochastic reversal event near an active structural zone"
                if trigger else "Stochastic extreme near an active structural zone; wait for a closed-bar trigger"
            ),
        })
    return {
        "status": "SETUP_FOUND" if setups else "NO_SETUP",
        "price": price, "trend_4h": trend_4h, "trend_1h": trend_1h,
        "stochastic": stoch, "setups": setups,
    }


def side_to_trend(side):
    return "BULLISH" if side == "LONG" else "BEARISH"
