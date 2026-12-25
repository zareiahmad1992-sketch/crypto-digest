"""Pure, dependency-light technical indicators for closed OHLCV candles.

All functions accept chronological numeric sequences. Callers are responsible for
supplying closed candles and validating source freshness before using signals.
"""
from __future__ import annotations

from math import sqrt
from typing import Iterable, Sequence


def sma(values: Sequence[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    return sum(float(x) for x in values[-period:]) / period


def ema(values: Sequence[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    alpha = 2.0 / (period + 1)
    result = sum(float(x) for x in values[:period]) / period
    for value in values[period:]:
        result += alpha * (float(value) - result)
    return result


def bollinger_bands(values: Sequence[float], period: int = 20, deviations: float = 2.0):
    mid = sma(values, period)
    if mid is None:
        return None
    window = [float(x) for x in values[-period:]]
    variance = sum((x - mid) ** 2 for x in window) / period
    width = deviations * sqrt(variance)
    return {"lower": mid - width, "middle": mid, "upper": mid + width, "width": (2 * width / mid if mid else None)}


def rsi(values: Sequence[float], period: int = 14) -> float | None:
    if period <= 0 or len(values) < period + 1:
        return None
    changes = [float(values[i]) - float(values[i - 1]) for i in range(1, len(values))]
    gains = [max(x, 0.0) for x in changes]
    losses = [max(-x, 0.0) for x in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain else 50.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def macd(values: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9):
    if fast >= slow or len(values) < slow + signal:
        return None
    line_values = []
    for end in range(slow, len(values) + 1):
        f = ema(values[:end], fast)
        s = ema(values[:end], slow)
        line_values.append(f - s)
    signal_value = ema(line_values, signal)
    if signal_value is None:
        return None
    line = line_values[-1]
    return {"macd": line, "signal": signal_value, "histogram": line - signal_value}


def ichimoku(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
             tenkan: int = 9, kijun: int = 26, senkou_b: int = 52):
    if min(len(highs), len(lows), len(closes)) < senkou_b:
        return None
    def midpoint(n):
        return (max(float(x) for x in highs[-n:]) + min(float(x) for x in lows[-n:])) / 2
    t = midpoint(tenkan)
    k = midpoint(kijun)
    a = (t + k) / 2
    b = midpoint(senkou_b)
    return {"tenkan": t, "kijun": k, "senkou_a": a, "senkou_b": b,
            "cloud_top": max(a, b), "cloud_bottom": min(a, b),
            "close_vs_cloud": "above" if closes[-1] > max(a, b) else "below" if closes[-1] < min(a, b) else "inside"}



def stochastic_oscillator(highs: Sequence[float], lows: Sequence[float],
                          closes: Sequence[float], k_period: int = 14,
                          d_period: int = 3, smooth_k: int = 3,
                          oversold: float = 20.0, overbought: float = 80.0):
    """Return slow Stochastic (14,3,3) values and closed-bar reversal events.

    Inputs must be chronological closed-candle OHLC sequences. The returned
    cross/exit flags compare the last two fully calculated oscillator points;
    no intrabar or future values are used.
    """
    if min(k_period, d_period, smooth_k) < 1:
        raise ValueError("stochastic periods must be positive integers")
    if not (0.0 <= oversold < overbought <= 100.0):
        raise ValueError("thresholds must satisfy 0 <= oversold < overbought <= 100")
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("highs, lows and closes must have equal lengths")
    if len(closes) < k_period + smooth_k + d_period - 1:
        return None

    raw_k = []
    for end in range(k_period - 1, len(closes)):
        start = end - k_period + 1
        window_high = max(float(x) for x in highs[start:end + 1])
        window_low = min(float(x) for x in lows[start:end + 1])
        close = float(closes[end])
        if window_high < window_low or not window_low <= close <= window_high:
            raise ValueError("invalid OHLC values for stochastic calculation")
        span = window_high - window_low
        raw_k.append(50.0 if span == 0 else 100.0 * (close - window_low) / span)

    smooth_values = [
        sum(raw_k[i - smooth_k + 1:i + 1]) / smooth_k
        for i in range(smooth_k - 1, len(raw_k))
    ]
    d_values = [
        sum(smooth_values[i - d_period + 1:i + 1]) / d_period
        for i in range(d_period - 1, len(smooth_values))
    ]
    if len(d_values) < 2:
        return None

    k_now, k_prev = smooth_values[-1], smooth_values[-2]
    d_now, d_prev = d_values[-1], d_values[-2]
    return {
        "k": k_now, "d": d_now, "previous_k": k_prev, "previous_d": d_prev,
        "oversold": k_now <= oversold, "overbought": k_now >= overbought,
        "bullish_cross": k_prev <= d_prev and k_now > d_now,
        "bearish_cross": k_prev >= d_prev and k_now < d_now,
        "exiting_oversold": k_prev <= oversold and k_now > oversold,
        "exiting_overbought": k_prev >= overbought and k_now < overbought,
        "parameters": {"k_period": k_period, "d_period": d_period,
                       "smooth_k": smooth_k, "oversold": oversold,
                       "overbought": overbought},
    }


def fibonacci_levels(swing_low: float, swing_high: float, direction: str = "up"):
    low, high = sorted((float(swing_low), float(swing_high)))
    span = high - low
    if span <= 0:
        return {}
    ratios = (0.236, 0.382, 0.5, 0.618, 0.786)
    if direction.lower() in ("down", "bearish", "short"):
        return {str(r): low + span * r for r in ratios}
    return {str(r): high - span * r for r in ratios}


def detect_order_blocks(candles: Sequence[dict], lookback: int = 30, impulse_atr: float = 1.5):
    """Heuristic OB zones: last opposite candle before a displacement candle.

    This is a candidate-zone detector, not institutional order-flow evidence.
    """
    if len(candles) < 3:
        return []
    start = max(1, len(candles) - lookback)
    ranges = [max(0.0, float(c["high"]) - float(c["low"])) for c in candles[start:]]
    baseline = sum(ranges) / len(ranges) if ranges else 0.0
    if baseline <= 0:
        return []
    zones = []
    for i in range(start + 1, len(candles)):
        prev, cur = candles[i - 1], candles[i]
        po, pc = float(prev["open"]), float(prev["close"])
        co, cc = float(cur["open"]), float(cur["close"])
        displacement = abs(cc - co)
        if displacement < baseline * impulse_atr:
            continue
        if cc > co and pc < po:
            zones.append({"type": "bullish", "low": min(float(prev["open"]), float(prev["close"])),
                          "high": max(float(prev["open"]), float(prev["close"])), "index": i - 1})
        elif cc < co and pc > po:
            zones.append({"type": "bearish", "low": min(float(prev["open"]), float(prev["close"])),
                          "high": max(float(prev["open"]), float(prev["close"])), "index": i - 1})
    return zones[-5:]
