"""Closed-candle breakout confirmation for research and signal context.

A level crossing is not enough: require consecutive closes beyond an ATR
buffer, then optionally distinguish a successful retest from an untested break.
No orders, notifications, or live-scanner integration.
"""
from __future__ import annotations


def classify_level_breakout(candles, level, atr, direction="UP",
                            confirmations=2, buffer_atr=0.15,
                            retest_bars=6, retest_tolerance_atr=0.20):
    """Classify a breakout/breakdown against a zone using closed candles only.

    UP confirms above zone['high']; DOWN confirms below zone['low'].
    Returns WAIT, CONFIRMED_UNRETESTED, CONFIRMED_RETESTED, or FAILED.
    """
    if direction not in ("UP", "DOWN"):
        raise ValueError("direction must be UP or DOWN")
    if atr <= 0 or confirmations < 1 or retest_bars < 0:
        raise ValueError("atr must be positive; confirmations >= 1; retest_bars >= 0")
    if buffer_atr < 0 or retest_tolerance_atr < 0:
        raise ValueError("ATR multipliers cannot be negative")
    if not isinstance(level, dict) or not {"low", "high"} <= level.keys():
        raise ValueError("level must contain low and high")
    low, high = float(level["low"]), float(level["high"])
    if low > high:
        raise ValueError("level low cannot exceed high")
    if len(candles) < confirmations:
        return {"status": "WAIT", "direction": direction, "confirmation_index": None}
    closes = [float(c["close"]) for c in candles]
    buffer = float(atr) * buffer_atr
    beyond = (lambda x: x > high + buffer) if direction == "UP" else (lambda x: x < low - buffer)
    confirmation_start_index = None
    for start in range(len(closes) - confirmations, -1, -1):
        if all(beyond(value) for value in closes[start:start + confirmations]):
            confirmation_start_index = start
            break
    if confirmation_start_index is None:
        return {"status": "WAIT", "direction": direction,
                "confirmation_index": None, "confirmation_start_index": None}
    confirmation_index = confirmation_start_index + confirmations - 1

    tolerance = float(atr) * retest_tolerance_atr
    end = min(len(candles), confirmation_index + retest_bars + 1)
    retest_index = None
    failed = False
    for i in range(confirmation_index + 1, end):
        candle = candles[i]
        candle_low, candle_high, close = (float(candle[k]) for k in ("low", "high", "close"))
        if direction == "UP":
            if close < low - buffer:
                failed = True
                break
            if candle_low <= high + tolerance and close > high:
                retest_index = i
                break
        else:
            if close > high + buffer:
                failed = True
                break
            if candle_high >= low - tolerance and close < low:
                retest_index = i
                break
    status = ("FAILED" if failed else "CONFIRMED_RETESTED" if retest_index is not None
              else "CONFIRMED_UNRETESTED")
    return {"status": status, "direction": direction,
            "confirmation_index": confirmation_index,
            "confirmation_start_index": confirmation_start_index,
            "retest_index": retest_index, "buffer": buffer, "atr": float(atr),
            "level": {"low": low, "high": high}}
