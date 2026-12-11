"""Conservative flag-pattern geometry and measured-move estimates.

This is a research candidate detector, not a guaranteed chart pattern or
trade signal. It uses only the supplied chronological, completed candles.
"""
from __future__ import annotations


def _slope(values):
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n
    denom = sum((i - x_mean) ** 2 for i in range(n))
    return sum((i - x_mean) * (y - y_mean) for i, y in enumerate(values)) / denom


def evaluate_flag_pattern(candles, pole_start, pole_end, flag_start,
                          direction="BULLISH", atr=None,
                          max_retrace=0.50, breakout_buffer_atr=0.10):
    """Evaluate a specified pole + consolidation window without lookahead.

    Indices are positions in candles; pole_end must precede flag_start.
    The measured-move target is breakout close +/- pole height. Until a
    confirmed close outside the projected channel, status remains FORMING.
    """
    if direction not in ("BULLISH", "BEARISH"):
        raise ValueError("direction must be BULLISH or BEARISH")
    if not (0 <= pole_start < pole_end < flag_start < len(candles)):
        raise ValueError("indices must satisfy 0 <= pole_start < pole_end < flag_start < len(candles)")
    if not 0 < max_retrace < 1:
        raise ValueError("max_retrace must be between 0 and 1")
    if atr is not None and atr <= 0:
        raise ValueError("atr must be positive when provided")
    pole_first = float(candles[pole_start]["close"])
    pole_last = float(candles[pole_end]["close"])
    pole_height = pole_last - pole_first if direction == "BULLISH" else pole_first - pole_last
    if pole_height <= 0:
        return {"status": "REJECTED", "reason": "pole direction does not match pattern"}
    flag = candles[flag_start:-1]
    breakout_candle = candles[-1]
    if len(flag) < 4:
        return {"status": "INSUFFICIENT_FLAG_BARS", "pole_height": pole_height}
    highs = [float(c["high"]) for c in flag]
    lows = [float(c["low"]) for c in flag]
    high_slope, low_slope = _slope(highs), _slope(lows)
    retracement = ((max(pole_last - min(lows), 0.0) if direction == "BULLISH"
                    else max(max(highs) - pole_last, 0.0)) / pole_height)
    countertrend = (high_slope < 0 and low_slope < 0) if direction == "BULLISH" else (high_slope > 0 and low_slope > 0)
    if retracement > max_retrace or not countertrend:
        return {"status": "REJECTED", "reason": "consolidation geometry or retracement failed",
                "pole_height": pole_height, "retracement_ratio": retracement,
                "upper_slope": high_slope, "lower_slope": low_slope}
    def projected(values, slope):
        mean = sum(values) / len(values)
        intercept = mean - slope * ((len(values) - 1) / 2.0)
        return intercept + slope * len(values)
    last_upper = projected(highs, high_slope)
    last_lower = projected(lows, low_slope)
    buffer = (float(atr) * breakout_buffer_atr) if atr is not None else 0.0
    close = float(breakout_candle["close"])
    if direction == "BULLISH":
        breakout = close > last_upper + buffer
        invalidated = close < last_lower - buffer
        target = close + pole_height if breakout else None
    else:
        breakout = close < last_lower - buffer
        invalidated = close > last_upper + buffer
        target = close - pole_height if breakout else None
    status = "INVALIDATED" if invalidated else "BREAKOUT_CONFIRMED" if breakout else "FORMING"
    return {"status": status, "direction": direction, "pole_height": pole_height,
            "pole_start_price": pole_first, "pole_end_price": pole_last,
            "retracement_ratio": round(retracement, 4),
            "upper_slope": high_slope, "lower_slope": low_slope,
            "flag_upper": last_upper, "flag_lower": last_lower,
            "breakout_close": close if breakout else None,
            "measured_move_target": target,
            "invalidation_close": last_lower - buffer if direction == "BULLISH" else last_upper + buffer,
            "bars_in_flag": len(flag)}

def scan_flag_candidates(candles, direction="BULLISH", atr=None,
                         min_pole_bars=2, max_pole_bars=8,
                         min_flag_bars=4, max_flag_bars=12,
                         max_retrace=0.50, breakout_buffer_atr=0.10):
    """Scan completed candles for conservative 4H/1H flag candidates.

    Searches bounded pole/flag windows and ranks valid geometries by pole
    height relative to ATR. The final candle is the only possible breakout
    candle; prior bars form the channel, avoiding look-ahead.
    """
    if direction not in ("BULLISH", "BEARISH"):
        raise ValueError("direction must be BULLISH or BEARISH")
    if min_pole_bars < 2 or max_pole_bars < min_pole_bars:
        raise ValueError("invalid pole window")
    if min_flag_bars < 4 or max_flag_bars < min_flag_bars:
        raise ValueError("invalid flag window")
    candidates = []
    n = len(candles)
    for flag_bars in range(min_flag_bars, min(max_flag_bars, n - min_pole_bars) + 1):
        flag_start = n - flag_bars - 1
        pole_end = flag_start - 1
        for pole_bars in range(min_pole_bars, max_pole_bars + 1):
            pole_start = pole_end - pole_bars + 1
            if pole_start < 0:
                continue
            result = evaluate_flag_pattern(
                candles, pole_start, pole_end, flag_start,
                direction=direction, atr=atr,
                max_retrace=max_retrace,
                breakout_buffer_atr=breakout_buffer_atr,
            )
            if result["status"] in ("FORMING", "BREAKOUT_CONFIRMED"):
                scale = float(atr) if atr and float(atr) > 0 else abs(
                    float(candles[pole_end]["close"]) - float(candles[pole_start]["close"])
                )
                result.update({
                    "pole_bars": pole_bars,
                    "flag_start_index": flag_start,
                    "score": round(result["pole_height"] / scale, 4) if scale else 0.0,
                })
                candidates.append(result)
    candidates.sort(key=lambda row: (
        row["status"] == "BREAKOUT_CONFIRMED", row["score"],
        row["pole_height"], -row["retracement_ratio"]
    ), reverse=True)
    return candidates

